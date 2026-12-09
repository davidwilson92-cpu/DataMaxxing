"""Account access with isolated, explicitly configured App Review sandbox accounts."""
import os
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from . import billing
from .db import BillingAccount, User, get_db, utcnow
from .security import current_user

router = APIRouter()
PREFIX = 'com.zovasocial.app.'
PRODUCTS = {PREFIX + tier + '.' + period: tier for tier in ('basic', 'premium')
            for period in ('annual', 'monthly')}


def apple_mode():
    environment = os.environ.get('APPLE_BILLING_ENVIRONMENT')
    if environment == 'Sandbox' and billing.mode() == 'live':
        raise RuntimeError('Sandbox Apple purchases require an isolated test deployment.')
    return {'Production': 'apple-prod', 'Sandbox': 'apple-test'}.get(environment)


def apple_review_user_ids():
    """Only operators can designate existing, dedicated review accounts."""
    value = os.environ.get('APPLE_REVIEW_USER_IDS', '').strip()
    if not value:
        return frozenset()
    parts = [part.strip() for part in value.split(',')]
    if any(not part.isascii() or not part.isdecimal() or len(part) > 19
           or not 0 < int(part) <= 9223372036854775807 for part in parts):
        raise RuntimeError('APPLE_REVIEW_USER_IDS must contain positive user IDs.')
    return frozenset(int(part) for part in parts)


def configured_review_user_ids():
    try:
        return apple_review_user_ids()
    except RuntimeError:
        # Misconfiguration disables review routing, never ordinary paid access.
        return frozenset()


def is_apple_review_user(db, user):
    if apple_mode() != 'apple-prod' or not user or not user.active or user.id not in configured_review_user_ids():
        return False
    # A mistaken allowlist entry must never move an existing customer to test
    # access or hide their real billing portal. Use a dedicated review account.
    if user.stripe_customer_id or user.stripe_subscription_id:
        return False
    stripe = db.get(BillingAccount, f'{user.id}:live')
    apple = db.get(BillingAccount, f'{user.id}:apple-prod')
    if stripe and (stripe.customer_id or stripe.subscription_id or stripe.status in billing.BLOCKING):
        return False
    if apple and (apple.subscription_id or apple.status in billing.BLOCKING):
        return False
    return True


def apple_scope(db, user):
    return 'apple-test' if is_apple_review_user(db, user) else apple_mode()


def services_for_scope(scope):
    if scope == apple_mode():
        return apple_services()
    if scope == 'apple-test' and apple_mode() == 'apple-prod':
        return apple_services('Sandbox')
    raise HTTPException(503, 'Apple subscriptions are unavailable.')


def apple_review_ready():
    """No identifiers are exposed; require services and an eligible real account."""
    try:
        ids = apple_review_user_ids()
        if apple_mode() != 'apple-prod' or not ids:
            return False
        apple_services('Sandbox')
        from .db import SessionLocal
        with SessionLocal() as db:
            return any(is_apple_review_user(db, user) for user in
                       db.scalars(select(User).where(User.id.in_(ids), User.active.is_(True))))
    except (OSError, KeyError, ValueError, RuntimeError, SQLAlchemyError):
        return False


def account_access(db, user):
    sandbox = apple_mode() == 'apple-test'
    review = is_apple_review_user(db, user)
    stripe = None if review else db.get(BillingAccount, f"{user.id}:{'test' if sandbox else 'live'}")
    scope = 'apple-test' if review else apple_mode()
    apple = db.get(BillingAccount, f'{user.id}:{scope}') if scope else None
    now = time.time()
    choices = []
    for row, provider in ((stripe, 'stripe'), (apple, 'apple')):
        if row and row.status in {'active', 'trialing'} and row.period_end and row.period_end > now:
            tier = (PRODUCTS.get(row.price_id) if provider == 'apple'
                    else (billing.plan_for_price(row.price_id) or '').split('_')[0])
            if provider == 'stripe' and tier in {'monthly', 'annual'}:
                tier = 'basic'
            if tier in ('basic', 'premium'):
                choices.append((tier == 'premium', row.period_end, provider, tier, row))
    if choices:
        _, end, provider, tier, row = max(choices, key=lambda choice: choice[:2])
        return dict(active=True, provider=provider, tier=tier, status=row.status,
                    expires=end, renewing=not row.cancel_at_period_end)
    return dict(active=False, status='none')


