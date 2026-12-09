"""Real SDK environment contracts; signature decoding/API responses are synthetic.
No live Apple request or cryptographic validation is claimed by these tests.
"""
import copy
import os
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select, func
from appstoreserverlibrary.models.Environment import Environment
from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier, VerificationException, VerificationStatus

from test_account_integrity import account
from nova import membership, billing, allowances, trial_reminders
from nova.db import SessionLocal, User, BillingAccount, BillingEvent, utcnow


@pytest.fixture(autouse=True)
def review_environment(monkeypatch):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Production')
    monkeypatch.setenv('STRIPE_MODE', 'live')
    monkeypatch.setenv('REQUIRE_SUBSCRIPTION', 'true')
    monkeypatch.delenv('APPLE_REVIEW_USER_IDS', raising=False)


class DecodedApple:
    """Real SignedDataVerifier; ONLY signature decoding is replaced."""
    def __init__(self, monkeypatch):
        self.payloads, self.statuses, self.calls = {}, {}, []
        self.services = {}
        for env in (Environment.PRODUCTION, Environment.SANDBOX):
            verifier = SignedDataVerifier([], False, env, 'com.zovasocial.app', 6824416979)
            def decode(signed):
                if signed == 'bad-signature':
                    raise VerificationException(VerificationStatus.VERIFICATION_FAILURE)
                return copy.deepcopy(self.payloads[signed])
            monkeypatch.setattr(verifier, '_decode_signed_object', decode)
            def latest(original, environment=env):
                self.calls.append((environment.value, original))
                return self.statuses[(environment.value, original)]
            self.services[env.value] = (verifier, SimpleNamespace(get_all_subscription_statuses=latest))
        def services(environment=None):
            return self.services[environment or os.environ['APPLE_BILLING_ENVIRONMENT']]
        monkeypatch.setattr(membership, 'apple_services', services)

    def purchase(self, token, environment='Sandbox', name=None):
        name = name or uuid.uuid4().hex
        original = 'original-' + name
        tx, renewal = 'tx-' + name, 'renewal-' + name
        self.payloads[tx] = {'bundleId': 'com.zovasocial.app', 'environment': environment,
            'appAccountToken': token, 'productId': membership.PREFIX + 'basic.monthly',
            'originalTransactionId': original, 'transactionId': 'transaction-' + name,
            'expiresDate': (int(time.time()) + 3600) * 1000, 'offerDiscountType': 'FREE_TRIAL'}
        self.payloads[renewal] = {'environment': environment, 'originalTransactionId': original, 'autoRenewStatus': 1}
        item = SimpleNamespace(status=1, signedTransactionInfo=tx, signedRenewalInfo=renewal)
        self.statuses[(environment, original)] = SimpleNamespace(data=[SimpleNamespace(lastTransactions=[item])])
        return tx, item

    def notification(self, transaction=None, environment='Sandbox', kind='DID_RENEW', app_id=None, bundle='com.zovasocial.app'):
        name = 'notice-' + uuid.uuid4().hex
        data = {'bundleId': bundle, 'environment': environment}
        if app_id is not None:
            data['appAppleId'] = app_id
        if transaction:
            data['signedTransactionInfo'] = transaction
        self.payloads[name] = {'notificationType': kind, 'notificationUUID': str(uuid.uuid4()),
                               'version': '2.0', 'data': data}
        return membership.Notification(signedPayload=name)


def designate(monkeypatch, uid):
    monkeypatch.setenv('APPLE_REVIEW_USER_IDS', str(uid))


