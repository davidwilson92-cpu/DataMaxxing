"""Disposable backend acceptance for distinct native client registrations."""
import re
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from nova.app import app
from nova.mobile_auth import challenge_for
from test_account_integrity import account

IOS = 'https://zova-social.com/mobile/callback'
ANDROID = 'https://zova-social.com/mobile/android/callback'


@pytest.fixture(autouse=True)
def registrations(monkeypatch):
    monkeypatch.setenv('ZOVA_MOBILE_ENABLED', 'true')
    monkeypatch.setenv('ZOVA_IOS_REDIRECT_URI', IOS)
    monkeypatch.delenv('ZOVA_ANDROID_REDIRECT_URI', raising=False)
    monkeypatch.delenv('ZOVA_ANDROID_PACKAGE_NAME', raising=False)
    monkeypatch.delenv('ZOVA_ANDROID_SHA256_CERT_FINGERPRINTS', raising=False)


def test_android_registration_is_opt_in_and_preserves_ios_default(monkeypatch):
    client = TestClient(app)
    legacy = client.get('/api/v1/native-config').json()
    assert legacy['enabled'] and legacy['client_id'] == 'zova-ios' and legacy['redirect_uri'] == IOS
    config = client.get('/api/v1/native-config?client_id=zova-android').json()
    assert not config['enabled'] and config['redirect_uri'] == ''
    monkeypatch.setenv('ZOVA_ANDROID_REDIRECT_URI', ANDROID)
    config = client.get('/api/v1/native-config?client_id=zova-android').json()
    assert config['enabled'] and config['redirect_uri'] == ANDROID
    assert config['review_required'] and not config['native_billing']
    assert client.get('/api/v1/native-config?client_id=unregistered').status_code == 400
    monkeypatch.setenv('ZOVA_MOBILE_ENABLED', 'false')
    assert not client.get('/api/v1/native-config?client_id=zova-android').json()['enabled']


@pytest.mark.parametrize('callback', [
    '', 'http://zova-social.com/mobile/android/callback', '//zova-social.com/mobile/android/callback',
    ANDROID + '?next=evil', ANDROID + '#fragment', ANDROID + '?', ANDROID + '#',
    'https://user@zova-social.com/callback', 'https://@zova-social.com/callback',
    'https://zova-social.com:evil/callback', 'https://zova-social.com:8443/callback',
    'https://zova-social.com\\@evil.test/callback', 'https://zova-social.com/\ncallback',
])
def test_unsafe_operator_callback_fails_closed(monkeypatch, callback):
    monkeypatch.setenv('ZOVA_ANDROID_REDIRECT_URI', callback)
    client = TestClient(app)
    assert not client.get('/api/v1/native-config?client_id=zova-android').json()['enabled']
    response = client.get('/mobile/authorize', params=dict(client_id='zova-android', redirect_uri=callback,
        state=secrets.token_urlsafe(32), code_challenge=challenge_for(secrets.token_urlsafe(48))), follow_redirects=False)
    assert response.status_code == 400