def apple_account(db, user, scope):
    db.execute(update(User).where(User.id == user.id).values(updated_at=User.updated_at))
    key = f'{user.id}:{scope}'
    row = db.get(BillingAccount, key)
    if row is None:
        row = BillingAccount(key=key, user_id=user.id, mode=scope, customer_id=str(uuid.uuid4()))
        db.add(row)
        db.flush()
    return row


def apple_purchases_ready(scope=None):
    scope = scope or apple_mode()
    if not scope:
        return False
    try:
        services_for_scope(scope)
    except (OSError, KeyError, ValueError, RuntimeError):
        return False
    return True


def presentation(db, user):
    refresh_legacy_stripe(db, user)
    info = account_access(db, user)
    scope = apple_scope(db, user)
    info.update(required=billing.require_subscription(), native_purchases=apple_purchases_ready(scope))
    if scope:
        row = db.get(BillingAccount, f'{user.id}:{scope}')
        if row is None:
            row = apple_account(db, user, scope)
            db.commit()
        info['account_token'] = row.customer_id
    return info


def refresh_legacy_stripe(db, user):
    """Migrate verified pre-catalog subscribers on their first billing visit."""
    if is_apple_review_user(db, user):
        return
    if not billing.require_subscription() or billing.mode() != 'live' or not user.stripe_customer_id:
        return
    row = db.get(BillingAccount, f'{user.id}:live')
    if row and row.synced_at:
        return
    if not billing.configured():
        raise HTTPException(503, 'Your existing subscription needs verification. Please retry.')
    try:
        billing.refresh(db, user)
    except RuntimeError as error:
        db.rollback()
        raise HTTPException(503, 'Unable to verify your existing subscription. Please retry.') from error


class SignedPurchase(BaseModel):
    transaction: str = Field(min_length=1, max_length=65000)


def apple_services(environment_name=None):
    from pathlib import Path
    from appstoreserverlibrary.api_client import AppStoreServerAPIClient
    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier
    environment = Environment(environment_name or os.environ['APPLE_BILLING_ENVIRONMENT'])
    roots = [p.read_bytes() for p in Path(os.environ['APPLE_ROOT_CERT_DIR']).glob('*.cer')]
    if not roots:
        raise RuntimeError('Apple trust roots unavailable')
    bundle = 'com.zovasocial.app'
    verifier = SignedDataVerifier(roots, True, environment, bundle, 6824416979)
    signing_key = os.environ.get('APPLE_BILLING_PRIVATE_KEY')
    key_bytes = signing_key.encode('ascii') if signing_key else Path(os.environ['APPLE_BILLING_KEY_PATH']).read_bytes()
    client = AppStoreServerAPIClient(key_bytes,
                                     os.environ['APPLE_BILLING_KEY_ID'],
                                     os.environ['APPLE_BILLING_ISSUER_ID'], bundle, environment)
    return verifier, client


def reconcile(db, signed, expected_user=None):
    scope = apple_scope(db, expected_user) if expected_user else apple_mode()
    if not scope:
        raise HTTPException(503, 'Apple subscriptions are unavailable.')
    verifier, client = services_for_scope(scope)
    reconcile_in_scope(db, signed, scope, verifier, client, expected_user)


def reconcile_in_scope(db, signed, scope, verifier, client, expected_user=None):
    """Scope is server-selected. Verify before looking up or changing ownership."""
    original = verifier.verify_and_decode_signed_transaction(signed)
    token = str(original.appAccountToken).lower()
    owner = db.scalar(select(BillingAccount).where(BillingAccount.mode == scope,
                                                  BillingAccount.customer_id == token))
    if not owner or (expected_user and owner.user_id != expected_user.id):
        raise HTTPException(409, 'Restore using the Zova account used to subscribe.')
    user = db.get(User, owner.user_id)
    if not user or (scope == 'apple-test' and apple_mode() == 'apple-prod'
                    and not is_apple_review_user(db, user)):
        raise HTTPException(409, 'This sandbox purchase is not enabled for this account.')
    row = apple_account(db, user, scope)
    sync_apple(db, row, original.originalTransactionId, verifier, client)
    db.commit()


