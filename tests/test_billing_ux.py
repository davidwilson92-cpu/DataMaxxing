"""Regression coverage for the five build40 persona-audit findings.

Apple signature decoding and provider replies are synthetic; routes and account
state are real. No external payment or physical-device result is implied.
"""
import time
import pytest
from appstoreserverlibrary.signed_data_verifier import VerificationException, VerificationStatus
from appstoreserverlibrary.api_client import APIException
from requests.exceptions import ConnectionError as AppleConnectionError
from test_account_integrity import account
from test_apple_review_billing import DecodedApple, review_environment
from nova import membership
from nova.db import SessionLocal, BillingAccount


def ordinary(monkeypatch, environment='Production', state='active'):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT',environment)
    monkeypatch.setenv('STRIPE_MODE','test' if environment=='Sandbox' else 'live')
    client,uid,*_=account();apple=DecodedApple(monkeypatch)
    info=client.get('/api/native/account').json()['billing']
    tx,item=apple.purchase(info['account_token'],environment=environment)
    apple.payloads[tx]['productId']=membership.PREFIX+'premium.monthly'
    if state=='grace':
        item.status=4
        apple.payloads[item.signedRenewalInfo]['gracePeriodExpiresDate']=(int(time.time())+600)*1000
    if state=='retry':item.status=3
    if state=='scheduled':
        apple.payloads[item.signedRenewalInfo].update(autoRenewProductId=membership.PREFIX+'basic.annual',renewalDate=apple.payloads[tx]['expiresDate'])
    assert client.post('/api/native/subscription/transaction',json={'transaction':tx}).status_code==200
    return client,uid,apple,tx,item


@pytest.mark.parametrize('environment',['Sandbox','Production'])
def test_scheduled_plan_visible_without_changing_access(monkeypatch,environment):
    client,uid,apple,tx,item=ordinary(monkeypatch,environment,'scheduled')
    page=client.get('/subscribe').text
    assert 'Zova Premium · Monthly' in page and 'Scheduled:' in page and 'Zova Basic · Annual' in page
    assert 'from <strong>' in page and 'UTC' in page
    assert client.get('/api/native/account').json()['billing']['tier']=='premium'
    assert page.count('>Manage Apple subscription</a>')==1
    assert 'in Stripe' not in page and 'Stripe test mode' not in page
    assert 'contact support before changing tier' not in page
    assert 'Future plans — not active' not in page
    assert 'Apple confirms your price' in page
    apple.payloads[item.signedRenewalInfo]['autoRenewStatus']=0
    client.post('/api/native/subscription/refresh',json={})
    page=client.get('/subscribe').text
    assert 'Scheduled:' not in page and 'Renewal is off' in page


@pytest.mark.parametrize('environment',['Sandbox','Production'])
def test_pending_without_entitlement_shows_recovery_and_no_checkout(monkeypatch,environment):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT',environment)
    monkeypatch.setenv('STRIPE_MODE','test' if environment=='Sandbox' else 'live')
    client,uid,*_=account();DecodedApple(monkeypatch)
    body={'product_id':membership.PREFIX+'basic.monthly'}
    assert client.post('/api/native/subscription/prepare',json=body).status_code==200
    page=client.get('/subscribe').text
    assert 'An Apple purchase is pending' in page and 'Restore purchases' in page
    assert 'action="/billing/checkout"' not in page and 'No subscription</strong>' not in page
    assert client.post('/api/native/subscription/prepare',json=body).status_code==409
    assert client.get('/api/native/account').json()['billing']['purchase_pending']


@pytest.mark.parametrize('environment',['Sandbox','Production'])
@pytest.mark.parametrize('state',['grace','retry'])
def test_payment_attention_matches_verified_access(monkeypatch,environment,state):
    client,uid,apple,tx,item=ordinary(monkeypatch,environment,state)
    page=client.get('/subscribe').text
    assert 'Update your payment method in Apple subscription settings' in page
    assert ('access continues during the grace period' if state=='grace' else 'Paid features are unavailable') in page
    assert 'Next renewal' not in page
    assert client.get('/api/native/account').json()['billing']['active']==(state=='grace')


@pytest.mark.parametrize('status',[
    VerificationStatus.VERIFICATION_FAILURE,
    VerificationStatus.INVALID_ENVIRONMENT,
    VerificationStatus.INVALID_APP_IDENTIFIER,
    VerificationStatus.RETRYABLE_VERIFICATION_FAILURE,
])
def test_verifier_failure_is_actionable_and_keeps_pending_intent(monkeypatch,status):
    client,uid,*_=account();apple=DecodedApple(monkeypatch)
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT','Production')
    prepared=client.post('/api/native/subscription/prepare',json={'product_id':membership.PREFIX+'basic.monthly'})
    assert prepared.status_code==200
    def fail(_):raise VerificationException(status)
    monkeypatch.setattr(apple.services['Production'][0],'verify_and_decode_signed_transaction',fail)
    result=client.post('/api/native/subscription/transaction',json={'transaction':'synthetic-invalid'})
    assert result.status_code==(503 if status==VerificationStatus.RETRYABLE_VERIFICATION_FAILURE else 400)
    assert 'Restore purchases' in result.json()['detail']
    assert 'do not start another payment' in result.json()['detail']
    info=client.get('/api/native/account').json()['billing']
    assert not info['active'] and info['purchase_pending']
    with SessionLocal() as db:
        row=db.get(BillingAccount,f'{uid}:apple-prod')
        assert row.revision==prepared.json()['intent_revision'] and not row.subscription_id


@pytest.mark.parametrize('failure',[APIException(503),AppleConnectionError('synthetic unavailable')])
def test_provider_outage_is_retryable_and_preserves_verified_access(monkeypatch,failure):
    client,uid,apple,tx,item=ordinary(monkeypatch)
    def unavailable(_):raise failure
    monkeypatch.setattr(apple.services['Production'][1],'get_all_subscription_statuses',unavailable)
    result=client.post('/api/native/subscription/transaction',json={'transaction':tx})
    assert result.status_code==503 and 'temporarily unavailable' in result.json()['detail']
    assert client.get('/api/native/account').json()['billing']['active']