def test_review_purchase_restores_access_and_removal_revokes_it(monkeypatch):
    client, uid, *_ = account()
    designate(monkeypatch, uid)
    apple = DecodedApple(monkeypatch)
    info = client.get('/api/native/account').json()['billing']
    assert not info['active'] and info['native_purchases']
    assert client.get('/api/native/account').json()['billing']['account_token'] == info['account_token']
    assert client.get('/api/native/schedule-summary').status_code == 402
    tx, item = apple.purchase(info['account_token'])
    response = client.post('/api/native/subscription/transaction', json={'transaction': tx})
    assert response.status_code == 200 and response.json()['active']
    assert client.get('/api/native/schedule-summary').status_code == 200
    with SessionLocal() as db:
        assert allowances.tier(db, uid) == 'basic'
        assert db.get(BillingAccount, f'{uid}:apple-prod') is None
        assert db.get(BillingAccount, f'{uid}:apple-test').status == 'trialing'
    # Replaying delivery restores/reconciles current state instead of duplicating rows.
    assert client.post('/api/native/subscription/transaction', json={'transaction': tx}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(BillingAccount).where(BillingAccount.user_id == uid)) == 1
    monkeypatch.delenv('APPLE_REVIEW_USER_IDS')
    assert client.get('/api/native/schedule-summary').status_code == 402
    with SessionLocal() as db:
        assert not membership.account_access(db, db.get(User, uid))['active']
        with pytest.raises(VerificationException) as failure:
            membership.reconcile(db, tx, db.get(User, uid))
        assert failure.value.status == VerificationStatus.INVALID_ENVIRONMENT
    assert all(env == 'Sandbox' for env, _ in apple.calls)


def test_ordinary_customer_cannot_claim_sandbox_or_another_reviewers_purchase(monkeypatch):
    _, reviewer, *_ = account()
    _, ordinary, *_ = account()
    _, other_reviewer, *_ = account()
    monkeypatch.setenv('APPLE_REVIEW_USER_IDS', f'{reviewer},{other_reviewer}')
    apple = DecodedApple(monkeypatch)
    with SessionLocal() as db:
        review_user, normal_user, other_user = [db.get(User, uid) for uid in (reviewer, ordinary, other_reviewer)]
        review_token = membership.presentation(db, review_user)['account_token']
        normal_token = membership.presentation(db, normal_user)['account_token']
        membership.presentation(db, other_user)
        for token in (review_token, normal_token):
            tx, _ = apple.purchase(token)
            with pytest.raises(VerificationException) as failure:
                membership.reconcile(db, tx, normal_user)
            assert failure.value.status == VerificationStatus.INVALID_ENVIRONMENT
        tx, _ = apple.purchase(review_token)
        with pytest.raises(HTTPException, match='Restore'):
            membership.reconcile(db, tx, other_user)
        assert not membership.account_access(db, normal_user)['active']
        assert not membership.account_access(db, other_user)['active']
    assert not apple.calls


def test_sandbox_notifications_require_verified_known_current_review_owner(monkeypatch):
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    apple = DecodedApple(monkeypatch)
    with SessionLocal() as db:
        user = db.get(User, uid)
        token = membership.presentation(db, user)['account_token']
        tx, item = apple.purchase(token)
        notice = apple.notification(tx)  # Sandbox legitimately omits appAppleId.
        # Real SDK production verifier rejects identity before checking environment.
        with pytest.raises(VerificationException) as failure:
            apple.services['Production'][0].verify_and_decode_notification(notice.signedPayload)
        assert failure.value.status == VerificationStatus.INVALID_APP_IDENTIFIER
        assert membership.notify(notice, db) == {'received': True}
        assert membership.account_access(db, user)['active']
        # Replaying an older notice must use current status, including revocation.
        item.status = 5
        assert membership.notify(notice, db) == {'received': True}
        assert not membership.account_access(db, user)['active']
        unknown, _ = apple.purchase(str(uuid.uuid4()))
        count = db.scalar(select(func.count()).select_from(BillingAccount))
        with pytest.raises(HTTPException, match='Restore'):
            membership.notify(apple.notification(unknown), db)
        assert db.scalar(select(func.count()).select_from(BillingAccount)) == count
        monkeypatch.delenv('APPLE_REVIEW_USER_IDS')
        with pytest.raises(VerificationException):
            membership.notify(notice, db)
        designate(monkeypatch, uid)
        user.active = False
        db.commit()
        with pytest.raises(HTTPException, match='not enabled'):
            membership.notify(notice, db)