def sync_apple(db, row, original_id, verifier, client):
    token = row.customer_id
    # Read current state under the same account lock for delayed and repeated events.
    latest = client.get_all_subscription_statuses(original_id)
    candidates = []
    for group in latest.data or []:
        for item in group.lastTransactions or []:
            tx = verifier.verify_and_decode_signed_transaction(item.signedTransactionInfo)
            if str(tx.appAccountToken).lower() != token or tx.productId not in PRODUCTS:
                continue
            renewal = verifier.verify_and_decode_renewal_info(item.signedRenewalInfo)
            if renewal.originalTransactionId != tx.originalTransactionId:
                raise HTTPException(503, 'Subscription status needs verification.')
            grace_end = getattr(renewal, 'gracePeriodExpiresDate', None) or 0
            in_grace = item.status == 4 and grace_end > int(time.time() * 1000)
            active = (item.status == 1 or in_grace) and not tx.revocationDate and not tx.isUpgraded
            end = grace_end if in_grace else tx.expiresDate or 0
            candidates.append((active, end, tx, renewal, in_grace))
    if not candidates:
        raise HTTPException(409, 'No matching Apple subscription was found.')
    active, end, tx, renewal, in_grace = max(candidates, key=lambda c: c[:2])
    row.price_id, row.period_end = tx.productId, end // 1000
    row.subscription_id = tx.originalTransactionId
    row.status = ('trialing' if tx.offerDiscountType == 'FREE_TRIAL' and not in_grace else 'active') if active else 'expired'
    row.cancel_at_period_end = renewal.autoRenewStatus == 0
    row.synced_at = utcnow()
    return renewal


@router.post('/api/native/subscription/transaction')
def deliver(body: SignedPurchase, request: Request, db=Depends(get_db)):
    user = current_user(request)
    reconcile(db, body.transaction, user)
    return presentation(db, user)


class Notification(BaseModel):
    signedPayload: str = Field(min_length=1, max_length=150000)


@router.post('/apple/subscription-notifications')
def notify(body: Notification, db=Depends(get_db)):
    from appstoreserverlibrary.models.NotificationTypeV2 import NotificationTypeV2
    from appstoreserverlibrary.signed_data_verifier import VerificationException, VerificationStatus
    if not apple_mode():
        raise HTTPException(503, 'Apple notifications are unavailable.')
    scope = apple_mode()
    verifier, client = apple_services()
    try:
        notice = verifier.verify_and_decode_notification(body.signedPayload)
    except VerificationException as error:
        # Never route based on unsigned payload fields or on a signature failure.
        mismatch = error.status in {VerificationStatus.INVALID_ENVIRONMENT, VerificationStatus.INVALID_APP_IDENTIFIER}
        if (not mismatch or scope != 'apple-prod'
                or not configured_review_user_ids()):
            raise
        scope = 'apple-test'
        verifier, client = services_for_scope(scope)
        notice = verifier.verify_and_decode_notification(body.signedPayload)
        if notice.notificationType == NotificationTypeV2.TEST:
            return {'received': True}  # Verified transport check; no entitlement mutation.
        if not notice.data or not notice.data.signedTransactionInfo:
            raise HTTPException(409, 'A sandbox review notification requires a known purchase.')
    if notice.data and notice.data.signedTransactionInfo:
        if scope == 'apple-test' and apple_mode() == 'apple-test':
            # The existing staging callback remains authoritative for local
            # purchases. Only a verified, unknown-owner event may be relayed to
            # the separately verified production App Review handler.
            original = verifier.verify_and_decode_signed_transaction(notice.data.signedTransactionInfo)
            owner = db.scalar(select(BillingAccount).where(
                BillingAccount.mode == scope,
                BillingAccount.customer_id == str(original.appAccountToken).lower()))
            if owner is None:
                from .apple_notification_relay import relay_review_notification
                if relay_review_notification(body.signedPayload):
                    return {'received': True}
        reconcile_in_scope(db, notice.data.signedTransactionInfo, scope, verifier, client)
    return {'received': True}
