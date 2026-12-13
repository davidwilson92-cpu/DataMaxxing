"""Internal beta Page consent is scoped to the approved Meta application."""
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