def test_notification_verification_failures_never_grant_access(monkeypatch):
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    apple = DecodedApple(monkeypatch)
    with SessionLocal() as db:
        user = db.get(User, uid)
        token = membership.presentation(db, user)['account_token']
        tx, _ = apple.purchase(token)
        for notice in (
            membership.Notification(signedPayload='bad-signature'),
            apple.notification(tx, bundle='com.example.other'),
            apple.notification('bad-signature'),
            apple.notification(tx, environment='Production', app_id=7),
        ):
            with pytest.raises(VerificationException):
                membership.notify(notice, db)
        assert not membership.account_access(db, user)['active']
    assert not apple.calls


def test_verified_test_notifications_do_not_create_or_grant_accounts(monkeypatch):
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    apple = DecodedApple(monkeypatch)
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(BillingAccount))
        for environment, app_id in [('Sandbox', None), ('Production', 6824416979)]:
            assert membership.notify(apple.notification(environment=environment, app_id=app_id, kind='TEST'), db) == {'received': True}
        assert db.scalar(select(func.count()).select_from(BillingAccount)) == count
        with pytest.raises(HTTPException, match='known purchase'):
            membership.notify(apple.notification(), db)
    assert not apple.calls


def test_existing_production_and_isolated_staging_delivery_stay_unchanged(monkeypatch):
    apple = DecodedApple(monkeypatch)
    for environment, scope in [('Production', 'apple-prod'), ('Sandbox', 'apple-test')]:
        _, uid, *_ = account()
        monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', environment)
        monkeypatch.setenv('STRIPE_MODE', 'off' if environment == 'Sandbox' else 'live')
        with SessionLocal() as db:
            user = db.get(User, uid)
            token = membership.presentation(db, user)['account_token']
            tx, _ = apple.purchase(token, environment)
            notice = apple.notification(tx, environment, app_id=6824416979 if environment == 'Production' else None)
            membership.notify(notice, db)
            assert membership.account_access(db, user)['active']
            assert db.get(BillingAccount, f'{uid}:{scope}').customer_id == token


@pytest.mark.parametrize('existing', ['legacy-stripe', 'stripe-row', 'apple-row'])
def test_allowlist_cannot_move_established_customer_to_sandbox(monkeypatch, existing):
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    DecodedApple(monkeypatch)
    with SessionLocal() as db:
        user = db.get(User, uid)
        if existing == 'legacy-stripe':
            user.stripe_customer_id = 'cus_existing'
        else:
            scope = 'live' if existing == 'stripe-row' else 'apple-prod'
            row = membership.apple_account(db, user, scope)
            row.subscription_id, row.status = 'existing-subscription', 'active'
            row.price_id = membership.PREFIX + 'premium.annual' if scope == 'apple-prod' else 'price_existing'
            row.period_end = int(time.time()) + 3600
        db.commit()
        assert not membership.is_apple_review_user(db, user)
        assert membership.apple_scope(db, user) == 'apple-prod'
        if existing == 'apple-row':
            assert membership.account_access(db, user)['tier'] == 'premium'
        assert db.get(BillingAccount, f'{uid}:apple-test') is None


def test_review_account_cannot_use_stripe_test_or_live_billing(monkeypatch):
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    DecodedApple(monkeypatch)
    def forbidden(*args, **kwargs):
        pytest.fail('Review account attempted a Stripe request')
    monkeypatch.setattr(billing, '_request', forbidden)
    with SessionLocal() as db:
        user = db.get(User, uid)
        test_row = membership.apple_account(db, user, 'test')
        test_row.status, test_row.period_end = 'active', int(time.time()) + 3600
        test_row.price_id = 'price_test'
        db.commit()
        assert not membership.account_access(db, user)['active']
        info = billing.summary(db, user)
        assert not info['checkout_enabled'] and not info['customer'] and not info['plans']
        assert not billing.trial_eligible(db, uid, test_row)
        for action in (
            lambda: billing.create_checkout(db, user, 'https://example.test'),
            lambda: billing.create_portal(db, user, 'https://example.test'),
            lambda: billing.verify_return(db, user, 'cs_any'),
            lambda: billing.refresh(db, user),
        ):
            with pytest.raises(RuntimeError, match='sandbox'):
                action()
        membership.refresh_legacy_stripe(db, user)
        user.email_verified_at = utcnow()
        row = membership.apple_account(db, user, 'apple-test')
        row.status, row.period_end = 'trialing', int(time.time()) + 3600
        db.commit()
    monkeypatch.setattr(trial_reminders.recovery, 'smtp_message', forbidden)
    trial_reminders.send_if_due(f'{uid}:apple-test')
    with SessionLocal() as db:
        assert not db.scalar(select(BillingEvent).where(BillingEvent.event_id.like(f'trial-reminder:{uid}:%')))


