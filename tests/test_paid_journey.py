import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from test_account_integrity import account
from nova import membership, trial_reminders
from nova.db import SessionLocal, User, utcnow


def test_us_catalog_uses_distinct_prices_and_lists_annual_first(monkeypatch):
    from nova import billing
    client, uid, *_ = account()
    for plan in billing.US_PRICES:
        monkeypatch.setenv(f'STRIPE_{plan.upper()}_USD_PRICE_ID', f'price_us_{plan}')
    with SessionLocal() as db:
        user = db.get(User, uid)
        user.country_code = 'US'
        db.commit()
        assert list(billing.summary(db, user)['plans'])[:2] == ['basic_annual', 'premium_annual']
        assert billing.plan_for_price('price_us_premium_monthly') == 'premium_monthly'
    assert '$129.00' in client.get('/subscribe').text


def test_legacy_paid_user_resumes_without_new_checkout(monkeypatch):
    from nova import billing
    client, uid, *_ = account()
    monkeypatch.setenv('REQUIRE_SUBSCRIPTION', 'true')
    monkeypatch.setenv('STRIPE_MODE', 'live')
    monkeypatch.setenv('STRIPE_MONTHLY_PRICE_ID', 'price_legacy')
    monkeypatch.setenv('STRIPE_BASIC_MONTHLY_PRICE_ID', 'price_current')
    monkeypatch.setattr(billing, 'configured', lambda: True)
    with SessionLocal() as db:
        user = db.get(User, uid)
        user.stripe_customer_id = 'cus_legacy'
        user.stripe_subscription_id = 'sub_legacy'
        user.subscription_status = 'active'
        db.commit()
    def provider(method, path, data=None):
        assert (method,path) == ('GET','/subscriptions')
        return {'data':[{'id':'sub_legacy','customer':'cus_legacy','status':'active','livemode':True,
                         'current_period_end':int(time.time())+86400,
                         'items':{'data':[{'price':{'id':'price_legacy'}}]}}]}
    monkeypatch.setattr(billing, '_request', provider)
    info = client.get('/api/native/account').json()['billing']
    assert info['active'] and info['provider'] == 'stripe' and info['tier'] == 'basic'


def test_closed_access_keeps_billing_and_account_reachable(monkeypatch):
    client, uid, *_ = account()
    monkeypatch.setenv('REQUIRE_SUBSCRIPTION', 'true')
    monkeypatch.setenv('STRIPE_MODE', 'test')
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    response = client.get('/studio', headers={'accept': 'text/html'}, follow_redirects=False)
    assert response.status_code == 303 and response.headers['location'] == '/subscribe'
    assert client.get('/subscribe').status_code == 200
    info = client.get('/api/native/account').json()['billing']
    assert info['required'] and not info['active'] and info['account_token']
    monkeypatch.delenv('APPLE_ROOT_CERT_DIR', raising=False)
    assert client.get('/api/native/account').json()['billing']['native_purchases'] is False
    monkeypatch.setattr(membership, 'apple_services', lambda: (object(), object()))
    assert client.get('/api/native/account').json()['billing']['native_purchases'] is True
    assert client.get('/api/native/account').json()['billing']['account_token'] == info['account_token']
    assert client.get('/api/native/schedule-summary').status_code == 402
    with SessionLocal() as db:
        row = membership.apple_account(db, db.get(User, uid), 'apple-test')
        row.status, row.period_end = 'trialing', int(time.time()) + 100
        row.price_id = membership.PREFIX + 'premium.annual'
        db.commit()
    assert client.get('/api/native/account').json()['billing']['tier'] == 'premium'
    with SessionLocal() as db:
        row = membership.apple_account(db, db.get(User, uid), 'apple-test')
        row.period_end = int(time.time()) - 1
        db.commit()
    assert client.get('/api/native/schedule-summary').status_code == 402
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Production')
    assert not client.get('/api/native/account').json()['billing']['active']


def test_delivery_reconciles_current_status_and_checks_owner(monkeypatch):
    _, uid, *_ = account()
    _, other, *_ = account()
    monkeypatch.setenv('STRIPE_MODE', 'off')
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Production')
    with SessionLocal() as db:
        user = db.get(User, uid)
        info = membership.presentation(db, user)
        tx = SimpleNamespace(appAccountToken=info['account_token'], productId=membership.PREFIX+'basic.annual',
                             originalTransactionId='original', revocationDate=None, isUpgraded=False,
                             expiresDate=(int(time.time())+3600)*1000, offerDiscountType='FREE_TRIAL')
        renewal = SimpleNamespace(originalTransactionId='original', autoRenewStatus=1)
        verifier = SimpleNamespace(verify_and_decode_signed_transaction=lambda _: tx,
                                   verify_and_decode_renewal_info=lambda _: renewal)
        item = SimpleNamespace(status=1, signedTransactionInfo='verified', signedRenewalInfo='renewal')
        apple = SimpleNamespace(get_all_subscription_statuses=lambda _: SimpleNamespace(
            data=[SimpleNamespace(lastTransactions=[item])]))
        monkeypatch.setattr(membership, 'apple_services', lambda: (verifier, apple))
        with pytest.raises(HTTPException, match='Restore'):
            membership.reconcile(db, 'signed', db.get(User, other))
        membership.reconcile(db, 'signed', user)
        assert membership.account_access(db, user)['status'] == 'trialing'
        user.email_verified_at = utcnow()
        db.commit()
        sent = []
        monkeypatch.setattr(trial_reminders.recovery, 'smtp_message', lambda *args: sent.append(args))
        trial_reminders.send_if_due(f'{uid}:apple-prod')
        trial_reminders.send_if_due(f'{uid}:apple-prod')
        assert len(sent) == 1
        item.status = 5
        membership.reconcile(db, 'signed', user)
        assert not membership.account_access(db, user)['active']
