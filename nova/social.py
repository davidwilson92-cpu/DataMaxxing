from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Activity, MediaAsset, SocialConnection, utcnow
from .security import decrypt, encrypt
from .storage import get_bytes, get_public_url

log = logging.getLogger("nova.social")

X_SCOPES = "tweet.read tweet.write users.read offline.access media.write"
META_SCOPES = "pages_show_list,pages_read_engagement,business_management"
INSTAGRAM_FACEBOOK_SCOPES = META_SCOPES + ",instagram_basic,instagram_content_publish"
META_SCOPES = "pages_show_list,pages_read_engagement,pages_manage_posts"  # Facebook only; keep Instagram scopes unchanged.
INSTAGRAM_SCOPES = "instagram_business_basic,instagram_business_content_publish"
TIKTOK_SCOPES = "user.info.basic,video.upload"


def tiktok_inbox() -> bool:
    return os.environ.get('TIKTOK_SEND_TO_INBOX', 'false').lower() in {'1', 'true', 'yes'}


def tiktok_scopes() -> str:
    return TIKTOK_SCOPES if tiktok_inbox() else TIKTOK_SCOPES.replace('video.upload', 'video.publish')


def json_meta(conn: SocialConnection) -> dict[str, Any]:
    try:
        return json.loads(conn.metadata_json or "{}")
    except Exception:
        return {}


def save_meta(conn: SocialConnection, value: dict[str, Any]) -> None:
    conn.metadata_json = json.dumps(value, ensure_ascii=False)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def public_base() -> str:
    value = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not value:
        raise RuntimeError("PUBLIC_BASE_URL is not configured")
    return value


# ---------- X OAuth ----------

def x_authorize_url(state: str, verifier: str) -> str:
    client_id = os.environ.get("X_OAUTH2_CLIENT_ID")
    if not client_id:
        raise RuntimeError("X OAuth is not configured")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": os.environ.get("X_OAUTH2_REDIRECT_URI") or f"{public_base()}/callback/x",
        "scope": X_SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return "https://x.com/i/oauth2/authorize?" + urlencode(params)