@pytest.mark.parametrize('value', ['*', '0', '-1', '1,,2', '1.5', 'one', '１２', '9' * 30])
def test_review_allowlist_rejects_non_positive_ids(monkeypatch, value):
    monkeypatch.setenv('APPLE_REVIEW_USER_IDS', value)
    with pytest.raises(RuntimeError, match='positive user IDs'):
        membership.apple_review_user_ids()
    assert membership.apple_review_ready() is False


def test_public_review_readiness_has_no_ids_and_needs_services(monkeypatch):
    DecodedApple(monkeypatch)
    assert membership.apple_review_ready() is False
    monkeypatch.setenv('APPLE_REVIEW_USER_IDS', ' 10, 20,10 ')
    assert membership.apple_review_user_ids() == {10, 20}
    monkeypatch.setenv('APPLE_REVIEW_USER_IDS', '9223372036854775807')
    assert membership.apple_review_ready() is False
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    assert membership.apple_review_ready() is True
    with SessionLocal() as db:
        user = db.get(User, uid)
        user.active = False
        db.commit()
    assert membership.apple_review_ready() is False
    with SessionLocal() as db:
        user = db.get(User, uid)
        user.active = True
        user.stripe_customer_id = 'cus_existing'
        db.commit()
    assert membership.apple_review_ready() is False
    with SessionLocal() as db:
        db.get(User, uid).stripe_customer_id = None
        db.commit()
    def unavailable(environment=None):
        raise KeyError('missing-key')
    monkeypatch.setattr(membership, 'apple_services', unavailable)
    assert membership.apple_review_ready() is False
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.setenv('STRIPE_MODE', 'off')
    assert membership.apple_review_ready() is False


@pytest.mark.parametrize('verifier_environment,payload_environment,expected', [
    ('Production', 'Sandbox', VerificationStatus.INVALID_ENVIRONMENT),
    ('Production', 'Production', None),
    ('Sandbox', 'Sandbox', None),
])
def test_real_pinned_sdk_environment_contract(monkeypatch, verifier_environment, payload_environment, expected):
    apple = DecodedApple(monkeypatch)
    tx, _ = apple.purchase(str(uuid.uuid4()), payload_environment)
    verifier = apple.services[verifier_environment][0]
    if expected:
        with pytest.raises(VerificationException) as failure:
            verifier.verify_and_decode_signed_transaction(tx)
        assert failure.value.status == expected
    else:
        assert verifier.verify_and_decode_signed_transaction(tx).environment == Environment(payload_environment)


def test_bad_review_configuration_does_not_disable_existing_production_access(monkeypatch):
    _, uid, *_ = account()
    apple = DecodedApple(monkeypatch)
    with SessionLocal() as db:
        user = db.get(User, uid)
        token = membership.presentation(db, user)['account_token']
        tx, _ = apple.purchase(token, 'Production')
        membership.reconcile(db, tx, user)
        monkeypatch.setenv('APPLE_REVIEW_USER_IDS', 'invalid,0')
        assert membership.apple_review_ready() is False
        assert membership.account_access(db, user)['active']
        assert membership.presentation(db, user)['account_token'] == token
        membership.notify(apple.notification(tx, 'Production', app_id=6824416979), db)
        assert membership.account_access(db, user)['active']


