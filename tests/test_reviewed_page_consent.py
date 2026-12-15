"""Page consent is scoped to the reviewed Meta app and deployment pair."""
from urllib.parse import parse_qs, urlsplit
import time

import pytest

from nova import social, membership
from nova.db import SessionLocal, User
from nova.connections import reviewed_page_connection
from test_account_integrity import account


@pytest.fixture
def staging(monkeypatch):
    for name, value in {
        'RENDER_SERVICE_ID': 'srv-dca4ii6k1f9s738ole9g',
        'PUBLIC_BASE_URL': 'https://zova-social-paid-staging.onrender.com',
        'APPLE_BILLING_ENVIRONMENT': 'Sandbox', 'STRIPE_MODE': 'test',
        'REQUIRE_SUBSCRIPTION': 'true', 'META_APP_ID': '1034305066042973',
        'META_APP_SECRET': 'test-only'
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv('META_REDIRECT_URI', raising=False)


def test_exact_reviewed_consent_url(staging, monkeypatch):
    assert reviewed_page_connection()
    args = parse_qs(urlsplit(social.meta_authorize_url('state')).query)
    assert args['redirect_uri'] == ['https://zova-social-paid-staging.onrender.com/oauth/meta/callback']
    assert set(args['scope'][0].split(',')) == {'pages_show_list', 'pages_read_engagement', 'pages_manage_posts'}
    monkeypatch.setattr(social, 'META_SCOPES', social.INSTAGRAM_FACEBOOK_SCOPES)
    assert not reviewed_page_connection()


@pytest.mark.parametrize('name,value', [
    ('META_APP_ID', 'other'), ('PUBLIC_BASE_URL', 'https://zova-social.com'),
    ('META_REDIRECT_URI', 'https://zova-social.com/oauth/meta/callback'),
    ('RENDER_SERVICE_ID', 'another'), ('APPLE_BILLING_ENVIRONMENT', 'Production'),
])
def test_unreviewed_routes_stay_off(staging, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert not reviewed_page_connection()


@pytest.mark.parametrize('tier', ['basic', 'premium'])
def test_page_option_follows_current_subscription_only(staging, monkeypatch, tier):
    client, uid, *_ = account()
    def allowed():
        response = client.get('/api/native/account')
        assert response.status_code == 200
        info = response.json()
        assert info['connections'] == []
        return info['connection_options']['facebook']['customer_access']
    assert not allowed()
    def set_period(offset):
        with SessionLocal() as db:
            row = membership.apple_account(db, db.get(User, uid), 'apple-test')
            row.status = 'active'
            row.period_end = int(time.time()) + offset
            row.price_id = membership.PREFIX + tier + '.annual'
            db.commit()
    set_period(600)
    assert allowed()
    with monkeypatch.context() as m:
        m.delenv('META_APP_SECRET')
        assert not allowed()
    set_period(-60)
    assert not allowed()


@pytest.fixture
def production(staging, monkeypatch):
    monkeypatch.setenv('RENDER_SERVICE_ID', 'srv-d9rqg6navr4c739thoeg')
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://zova-social.com')
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Production')
    monkeypatch.setenv('STRIPE_MODE', 'off')
    monkeypatch.delenv('APPLE_REVIEW_USER_IDS', raising=False)


@pytest.mark.parametrize('name,value', [
    ('RENDER_SERVICE_ID', 'another'),
    ('PUBLIC_BASE_URL', 'https://zova-social-paid-staging.onrender.com'),
    ('META_REDIRECT_URI', 'https://zova-social-paid-staging.onrender.com/oauth/meta/callback'),
    ('META_APP_ID', 'other'), ('APPLE_BILLING_ENVIRONMENT', 'Sandbox'),
])
def test_mixed_or_unreviewed_production_config_stays_closed(production, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert not reviewed_page_connection()


@pytest.mark.parametrize('tier,status', [('basic', 'trialing'), ('premium', 'active')])
def test_production_subscriber_can_start_page_consent(production, monkeypatch, tier, status):
    client, uid, *_ = account()
    def option():
        res = client.get('/api/native/account')
        assert res.status_code == 200
        return res.json()['connection_options']['facebook']['customer_access']
    assert not option()
    with SessionLocal() as db:
        row = membership.apple_account(db, db.get(User, uid), 'apple-prod')
        row.status = status
        row.period_end = int(time.time()) + 600
        row.price_id = membership.PREFIX + tier + '.monthly'
        row.apple_state = 'active'
        db.commit()
    assert option()
    monkeypatch.setenv('META_REDIRECT_URI', 'https://zova-social.com/oauth/meta/callback')
    assert option()
    redirect = client.get('/oauth/meta/start', follow_redirects=False)
    assert redirect.status_code == 302
    target = urlsplit(redirect.headers['location'])
    assert target.hostname == 'www.facebook.com'
    params = parse_qs(target.query)
    assert params['redirect_uri'] == ['https://zova-social.com/oauth/meta/callback']
    assert params['state'][0]
    assert set(params['scope'][0].split(',')) == {'pages_show_list', 'pages_read_engagement', 'pages_manage_posts'}
    with monkeypatch.context() as m:
        m.delenv('META_APP_SECRET')
        assert not option()
    with SessionLocal() as db:
        row = membership.apple_account(db, db.get(User, uid), 'apple-prod')
        row.period_end = int(time.time()) - 1
        db.commit()
    assert not option()
