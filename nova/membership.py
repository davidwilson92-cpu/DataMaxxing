"""Account access with isolated, explicitly configured App Review sandbox accounts."""
import os
import time
import uuid
from datetime import timezone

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
    stripe = billing.owned_account(db, user.id, 'live')
    apple = billing.owned_account(db, user.id, 'apple-prod')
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


def _paid_staging():
    return (os.getenv('RENDER_SERVICE_ID') == 'srv-dca4ii6k1f9s738ole9g'
            and os.getenv('PUBLIC_BASE_URL') == 'https://zova-social-paid-staging.onrender.com'
            and apple_mode() == 'apple-test' and billing.mode() == 'test')


def has_staging_grant(db, user):
    return _paid_staging() and account_access(db, user).get('provider') == 'qa-grant'


def _staging_premium_end(db, user, apple, stripe, now):
    """Single operator-issued, non-renewing QA grant. Never a provider subscription."""
    if (not _paid_staging()
            or not user.active or user.stripe_customer_id or user.stripe_subscription_id
            or not apple or apple.user_id != user.id or apple.mode != 'apple-test'
            or apple.status != 'none' or apple.apple_state or apple.subscription_id or apple.purchase_pending
            or (stripe and (stripe.status != 'none' or stripe.checkout_session or stripe.subscription_id))):
        return None
    grant = db.get(BillingAccount, 'qa:premium')
    if (not grant or grant.mode != 'qa-grant' or grant.user_id != user.id or grant.status != 'granted'
            or grant.customer_id or grant.subscription_id or not grant.synced_at or not grant.period_end):
        return None
    issued = grant.synced_at
    if issued.tzinfo is None:  # SQLite stores our UTC timestamps without an offset.
        issued = issued.replace(tzinfo=timezone.utc)
    if issued.timestamp() <= now < grant.period_end <= issued.timestamp() + 30 * 86400:
        return grant.period_end


def account_access(db, user):
    sandbox = apple_mode() == 'apple-test'
    review = is_apple_review_user(db, user)
    stripe = None if review else billing.owned_account(db, user.id, 'test' if sandbox else 'live')
    scope = 'apple-test' if review else apple_mode()
    apple = billing.owned_account(db, user.id, scope) if scope else None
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
                    expires=end, renewing=not row.cancel_at_period_end, product_id=row.price_id,
                    next_product_id=row.next_price_id, renewal_at=row.renewal_at,
                    billing_state=row.apple_state if provider == 'apple' else row.status)
    end = _staging_premium_end(db, user, apple, stripe, now)
    if end:
        return dict(active=True, provider='qa-grant', tier='premium', status='temporary_access',
                    expires=end, renewing=False, product_id=None, next_product_id=None,
                    renewal_at=None, billing_state='temporary_access')
    return dict(active=False, status=apple.apple_state if apple and apple.apple_state else 'none')


def apple_account(db, user, scope):
    db.execute(update(User).where(User.id == user.id).values(updated_at=User.updated_at))
    key = f'{user.id}:{scope}'
    row = billing.owned_account(db, user.id, scope, refresh=True)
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
        row = billing.owned_account(db, user.id, scope)
        if row is None:
            row = apple_account(db, user, scope)
            db.commit()
        info['account_token'] = row.customer_id
        info['purchase_pending'] = bool(row.purchase_pending)
    return info


def refresh_apple(db, user):
    scope = apple_scope(db, user)
    if not scope:
        return
    row = apple_account(db, user, scope)
    if row.subscription_id:
        verifier, client = services_for_scope(scope)
        sync_apple(db, row, row.subscription_id, verifier, client)
    db.commit()


@router.post('/api/native/subscription/refresh')
def refresh_subscription(request: Request, db=Depends(get_db)):
    user = current_user(request)
    refresh_apple(db, user)
    return presentation(db, user)


class PurchaseIntent(BaseModel):
    product_id: str