def test_android_consent_exchange_is_bound_to_client_callback_and_pkce(monkeypatch):
    monkeypatch.setenv('ZOVA_ANDROID_REDIRECT_URI', ANDROID)
    web, uid, _, _ = account()
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    parameters = dict(client_id='zova-android', redirect_uri=ANDROID, state=state,
                      code_challenge=challenge_for(verifier))
    assert web.get('/mobile/authorize', params={**parameters, 'redirect_uri': IOS}, follow_redirects=False).status_code == 400
    begun = web.get('/mobile/authorize', params=parameters, follow_redirects=False)
    assert begun.status_code == 303
    page = web.get(begun.headers['location'])
    assert 'Continue to Zova for Android' in page.text and 'Zova for iOS' not in page.text
    proof = re.search(r'name="proof" value="([a-f0-9]+)"', page.text)[1]
    assert web.post(begun.headers['location'], data={'proof': 'wrong'}, follow_redirects=False).status_code == 403
    approved = web.post(begun.headers['location'], data={'proof': proof}, follow_redirects=False)
    callback = urlsplit(approved.headers['location'])
    values = parse_qs(callback.query)
    assert callback.path == '/mobile/android/callback' and values['state'] == [state]
    payload = dict(client_id='zova-android', redirect_uri=ANDROID, code=values['code'][0], code_verifier=verifier)
    client = TestClient(app)
    assert client.post('/api/v1/auth/token', json={**payload, 'client_id': 'zova-ios', 'redirect_uri': IOS}).status_code == 401
    assert client.post('/api/v1/auth/token', json={**payload, 'code_verifier': secrets.token_urlsafe(48)}).status_code == 401
    exchanged = client.post('/api/v1/auth/token', json=payload)
    assert exchanged.status_code == 200
    pair = exchanged.json()
    assert client.post('/api/v1/auth/token', json=payload).status_code == 401
    profile = client.get('/api/v1/native-profile', headers={'Authorization': 'Bearer ' + pair['access_token']})
    assert profile.json()['id'] == uid
    assert client.post('/api/v1/auth/refresh', json={'refresh_token': pair['refresh_token']}).status_code == 200


def test_android_association_requires_explicit_package_and_certificates(monkeypatch):
    client = TestClient(app)
    path = '/.well-known/assetlinks.json'
    assert client.get(path).status_code == 404
    monkeypatch.setenv('ZOVA_ANDROID_REDIRECT_URI', ANDROID)
    monkeypatch.setenv('ZOVA_ANDROID_PACKAGE_NAME', 'social.zova.testfixture')
    assert client.get(path).status_code == 404
    certificate = ':'.join(['AB'] * 32)  # Synthetic fingerprint, never a deployable registration.
    monkeypatch.setenv('ZOVA_ANDROID_SHA256_CERT_FINGERPRINTS', certificate)
    response = client.get(path)
    assert response.status_code == 200 and response.headers['content-type'].startswith('application/json')
    statement = response.json()[0]
    assert statement['relation'] == ['delegate_permission/common.handle_all_urls']
    assert statement['target'] == dict(namespace='android_app', package_name='social.zova.testfixture', sha256_cert_fingerprints=[certificate])
    monkeypatch.setenv('ZOVA_ANDROID_SHA256_CERT_FINGERPRINTS', certificate + ',not-a-certificate')
    assert client.get(path).status_code == 404
    monkeypatch.setenv('ZOVA_ANDROID_SHA256_CERT_FINGERPRINTS', certificate)
    monkeypatch.setenv('ZOVA_ANDROID_PACKAGE_NAME', '*')
    assert client.get(path).status_code == 404
    fallback = client.get('/mobile/android/callback?code=private-marker&state=private-state')
    assert fallback.status_code == 200 and 'private-marker' not in fallback.text and 'private-state' not in fallback.text


def test_android_cancel_returns_state_without_issuing_code(monkeypatch):
    monkeypatch.setenv('ZOVA_ANDROID_REDIRECT_URI', ANDROID)
    web, _, _, _ = account()
    state = secrets.token_urlsafe(32)
    begun = web.get('/mobile/authorize', params=dict(client_id='zova-android', redirect_uri=ANDROID,
        state=state, code_challenge=challenge_for(secrets.token_urlsafe(48))), follow_redirects=False)
    page = web.get(begun.headers['location'])
    proof = re.search(r'name="proof" value="([a-f0-9]+)"', page.text)[1]
    cancelled = web.post(begun.headers['location'], data={'proof': proof, 'decision': 'cancel'}, follow_redirects=False)
    callback = urlsplit(cancelled.headers['location'])
    assert callback.path == '/mobile/android/callback'
    assert parse_qs(callback.query) == {'error': ['access_denied'], 'state': [state]}
    assert web.post(begun.headers['location'], data={'proof': proof}, follow_redirects=False).status_code == 409
