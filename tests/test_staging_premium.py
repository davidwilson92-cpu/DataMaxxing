from datetime import timedelta

import pytest
from fastapi import HTTPException

from nova import allowances, billing, membership
from nova.db import BillingAccount, SessionLocal, User, utcnow
from test_account_integrity import account


@pytest.fixture
def staged(monkeypatch):
    _, uid, _, _ = account()
    _, other, _, _ = account()
    monkeypatch.setenv('RENDER_SERVICE_ID', 'srv-dca4ii6k1f9s738ole9g')
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://zova-social-paid-staging.onrender.com')
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.setenv('STRIPE_MODE', 'test')
    monkeypatch.setenv('REQUIRE_SUBSCRIPTION', 'true')
    monkeypatch.setattr(membership, 'apple_purchases_ready', lambda scope: True)
    with SessionLocal() as db:
        user = db.get(User, uid)
        apple = membership.apple_account(db, user, 'apple-test')
        membership.apple_account(db, db.get(User, other), 'apple-test')
        now = utcnow()
        grant = BillingAccount(key='qa:premium', user_id=uid, mode='qa-grant', status='granted',
                               synced_at=now, period_end=int(now.timestamp()) + 30 * 86400)
        db.add(grant)
        db.flush()
        yield db, user, apple, grant, db.get(User, other)
        db.rollback()


def test_staging_access_and_checkout(monkeypatch, staged):
    db, user, apple, grant, other = staged
    info = membership.presentation(db, user)
    assert info['required'] and info['active'] and info['tier'] == 'premium'
    assert info['expires'] == grant.period_end and not info['renewing'] and not info['product_id']
    assert info['account_token'] == apple.customer_id
    assert allowances.tier(db, user.id) == 'premium'
    assert not membership.presentation(db, other)['active']
    assert not billing.summary(db, user)['checkout_enabled']
    monkeypatch.setattr(membership, 'current_user', lambda request: user)
    with pytest.raises(HTTPException, match='Temporary Premium') as blocked:
        membership.prepare_purchase(membership.PurchaseIntent(product_id=membership.PREFIX+'basic.monthly'), None, db)
    assert blocked.value.status_code == 409
    monkeypatch.setattr(billing, 'checkout_enabled', lambda: True)
    monkeypatch.setattr(billing, 'plans', lambda *args: {'monthly': 'example'})
    with pytest.raises(ValueError, match='Temporary Premium'):
        billing.create_checkout(db, user, 'https://test.invalid')
    assert apple.status == 'none' and not apple.purchase_pending and not apple.subscription_id


def test_staging_scope_and_expiry(monkeypatch, staged):
    db, user, apple, grant, _ = staged
    for key, value in [('RENDER_SERVICE_ID', 'another-service'), ('PUBLIC_BASE_URL', 'https://example.test'),
                       ('APPLE_BILLING_ENVIRONMENT', 'Production'), ('STRIPE_MODE', 'off')]:
        with monkeypatch.context() as env:
            env.setenv(key, value)
            assert not membership.account_access(db, user)['active']
    for obj, field, value in [(grant, 'status', 'revoked'), (user, 'active', False),
                              (grant, 'mode', 'test'), (grant, 'period_end', grant.period_end+1),
                              (grant, 'synced_at', utcnow()+timedelta(hours=1)),
                              (apple, 'purchase_pending', True), (apple, 'apple_state', 'billing_retry')]:
        with monkeypatch.context() as change:
            change.setattr(obj, field, value)
            assert not membership.account_access(db, user)['active']
    assert membership.account_access(db, user)['active']
    monkeypatch.setattr(membership.time, 'time', lambda: grant.period_end)
    assert not membership.account_access(db, user)['active']
    assert allowances.tier(db, user.id) is None


def test_real_access_takes_priority(staged):
    db, user, apple, grant, _ = staged
    apple.status, apple.period_end = 'active', grant.period_end-100
    apple.price_id = membership.PREFIX+'basic.monthly'
    info = membership.account_access(db, user)
    assert (info['provider'], info['tier']) == ('apple', 'basic')
    apple.status, apple.apple_state = 'expired', 'expired'
    assert not membership.account_access(db, user)['active']
