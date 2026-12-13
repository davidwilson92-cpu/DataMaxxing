"""A cached positive probe cannot outlive an unrefreshable grant."""
import json
from datetime import timedelta

import httpx
import pytest

from nova import connection_health, social
from nova.db import SessionLocal, SocialConnection, utcnow
from nova.security import encrypt
from test_apple_review_billing import review_environment  # autouse paid-account fixture
from test_campaigns import brief
from test_paid_launch import subscriber


def seed(uid, platform, *, refresh=False, cached=False):
    meta = {'connection_health': 'connected'}
    if cached:
        meta['health_checked_at'] = utcnow().timestamp()
    if platform == 'instagram':
        meta['auth_provider'] = 'instagram_login'
    with SessionLocal() as db:
        row = SocialConnection(user_id=uid, platform=platform, account_id='fixture',
            encrypted_access_token=encrypt('old'), scope='tweet.write,pages_manage_posts',
            encrypted_refresh_token=encrypt('refresh') if refresh else None,
            expires_at=utcnow()-timedelta(days=1), metadata_json=json.dumps(meta))
        db.add(row)
        db.commit()
        return row.id


@pytest.mark.parametrize('platform', ['x', 'instagram', 'facebook', 'tiktok'])
@pytest.mark.parametrize('cached', [False, True])
def test_expired_grant_requires_reconnection_before_drafting_campaign(monkeypatch, platform, cached):
    client, uid, *_ = subscriber(monkeypatch, 'premium')
    cid = seed(uid, platform, cached=cached)
    monkeypatch.setattr(connection_health, 'probe', lambda *a: pytest.fail('expired credential probed'))
    assert client.get('/api/native/account').json()['connections'][0]['status'] == 'reconnect'
    for _ in range(2):
        assert client.post('/api/connections/check').json()['connections'][0]['status'] == 'reconnect'
    with SessionLocal() as db:
        with pytest.raises(RuntimeError, match='expired'):
            social.selected_connection(db, uid, platform, cid)
        with pytest.raises(RuntimeError, match='expired'):
            social.access_token(db.get(SocialConnection, cid), db)
    assert client.post('/api/campaigns', json=dict(brief(), platforms=[platform])).status_code == 409
    if platform == 'x':
        draft = client.post('/api/drafts', json={}).json()
        variants = {'x': {'posts':['Save me until tomorrow']}}
        key = f'/api/drafts/{draft["id"]}'
        data = dict(revision=draft['revision'], platforms=['x'], variants=variants)
        assert client.patch(key, json=data).status_code == 200
        review = dict(draft_id=draft['id'], platforms=['x'], variants=variants, media_asset_ids=[],
                      link_url='', publish_options={})
        assert client.post('/api/publish-review', json=review).status_code == 400
        assert client.get(key).json()['variants'] == variants
    # A fresh grant without a reported lifetime must not retain an old expiry.
    with SessionLocal() as db:
        social.upsert_connection(db, user_id=uid, platform=platform, account_id='fixture',
                                 username='example', display_name='Example', access='replacement')
    assert client.get('/api/native/account').json()['connections'][0]['status'] == 'unchecked'
    assert client.post('/api/campaigns', json=dict(brief(), platforms=[platform])).status_code == 200


@pytest.mark.parametrize('platform', ['x', 'tiktok'])
@pytest.mark.parametrize('fail', [False, True])
def test_renewable_grant_handles_success_or_temporary_outage(monkeypatch, platform, fail):
    client, uid, *_ = subscriber(monkeypatch, 'premium')
    cid = seed(uid, platform, refresh=True)
    calls = []

    def refresh(data):
        calls.append('refresh')
        assert data['refresh_token'] == 'refresh'
        if fail:
            raise httpx.ReadTimeout('provider timeout')
        return {'access_token':'replacement', 'expires_in':7200}

    def probe(service, url, token, params):
        calls.append('probe')
        assert token == 'replacement'
        return 'connected'

    monkeypatch.setattr(social, f'_{platform}_token', refresh)
    monkeypatch.setattr(connection_health, 'probe', probe)
    expected = 'unavailable' if fail else 'connected'
    assert client.post('/api/connections/check').json()['connections'][0]['status'] == expected
    assert client.get('/api/native/account').json()['connections'][0]['status'] == expected
    assert calls == (['refresh'] if fail else ['refresh', 'probe'])
    with SessionLocal() as db:
        assert db.get(SocialConnection, cid).encrypted_refresh_token
    if fail:
        fail = False
        with SessionLocal() as db:
            assert social.access_token(db.get(SocialConnection, cid), db) == 'replacement'