@router.post('/api/native/subscription/prepare')
def prepare_purchase(body: PurchaseIntent, request: Request, db=Depends(get_db)):
    user = current_user(request)
    if body.product_id not in PRODUCTS:
        raise HTTPException(400, 'Choose an available Apple plan.')
    scope = apple_scope(db, user)
    if not scope or not apple_purchases_ready(scope):
        raise HTTPException(503, 'Apple purchases are unavailable.')
    # Same user lock as web checkout: reserve one billing journey before presenting Apple.
    row = apple_account(db, user, scope)
    if has_staging_grant(db, user):
        raise HTTPException(409, 'Temporary Premium access is already enabled. No purchase is needed.')
    if not is_apple_review_user(db, user):
        # Turning off new web checkout must not hide outstanding web billing.
        web_scope = 'live' if scope == 'apple-prod' else 'test'
        stripe = billing.owned_account(db, user.id, web_scope, refresh=True)
        if web_scope == 'live' and not stripe and (user.stripe_customer_id or user.stripe_subscription_id
                                                    or user.subscription_status in billing.BLOCKING):
            if billing.mode() != web_scope:
                raise HTTPException(409, 'Contact support to verify your web subscription before purchasing.')
            stripe = billing._locked(db, user.id)
        if stripe and billing.mode() != web_scope and (stripe.customer_id or billing.unresolved_identity(stripe)):
            raise HTTPException(409, 'Refresh your web billing status before purchasing.')
        if billing.unresolved_identity(stripe):
            raise HTTPException(409, 'Contact support to verify your existing web subscription before purchasing.')
        if stripe and stripe.customer_id:
            # The checkout key is committed before Stripe is contacted. No
            # saved session ID yet can also mean a lost provider response.
            if stripe.checkout_key and not stripe.checkout_session:
                raise HTTPException(409, 'Your web checkout is unconfirmed. Resume the same plan on the web or contact support before purchasing.')
            try:
                billing._sync(db, stripe)
                if stripe.status in billing.BLOCKING:
                    raise HTTPException(409, 'Your subscription is managed on the web. Manage it in Billing before starting an Apple subscription.')
                if stripe.checkout_session and not billing.checkout_closed(stripe, billing.fetch_checkout_session(stripe.checkout_session)):
                    raise HTTPException(409, 'A web checkout is open or processing. Finish or close that billing journey before subscribing with Apple.')
            except RuntimeError as error:
                raise HTTPException(503, 'Unable to verify web billing. Please retry before purchasing.') from error
    if row.subscription_id:
        verifier, client = services_for_scope(scope)
        sync_apple(db, row, row.subscription_id, verifier, client)
    if row.status in {'active', 'trialing'} and row.period_end and row.period_end > time.time():
        db.commit()
        raise HTTPException(409, 'You already have an Apple subscription. Use Manage Apple subscription to change your plan.')
    if row.apple_state == 'billing_retry' or row.purchase_pending:
        db.commit()
        raise HTTPException(409, 'An Apple payment is pending. Restore purchases or manage your Apple subscription before trying again.')
    row.purchase_pending = True
    row.revision += 1
    db.commit()
    return {'ready': True, 'intent_revision': row.revision}


class CancelIntent(BaseModel):
    intent_revision: int = Field(ge=1)


@router.post('/api/native/subscription/cancel-intent')
def cancel_purchase_intent(body: CancelIntent, request: Request, db=Depends(get_db)):
    user = current_user(request)
    scope = apple_scope(db, user)
    if scope:
        row = apple_account(db, user, scope)
        if row.revision != body.intent_revision:
            raise HTTPException(409, 'This purchase request has changed. Restore purchases to check its status.')
        row.purchase_pending = False
        db.commit()
    return {'cancelled': True}


def refresh_legacy_stripe(db, user):
    """Migrate verified pre-catalog subscribers on their first billing visit."""
    if is_apple_review_user(db, user):
        return
    if not billing.require_subscription() or billing.mode() != 'live' or not user.stripe_customer_id:
        return
    row = billing.owned_account(db, user.id, 'live')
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
    if row.customer_id != token:
        raise HTTPException(409, 'Restore using the Zova account used to subscribe.')
    sync_apple(db, row, original.originalTransactionId, verifier, client)
    if row.status in {'active', 'trialing'} and row.period_end and row.period_end > time.time():
        row.purchase_pending = False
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
            candidates.append((active, end, tx, renewal, in_grace, item.status))
    if not candidates:
        raise HTTPException(409, 'No matching Apple subscription was found.')
    active, end, tx, renewal, in_grace, state = max(candidates, key=lambda c: c[:2])
    row.price_id, row.period_end = tx.productId, end // 1000
    row.subscription_id = tx.originalTransactionId
    row.status = ('trialing' if tx.offerDiscountType == 'FREE_TRIAL' and not in_grace else 'active') if active else 'expired'
    row.cancel_at_period_end = renewal.autoRenewStatus == 0
    next_product = getattr(renewal, 'autoRenewProductId', None)
    row.next_price_id = next_product if not row.cancel_at_period_end and next_product in PRODUCTS and next_product != tx.productId else None
    row.renewal_at = (getattr(renewal, 'renewalDate', None) or tx.expiresDate or 0) // 1000 or None
    row.apple_state = {1: 'active', 2: 'expired', 3: 'billing_retry', 4: 'grace_period', 5: 'revoked'}.get(state, 'unknown')
    row.synced_at = utcnow()
    return renewal


@router.post('/api/native/subscription/transaction')
def deliver(body: SignedPurchase, request: Request, db=Depends(get_db)):
    from appstoreserverlibrary.signed_data_verifier import VerificationException, VerificationStatus
    from appstoreserverlibrary.api_client import APIException
    from requests.exceptions import RequestException
    user = current_user(request)
    try:
        reconcile(db, body.transaction, user)
    except VerificationException as error:
        db.rollback()
        if error.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
            raise HTTPException(503, 'Apple verification is temporarily unavailable. Try Restore purchases again later; do not start another payment.') from error
        raise HTTPException(400, 'This Apple purchase could not be verified. Use Restore purchases with the Zova account used to subscribe. If it still fails, contact support; do not start another payment.') from error
    except (APIException, RequestException) as error:
        db.rollback()
        raise HTTPException(503, 'Apple subscription status is temporarily unavailable. Try Restore purchases again later; do not start another payment.') from error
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