def test_notification_cannot_mix_environments_between_envelope_and_transaction(monkeypatch):
    _, uid, *_ = account()
    designate(monkeypatch, uid)
    apple = DecodedApple(monkeypatch)
    with SessionLocal() as db:
        user = db.get(User, uid)
        token = membership.presentation(db, user)['account_token']
        sandbox, _ = apple.purchase(token)
        production, _ = apple.purchase(token, 'Production')
        for notice in (apple.notification(production), apple.notification(sandbox, 'Production', app_id=6824416979)):
            with pytest.raises(VerificationException) as failure:
                membership.notify(notice, db)
            assert failure.value.status == VerificationStatus.INVALID_ENVIRONMENT
        apple.payloads[sandbox]['bundleId'] = 'com.example.other'
        with pytest.raises(VerificationException) as failure:
            membership.reconcile(db, sandbox, user)
        assert failure.value.status == VerificationStatus.INVALID_APP_IDENTIFIER
        assert not membership.account_access(db, user)['active']
    assert not apple.calls


def test_staging_notification_relay_is_verified_and_unknown_owner_only(monkeypatch):
    from nova import apple_notification_relay
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.setenv('STRIPE_MODE', 'off')
    apple = DecodedApple(monkeypatch)
    relayed = []
    monkeypatch.setattr(apple_notification_relay, 'relay_review_notification', lambda payload: relayed.append(payload) or True)
    _, uid, *_ = account()
    with SessionLocal() as db:
        user = db.get(User, uid)
        token = membership.presentation(db, user)['account_token']
        local_tx, _ = apple.purchase(token)
        membership.notify(apple.notification(local_tx), db)
        assert not relayed
        count = db.scalar(select(func.count()).select_from(BillingAccount))
        unknown_tx, _ = apple.purchase(str(uuid.uuid4()))
        unknown_notice = apple.notification(unknown_tx)
        assert membership.notify(unknown_notice, db) == {'received': True}
        assert relayed == [unknown_notice.signedPayload]
        assert db.scalar(select(func.count()).select_from(BillingAccount)) == count
        with pytest.raises(VerificationException):
            membership.notify(apple.notification('bad-signature'), db)
        with pytest.raises(VerificationException):
            membership.notify(apple.notification(unknown_tx, bundle='com.example.other'), db)
        # Client delivery never uses the unauthenticated notification relay.
        with pytest.raises(HTTPException, match='Restore'):
            membership.reconcile(db, unknown_tx, user)
        assert relayed == [unknown_notice.signedPayload]
        monkeypatch.setattr(apple_notification_relay, 'relay_review_notification', lambda _: False)
        with pytest.raises(HTTPException, match='Restore'):
            membership.notify(unknown_notice, db)


@pytest.mark.parametrize('status,grace_offset,revoked,upgraded,active', [
    (4, 3600, False, False, True),
    (4, -10, False, False, False),
    (4, None, False, False, False),
    (4, 3600, True, False, False),
    (4, 3600, False, True, False),
    (3, 3600, False, False, False),
])
def test_verified_billing_grace_is_bounded_by_signed_expiry(monkeypatch, status, grace_offset, revoked, upgraded, active):
    _, uid, *_ = account()
    apple = DecodedApple(monkeypatch)
    now = int(time.time())
    with SessionLocal() as db:
        user = db.get(User, uid)
        token = membership.presentation(db, user)['account_token']
        tx, item = apple.purchase(token, 'Production')
        item.status = status
        payload = apple.payloads[tx]
        payload['expiresDate'] = (now - 60) * 1000
        payload['isUpgraded'] = upgraded
        if revoked:
            payload['revocationDate'] = now * 1000
        renewal = apple.payloads[item.signedRenewalInfo]
        if grace_offset is not None:
            renewal['gracePeriodExpiresDate'] = (now + grace_offset) * 1000
        membership.reconcile(db, tx, user)
        assert membership.account_access(db, user)['active'] is active
        row = db.get(BillingAccount, f'{uid}:apple-prod')
        if active:
            assert row.status == 'active'  # Grace is not a new/free trial reminder.
            assert row.period_end == now + grace_offset
        else:
            assert row.status == 'expired'