def _x_token(data: dict[str, str]) -> dict[str, Any]:
    client_id = os.environ.get("X_OAUTH2_CLIENT_ID", "")
    client_secret = os.environ.get("X_OAUTH2_CLIENT_SECRET", "")
    auth = (client_id, client_secret) if client_secret else None
    if not client_secret:
        data["client_id"] = client_id
    r = httpx.post("https://api.x.com/2/oauth2/token", data=data, auth=auth, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("X OAuth token exchange failed. Try again or reconnect the account.")
    return r.json()


def x_exchange(code: str, verifier: str) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = _x_token({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": os.environ.get("X_OAUTH2_REDIRECT_URI") or f"{public_base()}/callback/x",
        "code_verifier": verifier,
    })
    r = httpx.get("https://api.x.com/2/users/me", headers={"Authorization": f"Bearer {payload['access_token']}"}, params={"user.fields": "name,username,profile_image_url"}, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("X user lookup failed. Try again or reconnect the account.")
    return payload, r.json()["data"]


def _x_refresh(conn: SocialConnection, db: Session) -> str:
    if not conn.encrypted_refresh_token:
        raise RuntimeError("X connection expired; reconnect X")
    payload = _x_token({"grant_type": "refresh_token", "refresh_token": decrypt(conn.encrypted_refresh_token)})
    conn.encrypted_access_token = encrypt(payload["access_token"])
    if payload.get("refresh_token"):
        conn.encrypted_refresh_token = encrypt(payload["refresh_token"])
    conn.expires_at = utcnow() + timedelta(seconds=max(int(payload.get("expires_in", 7200)) - 60, 60))
    conn.scope = payload.get("scope", conn.scope)
    db.commit()
    return payload["access_token"]


# ---------- Meta OAuth (Facebook + Instagram) ----------

def meta_authorize_url(state: str, *, include_instagram: bool = False, comments: bool = False) -> str:
    app_id = os.environ.get("META_APP_ID")
    if not app_id:
        raise RuntimeError("Meta OAuth is not configured")
    version = os.environ.get("META_GRAPH_VERSION", "v23.0")
    redirect = os.environ.get("META_REDIRECT_URI") or f"{public_base()}/oauth/meta/callback"
    scopes = INSTAGRAM_FACEBOOK_SCOPES if include_instagram else META_SCOPES
    if comments:
        scopes += ",instagram_manage_comments" if include_instagram else ",pages_read_user_content,pages_manage_engagement"
    params = {"client_id": app_id, "redirect_uri": redirect, "state": state, "scope": scopes, "response_type": "code"}
    return f"https://www.facebook.com/{version}/dialog/oauth?{urlencode(params)}"


def meta_exchange(code: str, *, include_instagram: bool = False) -> list[dict[str, Any]]:
    version = os.environ.get("META_GRAPH_VERSION", "v23.0")
    redirect = os.environ.get("META_REDIRECT_URI") or f"{public_base()}/oauth/meta/callback"
    params = {"client_id": os.environ.get("META_APP_ID"), "client_secret": os.environ.get("META_APP_SECRET"), "redirect_uri": redirect, "code": code}
    r = httpx.get(f"https://graph.facebook.com/{version}/oauth/access_token", params=params, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("Meta token exchange failed. Try again or reconnect the account.")
    user_token = r.json()["access_token"]
    audio_expires_in = r.json().get('expires_in')
    # Prefer a long-lived user token when the app supports the exchange.
    long_r = httpx.get(
        f"https://graph.facebook.com/{version}/oauth/access_token",
        params={"grant_type": "fb_exchange_token", "client_id": os.environ.get("META_APP_ID"), "client_secret": os.environ.get("META_APP_SECRET"), "fb_exchange_token": user_token},
        timeout=30.0,
    )
    if long_r.status_code < 400 and long_r.json().get("access_token"):
        user_token = long_r.json()["access_token"]
        audio_expires_in = long_r.json().get('expires_in')
    pages_r = httpx.get(
        f"https://graph.facebook.com/{version}/me/accounts",
        params={"fields": "name,access_token,tasks" + (",instagram_business_account{id,username,name,profile_picture_url}" if include_instagram else ""), "access_token": user_token},
        timeout=30.0,
    )
    if pages_r.status_code >= 400:
        raise RuntimeError("Could not read managed Facebook Pages. Try again or reconnect the account.")
    pages = pages_r.json().get("data", [])
    granted = httpx.get(f'https://graph.facebook.com/{version}/me/permissions',
        params={'access_token': user_token}, timeout=30.0)
    if granted.status_code >= 400:
        raise RuntimeError('Could not verify Facebook permissions. Reconnect Facebook.')
    scope = ','.join(p['permission'] for p in granted.json().get('data', [])
                     if p.get('status') == 'granted' and isinstance(p.get('permission'), str))
    for page in pages:
        page['granted_scope'] = scope
        if include_instagram:
            # Staged candidates are encrypted by connection_review; these
            # private fields never enter profile metadata or API responses.
            page['_audio_user_token'] = user_token
            page['_audio_user_token_expires_in'] = audio_expires_in
    return pages


# ---------- Instagram OAuth (direct Instagram Login) ----------

def instagram_authorize_url(state: str, *, comments: bool = False) -> str:
    app_id = os.environ.get("INSTAGRAM_APP_ID")
    if not app_id:
        raise RuntimeError("Direct Instagram Login is not configured")
    redirect = os.environ.get("INSTAGRAM_REDIRECT_URI") or f"{public_base()}/oauth/instagram/callback"
    scopes = os.environ.get("INSTAGRAM_SCOPES", INSTAGRAM_SCOPES)
    if comments:
        scopes += ",instagram_business_manage_comments"
    params = {
        "client_id": app_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": scopes,
        "state": state,
        "enable_fb_login": "false",
        # Meta's current Business Login parameter; force_authentication is ignored here.
        # Reauthenticate even when this browser already has an Instagram session.
        "force_reauth": "true",
    }
    # Instagram's published apple-app-site-association excludes #weblink from
    # app links. Keep OAuth in the browser rather than its failing native page.
    # The fragment is not sent in the HTTP query; state/scopes/callback stay intact.
    # Source: https://www.instagram.com/.well-known/apple-app-site-association
    return "https://www.instagram.com/oauth/authorize?" + urlencode(params) + "#weblink"


def instagram_exchange(code: str) -> dict[str, Any]:
    app_id = os.environ.get("INSTAGRAM_APP_ID")
    secret = os.environ.get("INSTAGRAM_APP_SECRET")
    if not app_id or not secret:
        raise RuntimeError("Direct Instagram Login is not configured")
    redirect = os.environ.get("INSTAGRAM_REDIRECT_URI") or f"{public_base()}/oauth/instagram/callback"
    token_r = httpx.post(
        "https://api.instagram.com/oauth/access_token",
        data={"client_id": app_id, "client_secret": secret, "grant_type": "authorization_code", "redirect_uri": redirect, "code": code},
        timeout=30.0,
    )
    if token_r.status_code >= 400:
        raise RuntimeError("Instagram token exchange failed. Try again or reconnect the account.")
    short = token_r.json()
    # Meta documents a data envelope; retain compatibility with flat responses.
    if isinstance(short, dict) and isinstance(short.get('data'), list):
        short = short['data'][0] if len(short['data']) == 1 else {}
    if not isinstance(short, dict):
        raise RuntimeError("Instagram returned an invalid token response")
    access = short.get("access_token")
    if not access:
        raise RuntimeError("Instagram did not return an access token")
    long_r = httpx.get(
        "https://graph.instagram.com/access_token",
        params={"grant_type": "ig_exchange_token", "client_secret": secret, "access_token": access},
        timeout=30.0,
    )
    token = long_r.json() if long_r.status_code < 400 and long_r.json().get("access_token") else short
    access = token["access_token"]
    profile_r = httpx.get(
        "https://graph.instagram.com/me",
        params={"fields": "user_id,username,name,profile_picture_url", "access_token": access},
        timeout=30.0,
    )
    if profile_r.status_code >= 400:
        raise RuntimeError("Could not read the Instagram profile. Try again or reconnect the account.")
    profile = profile_r.json()
    account_id = str(profile.get("user_id") or profile.get("id") or short.get("user_id") or "")
    if not account_id:
        raise RuntimeError("Instagram did not return an account identifier")
    permissions = short.get('permissions', '')
    if isinstance(permissions, list):
        permissions = ','.join(p for p in permissions if isinstance(p, str))
    return {"access_token": access, "expires_in": token.get("expires_in", 3600),
            "scope": permissions if isinstance(permissions, str) else '',
            "long_lived": token is not short, "profile": {**profile, "id": account_id}}


def instagram_graph_base(conn: SocialConnection) -> str:
    return "https://graph.instagram.com" if json_meta(conn).get("auth_provider") == "instagram_login" else f"https://graph.facebook.com/{os.environ.get('META_GRAPH_VERSION', 'v23.0')}"


# ---------- TikTok OAuth ----------

def tiktok_authorize_url(state: str) -> str:
    key = os.environ.get("TIKTOK_CLIENT_KEY")
    if not key:
        raise RuntimeError("TikTok OAuth is not configured")
    redirect = os.environ.get("TIKTOK_REDIRECT_URI") or f"{public_base()}/oauth/tiktok/callback"
    params = {"client_key": key, "scope": tiktok_scopes(), "response_type": "code", "redirect_uri": redirect, "state": state}
    return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(params)


def _tiktok_token(data: dict[str, str]) -> dict[str, Any]:
    data = {**data, "client_key": os.environ.get("TIKTOK_CLIENT_KEY", ""), "client_secret": os.environ.get("TIKTOK_CLIENT_SECRET", "")}
    r = httpx.post("https://open.tiktokapis.com/v2/oauth/token/", data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("TikTok token request failed. Try again or reconnect the account.")
    payload = r.json()
    if payload.get("error") and not payload.get("access_token"):
        raise RuntimeError("TikTok could not authorise the connection. Try again from Account.")
    return payload


def tiktok_exchange(code: str) -> tuple[dict[str, Any], dict[str, Any]]:
    redirect = os.environ.get("TIKTOK_REDIRECT_URI") or f"{public_base()}/oauth/tiktok/callback"
    payload = _tiktok_token({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect})
    r = httpx.get(
        "https://open.tiktokapis.com/v2/user/info/",
        headers={"Authorization": f"Bearer {payload['access_token']}"},
        params={"fields": "open_id,union_id,avatar_url,display_name"},
        timeout=30.0,
    )
    if r.status_code >= 400:
        raise RuntimeError("TikTok user lookup failed. Try again or reconnect the account.")
    return payload, r.json()["data"]["user"]


def _tiktok_refresh(conn: SocialConnection, db: Session) -> str:
    if not conn.encrypted_refresh_token:
        raise RuntimeError("TikTok connection expired; reconnect TikTok")
    payload = _tiktok_token({"grant_type": "refresh_token", "refresh_token": decrypt(conn.encrypted_refresh_token)})
    conn.encrypted_access_token = encrypt(payload["access_token"])
    if payload.get("refresh_token"):
        conn.encrypted_refresh_token = encrypt(payload["refresh_token"])
    conn.expires_at = utcnow() + timedelta(seconds=max(int(payload.get("expires_in", 86400)) - 120, 60))
    conn.scope = payload.get("scope", conn.scope)
    db.commit()
    return payload["access_token"]


def effective_connection_health(conn: SocialConnection) -> str:
    """Resolve local expiry without a provider call or writing stale health data.

    X and TikTok may renew expired access tokens. Instagram's refresh window
    ends at expiry, and the Facebook Page path has no automatic renewal here.
    """
    status = json_meta(conn).get('connection_health', 'unchecked')
    if status in ('reconnect', 'expired', 'revoked'):
        return 'reconnect'
    expires = conn.expires_at
    if expires and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires and expires <= utcnow():
        if conn.platform not in ('x', 'tiktok') or not conn.encrypted_refresh_token:
            return 'reconnect'
    return status


def access_token(conn: SocialConnection, db: Session) -> str:
    if effective_connection_health(conn) == 'reconnect':
        raise RuntimeError('Access was revoked or expired. Reconnect this social account.')
    expires = conn.expires_at
    if expires and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if conn.platform == 'instagram' and json_meta(conn).get('auth_provider') == 'instagram_login':
        if expires and expires <= utcnow():
            raise RuntimeError('Instagram connection expired; reconnect Instagram')
        if expires and expires <= utcnow() + timedelta(days=7):
            meta = json_meta(conn)
            # Only known long-lived tokens qualify. Legacy tokens need reconnect;
            # never infer refresh eligibility from an expiry alone.
            refreshed = meta.get('token_obtained_at')
            try:
                old_enough = utcnow().timestamp() - float(refreshed) >= 86400
            except (TypeError, ValueError):
                old_enough = False
            if meta.get('long_lived') and old_enough:
                return _instagram_refresh(conn, db)
    if expires and expires <= utcnow() + timedelta(minutes=2) and conn.encrypted_refresh_token:
        if conn.platform == "x":
            return _x_refresh(conn, db)
        if conn.platform == "tiktok":
            return _tiktok_refresh(conn, db)
    return decrypt(conn.encrypted_access_token)


def _instagram_refresh(conn: SocialConnection, db: Session) -> str:
    """Refresh without replacing a connection concurrently changed/disconnected."""
    from sqlalchemy import update
    original = conn.encrypted_access_token
    try:
        response = httpx.get('https://graph.instagram.com/refresh_access_token',
            params={'grant_type': 'ig_refresh_token', 'access_token': decrypt(original)}, timeout=30.0)
        payload = response.json() if response.status_code < 400 else {}
        token = payload.get('access_token')
        lifetime = payload.get('expires_in')
        if not isinstance(token, str) or not token or type(lifetime) is not int or lifetime <= 60:
            raise ValueError('Invalid refresh')
    except Exception:
        raise RuntimeError('Instagram access could not be renewed. Reconnect Instagram or try again.') from None
    meta = {**json_meta(conn), 'token_obtained_at': utcnow().timestamp()}
    result = db.execute(update(SocialConnection).where(
        SocialConnection.id == conn.id, SocialConnection.user_id == conn.user_id,
        SocialConnection.active.is_(True), SocialConnection.encrypted_access_token == original
    ).values(encrypted_access_token=encrypt(token), expires_at=utcnow()+timedelta(seconds=lifetime-60),
             metadata_json=json.dumps(meta)).execution_options(synchronize_session=False))
    db.commit()
    if result.rowcount != 1:
        raise RuntimeError('Instagram connection changed. Review the connection before retrying.')
    db.refresh(conn)
    return token


def connection_for(db: Session, user_id: int, platform: str) -> SocialConnection:
    conn = db.scalar(select(SocialConnection).where(SocialConnection.user_id == user_id, SocialConnection.platform == platform, SocialConnection.active.is_(True)).order_by(SocialConnection.id.desc()))
    if not conn:
        raise RuntimeError(f"Connect {platform.title()} before publishing")
    return conn


def selected_connection(db, user_id, platform, connection_id=None):
    conn = db.get(SocialConnection,connection_id) if connection_id else connection_for(db,user_id,platform)
    if not conn or conn.user_id!=user_id or conn.platform!=platform or not conn.active:
        raise RuntimeError('The reviewed account is no longer connected. Review the destination again.')
    if effective_connection_health(conn) == 'reconnect':
        raise RuntimeError('Access was revoked or expired. Reconnect this social account.')
    return conn


def attach_instagram_audio_grant(conn,token,expires_in,scope):
    """Attach an explicitly confirmed, same-account Facebook User grant only."""
    conn.encrypted_audio_user_token=None
    conn.audio_user_token_expires_at=None
    metadata=json_meta(conn)
    metadata.pop('audio_auth_provider',None);metadata.pop('audio_scope',None)
    if conn.platform=='instagram' and token and type(expires_in) is int and expires_in>60:
        conn.encrypted_audio_user_token=encrypt(token)
        conn.audio_user_token_expires_at=utcnow()+timedelta(seconds=expires_in-60)
        metadata.update(audio_auth_provider='facebook_login',audio_scope=scope)
    save_meta(conn,metadata)


def upsert_connection(
    db: Session,
    *, user_id: int,
    platform: str,
    account_id: str,
    username: str,
    display_name: str,
    access: str,
    refresh: str | None = None,
    expires_in: int | None = None,
    scope: str = "",
    metadata: dict[str, Any] | None = None,
    audio_user_token: str | None = None,
    audio_user_token_expires_in: int | None = None,
) -> SocialConnection:
    from .allowances import lock, connection_slot
    lock(db,user_id)
    conn = db.scalar(select(SocialConnection).where(SocialConnection.user_id == user_id, SocialConnection.platform == platform, SocialConnection.account_id == account_id))
    if conn is None or not conn.active:
        connection_slot(db,user_id)
    if conn is None:
        conn = SocialConnection(user_id=user_id, platform=platform, account_id=account_id, username=username or "", display_name=display_name or "", encrypted_access_token=encrypt(access))
        db.add(conn)
    conn.username = username or conn.username
    conn.display_name = display_name or conn.display_name
    conn.encrypted_access_token = encrypt(access)
    if refresh:
        conn.encrypted_refresh_token = encrypt(refresh)
    # A replacement grant without an expiry must not inherit the old timestamp.
    conn.expires_at = utcnow() + timedelta(seconds=max(int(expires_in) - 60, 60)) if expires_in else None
    # Reconnection must not retain permissions the new direct token did not grant.
    conn.scope = scope if conn.platform in {'x', 'facebook', 'tiktok'} or (metadata or {}).get('auth_provider') == 'instagram_login' else (scope or conn.scope)
    conn.active = True
    refreshed_meta = json_meta(conn)
    refreshed_meta.pop('connection_health', None); refreshed_meta.pop('health_checked_at', None)
    save_meta(conn, refreshed_meta)
    if metadata is not None:
        save_meta(conn, metadata)
    attach_instagram_audio_grant(conn,audio_user_token if (metadata or {}).get('auth_provider')=='facebook_login' else None,audio_user_token_expires_in,scope)
    db.commit(); db.refresh(conn)
    from .readiness import event
    event(user_id,'connected',conn.id)
    return conn


# ---------- Publishing ----------

def _x_upload_image(token: str, asset: MediaAsset) -> str:
    data = base64.b64encode(get_bytes(asset.storage_key)).decode()
    r = httpx.post(
        "https://api.x.com/2/media/upload",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"media": data, "media_category": "tweet_image"},
        timeout=60.0,
    )
    if r.status_code >= 400:
        raise RuntimeError("X media upload failed. Try again or reconnect the account.")
    return str(r.json()["data"]["id"])


def publish_x(db: Session, conn: SocialConnection, posts: list[str], assets: list[MediaAsset], link_url: str = "") -> dict[str, Any]:
    token = access_token(conn, db)
    media_ids = [_x_upload_image(token, a) for a in assets[:4]] if assets else []
    ids: list[str] = []
    urls: list[str] = []
    previous = None
    for i, text in enumerate(posts):
        final_text = text.strip()
        if link_url and i == 0 and link_url not in final_text:
            candidate = (final_text + " " + link_url).strip()
            if len(candidate) <= 280:
                final_text = candidate
        body: dict[str, Any] = {"text": final_text}
        if media_ids and i == 0:
            body["media"] = {"media_ids": media_ids}
        if previous:
            body["reply"] = {"in_reply_to_tweet_id": previous}
        r = httpx.post("https://api.x.com/2/tweets", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json=body, timeout=30.0)
        if r.status_code == 401 and conn.encrypted_refresh_token:
            token = _x_refresh(conn, db)
            r = httpx.post("https://api.x.com/2/tweets", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json=body, timeout=30.0)
        if r.status_code >= 400:
            raise RuntimeError("X could not confirm the post. Check the destination before retrying.")
        previous = str(r.json()["data"]["id"])
        ids.append(previous)
        urls.append(f"https://x.com/{conn.username or 'i'}/status/{previous}")
    return {"post_id": ids[0], "post_ids": ids, "url": urls[0], "urls": urls}


def publish_facebook(db: Session, conn: SocialConnection, posts: list[str], assets: list[MediaAsset], link_url: str = "") -> dict[str, Any]:
    token = access_token(conn, db)
    version = os.environ.get("META_GRAPH_VERSION", "v23.0")
    text = posts[0]
    if assets:
        image_url = get_public_url(assets[0].storage_key, assets[0].public_url)
        r = httpx.post(f"https://graph.facebook.com/{version}/{conn.account_id}/photos", data={"url": image_url, "caption": text, "access_token": token}, timeout=45.0)
    else:
        data = {"message": text, "access_token": token}
        if link_url:
            data["link"] = link_url
        r = httpx.post(f"https://graph.facebook.com/{version}/{conn.account_id}/feed", data=data, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("Facebook could not confirm the post. Check the destination before retrying.")
    post_id = r.json().get("post_id") or r.json().get("id")
    if not post_id:
        raise RuntimeError('Facebook did not confirm the post identifier. Check the destination before retrying.')
    post_id = str(post_id)
    return {"post_id": post_id, "post_ids": [post_id], "url": f"https://www.facebook.com/{post_id.replace('_', '/posts/')}"}


def instagram_story_eligibility(db, conn):
    """Check current account type without changing scopes or cached connections."""
    response=httpx.get(f"{instagram_graph_base(conn)}/{conn.account_id}", params={'fields':'account_type','access_token':access_token(conn,db)},timeout=20.0)
    if response.status_code>=400: raise RuntimeError('Instagram account eligibility could not be verified. Try again before publishing a Story.')
    if response.json().get('account_type') not in {'BUSINESS','INSTAGRAM_BUSINESS'}:
        raise RuntimeError('Automatic Story publishing requires an Instagram Business account. Choose Post or publish the Story in Instagram.')


def publish_instagram(db: Session, conn: SocialConnection, posts: list[str], assets: list[MediaAsset], link_url: str = "", options: dict[str, Any] | None = None) -> dict[str, Any]:
    from .publication_evidence import checkpoint
    checkpoint('validating')
    placement=(options or {}).get('format','post')
    if placement not in {'post','story'}: raise RuntimeError('Unsupported Instagram format')
    if not assets:
        raise RuntimeError("Instagram publishing requires an image or video")
    if len(assets)!=1: raise RuntimeError('Choose one Instagram image or video.')
    audio=None
    if (options or {}).get('audio'):
        from .instagram_audio import validate_selection
        try:audio=validate_selection(conn,options['audio'],assets,placement)
        except ValueError as exc:raise RuntimeError(str(exc)) from None
    if placement=='story': instagram_story_eligibility(db,conn)
    token = decrypt(conn.encrypted_audio_user_token) if audio else access_token(conn, db)
    graph = f"https://graph.facebook.com/{os.environ.get('META_GRAPH_VERSION','v23.0')}" if audio else instagram_graph_base(conn)
    caption = posts[0] if posts else ''
    if link_url and link_url not in caption:
        caption = (caption + "\n\n" + link_url).strip()
    media_url = get_public_url(assets[0].storage_key, assets[0].public_url)
    is_video = assets[0].mime_type.startswith("video/")
    create_data = {"caption": caption, "access_token": token}
    if placement=='story':
        create_data={'access_token':token,'media_type':'STORIES','video_url' if is_video else 'image_url':media_url}
    elif is_video:
        create_data.update({"media_type": "REELS", "video_url": media_url, "share_to_feed": "true"})
    else:
        create_data["image_url"] = media_url
    if audio:
        create_data['audio_configuration']=json.dumps({key:audio[key] for key in ('audio_id','audio_volume','video_volume')})
    create = httpx.post(f"{graph}/{conn.account_id}/media", data=create_data, timeout=45.0)
    if create.status_code >= 400:
        raise RuntimeError("Instagram could not prepare this media. Check the file and connection.")
    creation_id = str(create.json()["id"])
    checkpoint('container_created', container_id=creation_id)
    # Instagram creates an asynchronous media container for both images and
    # videos. Publishing before that container is FINISHED intermittently
    # fails, especially just after Meta has fetched a newly uploaded image.
    attempts = 30 if is_video else 15
    for _ in range(attempts):
        status = httpx.get(f"{graph}/{creation_id}", params={"fields": "status_code,status", "access_token": token}, timeout=20.0)
        if status.status_code >= 400:
            raise RuntimeError("Instagram media processing is unavailable. Check the destination before retrying.")
        status_code = status.json().get("status_code")
        if status_code == "FINISHED":
            break
        if status_code in {"ERROR", "EXPIRED"}:
            raise RuntimeError("Instagram could not process this media. Check its format and try another file.")
        time.sleep(2)
    else:
        raise RuntimeError("Instagram is still processing the media. Try publishing again shortly.")
    checkpoint('publish_requested', container_id=creation_id)
    publish = httpx.post(f"{graph}/{conn.account_id}/media_publish", data={"creation_id": creation_id, "access_token": token}, timeout=45.0)
    if publish.status_code >= 400:
        raise RuntimeError("Instagram could not confirm the post. Check the destination before retrying.")
    post_id = str(publish.json()["id"])
    checkpoint('published', container_id=creation_id, post_id=post_id)
    # Publishing is confirmed by the media ID; a missing link cannot undo it.
    url = None
    try:
        detail = httpx.get(f"{graph}/{post_id}", params={"fields": "permalink", "access_token": token}, timeout=20.0)
        url = detail.json().get("permalink") if detail.status_code < 400 else None
    except (httpx.HTTPError, ValueError, TypeError):
        pass
    return {"post_id": post_id, "post_ids": [post_id], "url": url, "format": placement}


def _tiktok_creator_info(token: str) -> dict[str, Any]:
    r = httpx.post("https://open.tiktokapis.com/v2/post/publish/creator_info/query/", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json={}, timeout=30.0)
    if r.status_code >= 400 or (r.json().get('error') or {}).get('code') not in {None, 'ok', 0}:
        raise RuntimeError('TikTok publishing settings are unavailable. Check permissions and reconnect TikTok.')
    return r.json().get("data", {})


def publishing_context(db: Session, user_id: int, platform: str, connection_id: int | None = None) -> dict[str, Any]:
    conn = selected_connection(db,user_id,platform,connection_id)
    result = {"platform": platform, "connection_id":conn.id,"account_id":conn.account_id,"scope":conn.scope,"username": conn.username, "display_name": conn.display_name or conn.username or conn.account_id}
    if platform == "tiktok":
        result['posting_mode'] = 'inbox' if tiktok_inbox() else 'direct'
        if tiktok_inbox():
            result['requires_tiktok_completion'] = True
            return result
        info = _tiktok_creator_info(access_token(conn, db))
        from .tiktok_policy import private_test_mode
        result.update({
            "private_test_mode": private_test_mode(),
            "username": info.get("creator_username") or result["username"],
            "display_name": info.get("creator_nickname") or result["display_name"],
            "avatar_url": info.get("creator_avatar_url") or "",
            "privacy_options": info.get("privacy_level_options") or [],
            "max_video_duration_sec": int(info.get("max_video_post_duration_sec") or 0),
            "comment_disabled": bool(info.get("comment_disabled")),
            "duet_disabled": bool(info.get("duet_disabled")),
            "stitch_disabled": bool(info.get("stitch_disabled")),
        })
    return result


def publish_tiktok(db: Session, conn: SocialConnection, posts: list[str], assets: list[MediaAsset], link_url: str = "", options: dict[str, Any] | None = None) -> dict[str, Any]:
    from .publication_evidence import checkpoint
    from .tiktok_outcomes import init_rejection
    checkpoint('tiktok_validating')
    if not assets:
        raise RuntimeError("TikTok publishing requires visual media in this Zova build")
    token = access_token(conn, db)
    upload_as_draft = tiktok_inbox()
    info = {} if upload_as_draft else _tiktok_creator_info(token)
    settings = options or {}
    if settings.get('posting_mode', 'direct') != ('inbox' if upload_as_draft else 'direct'):
        raise RuntimeError('TikTok delivery mode changed. Review this post again.')
    privacy_options = info.get("privacy_level_options") or []
    requested_privacy = str(settings.get("privacy_level") or "")
    if not upload_as_draft and requested_privacy not in privacy_options:
        raise RuntimeError("The selected TikTok privacy setting is no longer available. Review the post again.")
    privacy = requested_privacy
    is_video = assets[0].mime_type.startswith("video/")
    if upload_as_draft and (not is_video or len(assets) != 1):
        raise RuntimeError('TikTok inbox delivery requires one video in this release.')
    if not upload_as_draft:
        from .tiktok_policy import validate_direct
        context = {**info, 'privacy_options': privacy_options, 'max_video_duration_sec': info.get('max_video_post_duration_sec')}
        try:validate_direct(settings, context, posts, assets)
        except ValueError as exc:raise RuntimeError(str(exc))
    description = posts[0]
    if link_url and link_url not in description:
        description = (description + " " + link_url).strip()
    if is_video:
        source_info = {}
        if upload_as_draft:
            video = get_bytes(assets[0].storage_key)
            video_size = len(video)
            if not video_size:
                raise RuntimeError("The selected TikTok video is empty. Remove and re-add it.")
            # Round down and merge trailing bytes into the final chunk, per TikTok.
            chunk_size = min(32 * 1024 * 1024, video_size)
            total_chunks = max(1, video_size // chunk_size)
            if total_chunks > 1000:
                raise RuntimeError('This video is too large for TikTok upload.')
            source_info = {"source": "FILE_UPLOAD", "video_size": video_size, "chunk_size": chunk_size, "total_chunk_count": total_chunks}
        if upload_as_draft:
            body = {"source_info": source_info}
            endpoint = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
        else:
            body = {
                "post_info": {"title": description, "privacy_level": privacy, "disable_duet": not bool(settings.get("allow_duet")), "disable_comment": not bool(settings.get("allow_comment")), "disable_stitch": not bool(settings.get("allow_stitch")), "video_cover_timestamp_ms": 1000, "brand_content_toggle": bool(settings.get("brand_content")), "brand_organic_toggle": bool(settings.get("your_brand")), "is_aigc": bool(settings.get("is_aigc"))},
                "source_info": source_info,
            }
            endpoint = "https://open.tiktokapis.com/v2/post/publish/video/init/"
    else:
        urls = [get_public_url(a.storage_key, a.public_url) for a in assets[:10]]
        body = {
        "post_info": {"description": description, "privacy_level": privacy, "disable_comment": not bool(settings.get("allow_comment")), "auto_add_music": False, "brand_content_toggle": bool(settings.get("brand_content")), "brand_organic_toggle": bool(settings.get("your_brand"))},
        "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": urls},
        "post_mode": "DIRECT_POST",
        "media_type": "PHOTO",
        "is_aigc": bool(settings.get("is_aigc")),
        }
        endpoint = "https://open.tiktokapis.com/v2/post/publish/content/init/"
    if not upload_as_draft:
        from .tiktok_policy import direct_media_url
        if is_video:body['source_info'] = {'source': 'PULL_FROM_URL', 'video_url': direct_media_url(assets[0])}
        else:body['source_info']['photo_images'] = [direct_media_url(a) for a in assets]
    checkpoint('tiktok_publish_requested', privacy_level=privacy, posting_mode='inbox' if upload_as_draft else 'direct')
    r = httpx.post(endpoint, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}, json=body, timeout=45.0)
    payload = r.json()
    rejected = init_rejection(r.status_code, payload)
    if rejected:
        checkpoint('tiktok_rejected', **rejected)
        raise RuntimeError('TikTok rejected the publishing request.')
    if r.status_code >= 400 or (payload.get("error") or {}).get("code") not in {None, "ok", 0}:
        raise RuntimeError('TikTok publishing response could not be confirmed.')
    response_data = payload["data"]
    publish_id = response_data.get("publish_id")
    if not isinstance(publish_id, str) or not publish_id.strip() or len(publish_id) > 64:
        raise RuntimeError('TikTok publishing receipt could not be confirmed.')
    # Persist the receipt before uploads or later work, so recovery only polls it.
    checkpoint('tiktok_accepted', post_id=publish_id)
    if is_video and upload_as_draft:
        upload_url = response_data.get("upload_url")
        if not upload_url:
            raise RuntimeError("TikTok did not provide a video upload URL")
        for index in range(total_chunks):
            start = index * chunk_size
            chunk = video[start : video_size if index == total_chunks-1 else start + chunk_size]
            end = start + len(chunk) - 1
            upload = httpx.put(
                upload_url,
                content=chunk,
                headers={
                    "Content-Type": assets[0].mime_type or "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{end}/{video_size}",
                },
                timeout=120.0,
            )
            if upload.status_code >= 400:
                raise RuntimeError('TikTok video upload could not be confirmed. Check the recorded publishing status.')
    return {"post_id": publish_id, "post_ids": [publish_id], "url": None, "pending": True, "privacy_level": privacy, "requires_tiktok_completion": bool(is_video and upload_as_draft)}


def resolve_tiktok_post(db: Session, conn: SocialConnection, publish_id: str) -> dict[str, Any]:
    token = access_token(conn, db)
    r = httpx.post("https://open.tiktokapis.com/v2/post/publish/status/fetch/", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json={"publish_id": publish_id}, timeout=30.0)
    if r.status_code >= 400:
        return {"status": "unknown"}
    payload = r.json()
    if (payload.get('error') or {}).get('code') not in {None, 'ok', 0}:
        return {"status": "unknown"}
    data = payload.get("data", {})
    post_ids = data.get("publicaly_available_post_id") or []
    return {"status": data.get("status", "unknown"), "public_ids": [str(x) for x in post_ids], "fail_reason": data.get("fail_reason")}


def publish_platform(db: Session, *, user_id: int, platform: str, posts: list[str], assets: list[MediaAsset], link_url: str = "", options: dict[str, Any] | None = None, connection_id: int | None = None) -> dict[str, Any]:
    conn = selected_connection(db,user_id,platform,connection_id)
    if platform == "x":
        return publish_x(db, conn, posts, assets, link_url)
    if platform == "facebook":
        return publish_facebook(db, conn, posts, assets, link_url)
    if platform == "instagram":
        return publish_instagram(db, conn, posts, assets, link_url, options)
    if platform == "tiktok":
        return publish_tiktok(db, conn, posts, assets, link_url, options)
    raise RuntimeError("Unsupported social platform")


# ---------- Analytics ----------

def _recent_ids(db: Session, user_id: int, platform: str, limit: int = 10) -> list[str]:
    cutoff = utcnow() - timedelta(days=7)
    rows = db.scalars(select(Activity).where(Activity.user_id == user_id, Activity.platform == platform, Activity.status.in_(["published", "pending"]), Activity.platform_post_id.is_not(None), Activity.created_at >= cutoff).order_by(Activity.id.desc()).limit(limit)).all()
    return [str(r.platform_post_id) for r in rows if r.platform_post_id]


def analytics_x(db: Session, conn: SocialConnection, ids: list[str]) -> dict[str, Any]:
    if not ids:
        return {"posts": 0, "impressions": 0, "likes": 0, "replies": 0, "reposts": 0}
    token = access_token(conn, db)
    r = httpx.get("https://api.x.com/2/tweets", headers={"Authorization": f"Bearer {token}"}, params={"ids": ",".join(ids[:100]), "tweet.fields": "public_metrics,non_public_metrics,organic_metrics"}, timeout=30.0)
    if r.status_code >= 400:
        r = httpx.get("https://api.x.com/2/tweets", headers={"Authorization": f"Bearer {token}"}, params={"ids": ",".join(ids[:100]), "tweet.fields": "public_metrics"}, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("X analytics unavailable")
    out = {"posts": 0, "impressions": 0, "likes": 0, "replies": 0, "reposts": 0}
    for item in r.json().get("data", []):
        pub = item.get("public_metrics") or {}
        private = item.get("non_public_metrics") or item.get("organic_metrics") or {}
        out["posts"] += 1
        out["likes"] += int(pub.get("like_count", 0))
        out["replies"] += int(pub.get("reply_count", 0))
        out["reposts"] += int(pub.get("retweet_count", 0))
        out["impressions"] += int(private.get("impression_count", pub.get("impression_count", 0)) or 0)
    return out


def analytics_instagram(db: Session, conn: SocialConnection, ids: list[str]) -> dict[str, Any]:
    if not ids:
        return {"posts": 0, "likes": 0, "comments": 0}
    token = access_token(conn, db); graph = instagram_graph_base(conn)
    out = {"posts": 0, "likes": 0, "comments": 0}
    for pid in ids[:10]:
        r = httpx.get(f"{graph}/{pid}", params={"fields": "like_count,comments_count", "access_token": token}, timeout=20.0)
        if r.status_code < 400:
            data = r.json(); out["posts"] += 1; out["likes"] += int(data.get("like_count", 0)); out["comments"] += int(data.get("comments_count", 0))
    return out


def analytics_facebook(db: Session, conn: SocialConnection, ids: list[str]) -> dict[str, Any]:
    if not ids:
        return {"posts": 0, "reactions": 0, "comments": 0}
    token = access_token(conn, db); version = os.environ.get("META_GRAPH_VERSION", "v23.0")
    out = {"posts": 0, "reactions": 0, "comments": 0}
    for pid in ids[:10]:
        r = httpx.get(f"https://graph.facebook.com/{version}/{pid}", params={"fields": "reactions.limit(0).summary(true),comments.limit(0).summary(true)", "access_token": token}, timeout=20.0)
        if r.status_code < 400:
            d = r.json(); out["posts"] += 1; out["reactions"] += int(((d.get("reactions") or {}).get("summary") or {}).get("total_count", 0)); out["comments"] += int(((d.get("comments") or {}).get("summary") or {}).get("total_count", 0))
    return out


def analytics_tiktok(db: Session, conn: SocialConnection, ids: list[str]) -> dict[str, Any]:
    if "video.list" not in (conn.scope or "").replace(" ", ",").split(","):
        raise RuntimeError("TikTok analytics require separately approved video.list access.")
    # Activities may initially hold publish_ids; resolve them to public post IDs first.
    public_ids: list[str] = []
    for value in ids[:10]:
        if value.startswith("p_"):
            state = resolve_tiktok_post(db, conn, value)
            public_ids.extend(state.get("public_ids", []))
        else:
            public_ids.append(value)
    if not public_ids:
        return {"posts": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0, "note": "Metrics appear after TikTok makes a public post ID available."}
    token = access_token(conn, db)
    r = httpx.post("https://open.tiktokapis.com/v2/video/query/", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, params={"fields": "id,share_url,like_count,comment_count,share_count,view_count"}, json={"filters": {"video_ids": public_ids[:20]}}, timeout=30.0)
    if r.status_code >= 400:
        raise RuntimeError("TikTok analytics unavailable")
    out = {"posts": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0}
    for item in r.json().get("data", {}).get("videos", []):
        out["posts"] += 1; out["views"] += int(item.get("view_count", 0)); out["likes"] += int(item.get("like_count", 0)); out["comments"] += int(item.get("comment_count", 0)); out["shares"] += int(item.get("share_count", 0))
    return out


def follower_count(db: Session, conn: SocialConnection) -> int | None:
    token = access_token(conn, db)
    if conn.platform == "x":
        r = httpx.get(f"https://api.x.com/2/users/{conn.account_id}", headers={"Authorization": f"Bearer {token}"}, params={"user.fields": "public_metrics"}, timeout=20.0)
        if r.status_code >= 400: return None
        value = ((r.json().get("data") or {}).get("public_metrics") or {}).get("followers_count")
    elif conn.platform in {"instagram", "facebook"}:
        version = os.environ.get("META_GRAPH_VERSION", "v23.0")
        fields = "followers_count" if conn.platform == "instagram" else "followers_count,fan_count"
        graph = instagram_graph_base(conn) if conn.platform == "instagram" else f"https://graph.facebook.com/{version}"
        r = httpx.get(f"{graph}/{conn.account_id}", params={"fields": fields, "access_token": token}, timeout=20.0)
        if r.status_code >= 400: return None
        data = r.json()
        value = data.get("followers_count", data.get("fan_count"))
    elif conn.platform == "tiktok":
        if "user.info.stats" not in (conn.scope or "").replace(" ", ",").split(","): return None
        r = httpx.get("https://open.tiktokapis.com/v2/user/info/", headers={"Authorization": f"Bearer {token}"}, params={"fields": "follower_count"}, timeout=20.0)
        if r.status_code >= 400: return None
        value = ((r.json().get("data") or {}).get("user") or {}).get("follower_count")
    else:
        return None
    return value if type(value) is int and value >= 0 else None


def analytics_for_user(db: Session, user_id: int, account_only: bool = False, refresh: bool = False) -> dict[str, Any]:
    if account_only:
        from .social_reads import read_accounts
        observations, unavailable = read_accounts(db, user_id, kind='followers', refresh=refresh)
        return _account_observations(observations, unavailable)
    result: dict[str, Any] = {}
    for platform in ["x", "instagram", "facebook", "tiktok"]:
        try:
            conn = connection_for(db, user_id, platform)
        except RuntimeError:
            result[platform] = {"connected": False}
            continue
        ids = _recent_ids(db, user_id, platform)
        try:
            if platform == "x": metrics = analytics_x(db, conn, ids)
            elif platform == "instagram": metrics = analytics_instagram(db, conn, ids)
            elif platform == "facebook": metrics = analytics_facebook(db, conn, ids)
            else: metrics = analytics_tiktok(db, conn, ids)
            result[platform] = {"connected": True, "account": conn.username or conn.display_name, "followers": follower_count(db, conn), **metrics}
        except Exception as exc:
            log.warning("%s analytics unavailable", platform)
            result[platform] = {"connected": True, "account": conn.username or conn.display_name, "error": "Platform metrics unavailable"}
    totals = {"impressions": 0, "likes": 0, "comments": 0, "shares": 0, "followers": 0, "posts": 0}
    for platform, values in result.items():
        if not values.get("connected"): continue
        totals["impressions"] += int(values.get("impressions", values.get("views", 0)) or 0)
        totals["likes"] += int(values.get("likes", values.get("reactions", 0)) or 0)
        totals["comments"] += int(values.get("comments", values.get("replies", 0)) or 0)
        totals["shares"] += int(values.get("shares", values.get("reposts", 0)) or 0)
        totals["followers"] += int(values.get("followers", 0) or 0)
        totals["posts"] += int(values.get("posts", 0) or 0)
    result["_summary"] = totals
    return result



def _account_observations(observations, unavailable):
    result = {platform: {'connected': False} for platform in ('x', 'instagram', 'facebook', 'tiktok')}
    for platform, observation in observations.items():
        result[platform] = {'connected': True, 'account': observation['account'], 'followers': observation['value']}
    for platform in unavailable:
        result[platform] = {'connected': True, 'error': 'Platform metrics unavailable'}
    result['_checked_at'] = min((item['fetched_at'] for item in observations.values()), default=utcnow().isoformat())
    return result

def _recent_posts(conn, platform, token, feed_timeout):
    """Pure provider read; never receives a database session."""
    posts = []
    if platform == "x":
        response = httpx.get(f"https://api.x.com/2/users/{conn.account_id}/tweets", headers={"Authorization": f"Bearer {token}"}, params={"max_results": 10, "exclude": "retweets,replies", "tweet.fields": "created_at,public_metrics,attachments", "expansions": "attachments.media_keys", "media.fields": "url,preview_image_url,type"}, timeout=feed_timeout)
        if response.status_code >= 400: raise RuntimeError("X feed unavailable")
        media = {item.get("media_key"): item for item in response.json().get("includes", {}).get("media", [])}
        for item in response.json().get("data", []):
            metrics = item.get("public_metrics") or {}; keys = (item.get("attachments") or {}).get("media_keys") or []; visual = media.get(keys[0], {}) if keys else {}
            posts.append({"platform":"x","id":str(item.get("id")),"text":item.get("text") or "","created_at":item.get("created_at") or "","url":f"https://x.com/{conn.username or 'i'}/status/{item.get('id')}","image_url":visual.get("preview_image_url") or visual.get("url") or "","likes":metrics.get("like_count"),"comments":metrics.get("reply_count"),"shares":metrics.get("retweet_count"),"views":metrics.get("impression_count")})
    elif platform == "instagram":
        graph = instagram_graph_base(conn)
        response = httpx.get(f"{graph}/{conn.account_id}/media", params={"fields":"id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,like_count,comments_count","limit":10,"access_token":token}, timeout=feed_timeout)
        if response.status_code >= 400: raise RuntimeError("Instagram feed unavailable")
        for item in response.json().get("data", []):posts.append({"platform":"instagram","id":str(item.get("id")),"text":item.get("caption") or "","created_at":item.get("timestamp") or "","format":item.get("media_type"),"url":item.get("permalink") or "","image_url":item.get("thumbnail_url") or item.get("media_url") or "","likes":item.get("like_count"),"comments":item.get("comments_count"),"shares":None,"views":None})
    elif platform == "facebook":
        version = os.environ.get("META_GRAPH_VERSION", "v23.0")
        url = f"https://graph.facebook.com/{version}/{conn.account_id}/posts"
        page_fields = "id,message,created_time,permalink_url,full_picture,shares"
        params = {"fields": page_fields + ",reactions.limit(0).summary(true),comments.limit(0).summary(true)", "limit": 10}
        headers = {"Authorization": f"Bearer {token}"}
        response = httpx.get(url, params=params, headers=headers, timeout=feed_timeout)
        if response.status_code in (400, 403) and response.json().get("error", {}).get("code") == 10:
            # Meta can allow Page posts while denying user interaction summaries.
            params = {**params, "fields": page_fields}
            response = httpx.get(url, params=params, headers=headers, timeout=feed_timeout)
        if response.status_code >= 400: raise RuntimeError("Facebook feed unavailable")
        for item in response.json().get("data", []):posts.append({"platform":"facebook","id":str(item.get("id")),"text":item.get("message") or "","created_at":item.get("created_time") or "","url":item.get("permalink_url") or "","image_url":item.get("full_picture") or "","likes":((item.get("reactions") or {}).get("summary") or {}).get("total_count"),"comments":((item.get("comments") or {}).get("summary") or {}).get("total_count"),"shares":(item.get("shares") or {}).get("count"),"views":None})
    else:
        if "video.list" not in (conn.scope or "").replace(" ", ",").split(","):
            raise RuntimeError("TikTok feed access is not approved")
        response = httpx.post("https://open.tiktokapis.com/v2/video/list/", headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"}, params={"fields":"id,title,video_description,cover_image_url,share_url,create_time,like_count,comment_count,share_count,view_count"}, json={"max_count":10}, timeout=feed_timeout)
        if response.status_code >= 400: raise RuntimeError("TikTok feed unavailable")
        for item in response.json().get("data", {}).get("videos", []):
            created = datetime.fromtimestamp(int(item.get("create_time") or 0),tz=timezone.utc).isoformat() if item.get("create_time") else ""
            posts.append({"platform":"tiktok","id":str(item.get("id")),"text":item.get("video_description") or item.get("title") or "","created_at":created,"format":"video","url":item.get("share_url") or "","image_url":item.get("cover_image_url") or "","likes":item.get("like_count"),"comments":item.get("comment_count"),"shares":item.get("share_count"),"views":item.get("view_count")})
    return posts


def recent_posts_for_user(db: Session, user_id: int, limit: int = 12, *, quick: bool = False, refresh: bool = False) -> dict[str, Any]:
    from .social_reads import read_accounts
    observations, unavailable = read_accounts(db, user_id, kind='feed', quick=quick, refresh=refresh)
    return _feed_observations(observations, unavailable, limit)


def _feed_observations(observations, unavailable, limit):
    posts = [post for observation in observations.values() for post in observation['value']]
    posts.sort(key=lambda item: item.get('created_at') or '', reverse=True)
    checked = min((item['fetched_at'] for item in observations.values()), default=utcnow().isoformat())
    return {'posts': posts[:max(1, min(limit, 30))], 'unavailable': unavailable, 'fetched_at': checked}


def recent_content_for_connection(db: Session, conn: SocialConnection, limit: int = 20) -> list[str]:
    """Read recent creator-authored content for voice learning."""
    token = access_token(conn, db)
    if conn.platform == "x":
        r = httpx.get(f"https://api.x.com/2/users/{conn.account_id}/tweets", headers={"Authorization": f"Bearer {token}"}, params={"max_results": max(5, min(limit, 100)), "tweet.fields": "created_at", "exclude": "retweets,replies"}, timeout=30.0)
        if r.status_code >= 400: raise RuntimeError("X recent posts are unavailable")
        return [str(x.get("text", "")).strip() for x in r.json().get("data", []) if x.get("text")]
    if conn.platform in {"instagram", "facebook"}:
        version = os.environ.get("META_GRAPH_VERSION", "v23.0")
        edge = "media" if conn.platform == "instagram" else "posts"
        fields = "caption,timestamp" if conn.platform == "instagram" else "message,created_time"
        graph = instagram_graph_base(conn) if conn.platform == "instagram" else f"https://graph.facebook.com/{version}"
        r = httpx.get(f"{graph}/{conn.account_id}/{edge}", params={"fields": fields, "limit": limit, "access_token": token}, timeout=30.0)
        if r.status_code >= 400: raise RuntimeError(f"{conn.platform.title()} recent posts are unavailable")
        key = "caption" if conn.platform == "instagram" else "message"
        return [str(x.get(key, "")).strip() for x in r.json().get("data", []) if x.get(key)]
    if conn.platform == "tiktok":
        if "video.list" not in (conn.scope or "").replace(" ", ",").split(","): return []
        r = httpx.post("https://open.tiktokapis.com/v2/video/list/", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, params={"fields": "id,title,video_description,create_time"}, json={"max_count": min(limit, 20)}, timeout=30.0)
        if r.status_code >= 400: raise RuntimeError("TikTok recent posts are unavailable")
        videos = (r.json().get("data") or {}).get("videos", [])
        return [str(x.get("video_description") or x.get("title") or "").strip() for x in videos if x.get("video_description") or x.get("title")]
    return []


def recent_content_for_user(db: Session, user_id: int) -> list[str]:
    rows = db.scalars(select(SocialConnection).where(SocialConnection.user_id == user_id, SocialConnection.active.is_(True))).all()
    content: list[str] = []
    for conn in rows:
        try: content.extend(recent_content_for_connection(db, conn))
        except Exception: log.warning("%s voice scan failed", conn.platform)
    return content[:60]


def performance_for_user(db, user_id, *, refresh=False):
    """Overlap independent provider reads, keeping ORM work on this thread.

    Each collector revalidates grants before returning even cached observations.
    No session is passed to a provider worker and no publishing path is changed.
    """
    from .social_reads import read_accounts
    accounts = read_accounts(db, user_id, kind='followers', refresh=refresh, deferred=True)
    posts = read_accounts(db, user_id, kind='feed', refresh=refresh, deferred=True)
    return _account_observations(*accounts()), _feed_observations(*posts(), 30)
