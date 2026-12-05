"""Account-level access. Sandbox records are readable only on a sandbox deployment."""
import os
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update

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


def account_access(db, user):
    sandbox = apple_mode() == 'apple-test'
    stripe = db.get(BillingAccount, f"{user.id}:{'test' if sandbox else 'live'}")
    apple = db.get(BillingAccount, f'{user.id}:{apple_mode()}') if apple_mode() else None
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


def apple_purchases_ready():
    if not apple_mode():
        return False
    try:
        apple_services()
    except (OSError, KeyError, ValueError, RuntimeError):
        return False
    return True


def presentation(db, user):
    refresh_legacy_stripe(db, user)
    info = account_access(db, user)
    scope = apple_mode()
    info.update(required=billing.require_subscription(), native_purchases=apple_purchases_ready())
    if scope:
        row = db.get(BillingAccount, f'{user.id}:{scope}')
        if row is None:
            row = apple_account(db, user, scope)
            db.commit()
        info['account_token'] = row.customer_id
    return info


def refresh_legacy_stripe(db, user):
    """Migrate verified pre-catalog subscribers on their first billing visit."""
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


def apple_services():
    from pathlib import Path
    from appstoreserverlibrary.api_client import AppStoreServerAPIClient
    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier
    environment = Environment(os.environ['APPLE_BILLING_ENVIRONMENT'])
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
    scope = apple_mode()
    if not scope:
        raise HTTPException(503, 'Apple subscriptions are unavailable.')
    verifier, client = apple_services()
    original = verifier.verify_and_decode_signed_transaction(signed)
    token = str(original.appAccountToken).lower()
    owner = db.scalar(select(BillingAccount).where(BillingAccount.mode == scope,
                                                  BillingAccount.customer_id == token))
    if not owner or (expected_user and owner.user_id != expected_user.id):
        raise HTTPException(409, 'Restore using the Zova account used to subscribe.')
    row = apple_account(db, db.get(User, owner.user_id), scope)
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
            active = item.status == 1 and not tx.revocationDate and not tx.isUpgraded
            candidates.append((active, tx.expiresDate or 0, tx, renewal))
    if not candidates:
        raise HTTPException(409, 'No matching Apple subscription was found.')
    active, end, tx, renewal = max(candidates, key=lambda c: c[:2])
    row.price_id, row.period_end = tx.productId, end // 1000
    row.subscription_id = tx.originalTransactionId
    row.status = ('trialing' if tx.offerDiscountType == 'FREE_TRIAL' else 'active') if active else 'expired'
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
    if not apple_mode():
        raise HTTPException(503, 'Apple notifications are unavailable.')
    verifier, _ = apple_services()
    notice = verifier.verify_and_decode_notification(body.signedPayload)
    if notice.data and notice.data.signedTransactionInfo:
        reconcile(db, notice.data.signedTransactionInfo)
    return {'received': True}
