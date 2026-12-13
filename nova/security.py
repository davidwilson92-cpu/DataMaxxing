from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import timedelta, datetime, timezone
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request
from .db import SessionLocal, User, RevokedSession, utcnow


def authenticate_password(db, email: str, password: str):
    from sqlalchemy import select, update
    user=db.scalar(select(User).where(User.email==email.strip().lower()))
    if not user or not user.active or not verify_password(password,user.password_hash): return None
    verified_version, verified_hash = user.auth_version, user.password_hash
    values = {'last_login_at': utcnow()}
    if verified_hash.startswith('scrypt$'):
        values['password_hash'] = hash_password(password)
    changed = db.execute(update(User).where(User.id == user.id, User.active.is_(True),
        User.auth_version == verified_version, User.password_hash == verified_hash).values(**values).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        db.rollback()
        return None
    return user, verified_version


def hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def fernet() -> Fernet:
    key = os.environ.get('CREDENTIAL_ENCRYPTION_KEY')
    if not key:
        raise RuntimeError('CREDENTIAL_ENCRYPTION_KEY is required')
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError('Unable to decrypt stored credentials') from exc


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    # OWASP's 16 MiB profile keeps memory bounded on the beta host while
    # increasing CPU work. The version preserves verification of legacy hashes.
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5, dklen=32)
    return f"scrypt-v2${salt.hex()}${digest.hex()}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        algorithm, salt_hex, digest_hex = hashed.split("$", 2)
        if algorithm not in {"scrypt", "scrypt-v2"} or len(password) > 256 or len(salt_hex) != 32 or len(digest_hex) != 64:
            return False
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=5 if algorithm == 'scrypt-v2' else 1, dklen=32)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def session_secret() -> str:
    value = os.environ.get('SESSION_SECRET') or os.environ.get('ADMIN_API_KEY')
    if not value:
        raise RuntimeError('SESSION_SECRET is required')
    return value


def make_user_session(user_id: int, expected_auth_version: int | None = None) -> str:
    expires = int((utcnow() + timedelta(days=30)).timestamp())
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if not user or not user.active:
            raise ValueError('Active user required')
        if expected_auth_version is not None and user.auth_version != expected_auth_version:
            raise HTTPException(401, 'Your account changed. Sign in again.')
        payload = f'v2.{user_id}.{user.auth_version}.{expires}.{secrets.token_hex(16)}'
    signature = hmac.new(session_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f'{payload}.{signature}'


def user_from_session(token: str | None) -> User | None:
    if not token:
        return None
    try:
        parts = token.split('.')
        if len(parts) == 3:
            user_id, expires, signature = parts
            version = 0  # Existing reviewer/customer sessions remain valid until revoked or expired.
        elif len(parts) == 7 and parts[0] == 'ios':
            _, user_id, version, expires, mobile_id, nonce, signature = parts
            version = int(version)
        elif len(parts) == 6 and parts[0] == 'v2':
            _, user_id, version, expires, nonce, signature = parts
            version = int(version)
        else:
            return None
        payload = '.'.join(parts[:-1])
        expected = hmac.new(session_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected) or int(expires) < int(utcnow().timestamp()):
            return None
        with SessionLocal() as db:
            if parts[0] == 'ios':
                if os.environ.get('ZOVA_MOBILE_ENABLED', 'false').lower() != 'true':
                    return None
                from .db import MobileSession
                mobile = db.get(MobileSession, mobile_id)
                if (not mobile or mobile.revoked or mobile.user_id != int(user_id)
                        or mobile.auth_version != version
                        or mobile.expires_at.replace(tzinfo=mobile.expires_at.tzinfo or timezone.utc) <= utcnow()):
                    return None
            if db.get(RevokedSession, hash_api_key(token)):
                return None
            user = db.get(User, int(user_id))
            if not user or not user.active or user.auth_version != version:
                return None
            db.expunge(user)
            return user
    except Exception:
        return None


def current_user(request: Request) -> User:
    user = user_from_session(request.cookies.get('nova_session'))
    if not user:
        raise HTTPException(status_code=401, detail='Sign in required')
    from . import billing
    if billing.require_subscription():
        path = request.url.path.rstrip('/')
        accessible = (path in {'/account', '/account/profile', '/account/password', '/account/deletion',
                               '/subscribe', '/verify-email', '/api/native/account',
                               '/api/support/ask', '/api/support/requests', '/api/support/feedback',
                               '/api/native/deletion-confirmation', '/api/native/subscription/transaction',
                               '/api/native/subscription/prepare', '/api/native/subscription/cancel-intent',
                               '/api/native/subscription/refresh'}
                      or (path.startswith('/api/support/requests/') and path.endswith('/status'))
                      or path.startswith(('/billing/', '/api/v1/auth/', '/account/verify-email')))
        if not accessible and not billing.has_access(user):
            raise HTTPException(402, 'An active subscription or trial is required.')
    return user


def revoke_session(token: str | None) -> None:
    if not token or not user_from_session(token):
        return
    parts = token.split('.')
    expires = int(parts[1] if len(parts) == 3 else parts[3])
    from sqlalchemy.exc import IntegrityError
    with SessionLocal() as db:
        if parts[0] == 'ios':
            from .db import MobileSession
            mobile = db.get(MobileSession, parts[4])
            if mobile:
                mobile.revoked = True
        db.add(RevokedSession(token_hash=hash_api_key(token), expires_at=datetime.fromtimestamp(expires, timezone.utc)))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # Two logout requests for the same session are both successful.


def make_state() -> str:
    return secrets.token_urlsafe(32)
