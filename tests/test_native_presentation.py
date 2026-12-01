"""Native presentation uses the established device/brand security boundary."""
import pytest
from fastapi.testclient import TestClient
from nova.app import app
from nova.db import Brand, SocialConnection, SessionLocal
from test_ios_beta_handoff import sign_in, handoff, CALLBACK


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setenv('ZOVA_MOBILE_ENABLED', 'true')
    monkeypatch.setenv('ZOVA_IOS_REDIRECT_URI', CALLBACK)
    monkeypatch.setenv('RATE_LIMIT_SCALE', '100')
    client, web, uid, pair, _ = sign_in()
    response = client.post('/api/v1/native-web-session', json={'ticket': handoff(client)})
    assert response.status_code == 200, response.text
    client.headers.pop('Authorization')
    return client, web, uid, pair


def test_native_account_contract_exposes_only_owned_presentation(native):
    client, _, uid, _ = native
    with SessionLocal() as db:
        db.add(SocialConnection(user_id=uid, platform='instagram', account_id='hidden-account-id',
            username='creator', display_name='Creator name', encrypted_access_token='never-serialize-token', active=True))
        db.commit()
    reply = client.get('/api/native/account')
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data['presentation_version'] == 1
    assert data['capabilities']['generation_expected_revision'] == 1
    assert data['capabilities']['generation_recovery'] == 1
    assert data['capabilities']['draft_identity_save'] == 1
    assert data['profile']['id'] == uid
    assert data['connections'][0]['name'] == 'Creator name'
    assert data['billing']['native_purchases'] is False
    assert 'timezone' in data['voice'] and 'approved_examples' in data['voice']
    assert not any(secret in reply.text for secret in ['hidden-account-id', 'never-serialize-token', 'password_hash', 'encrypted_access_token'])
    assert reply.headers['cache-control'] == 'no-store'


def test_repeated_native_voice_saves_reply_directly_and_persist(native):
    client, *_ = native
    for index in range(4):
        reply = client.post('/account/preferences', headers={'Accept':'application/json'},
            data={'writing_tone':f'Precise and dry {index}', 'timezone':'Asia/Karachi'}, follow_redirects=False)
        assert reply.status_code == 200 and reply.json() == {'saved':True}
        profile = client.get('/api/native/account').json()
        assert profile['voice']['writing_tone'] == f'Precise and dry {index}'
        assert profile['voice']['timezone'] == 'Asia/Karachi'


@pytest.mark.parametrize('accept', ['application/json', 'text/html'])
@pytest.mark.parametrize('timezone', ['Unknown/Timezone', '../Europe/London', '   ', ''])
def test_invalid_timezone_rejects_entire_voice_update_without_fallback(native, accept, timezone):
    client, *_ = native
    initial = {'writing_tone': 'Keep my saved voice', 'timezone': 'Asia/Kathmandu',
               'example_posts': 'Keep these writing examples', 'preferred_post_length': '180'}
    assert client.post('/account/preferences', headers={'Accept': 'application/json'}, data=initial).status_code == 200
    before = client.get('/api/native/account').json()['voice']
    reply = client.post('/account/preferences', headers={'Accept': accept},
                        data={'timezone': timezone, 'writing_tone': 'Must not be applied',
                              'example_posts': 'Must not replace saved examples'}, follow_redirects=False)
    assert reply.status_code == 422
    assert 'Choose a valid timezone' in reply.text
    assert client.get('/api/native/account').json()['voice'] == before


@pytest.mark.parametrize('timezone', ['America/New_York', 'Asia/Kathmandu', 'Australia/Lord_Howe', 'Etc/UTC'])
def test_named_timezone_is_saved_exactly_for_json_and_web_clients(native, timezone):
    client, *_ = native
    for accept, status_code in [('application/json', 200), ('text/html', 303)]:
        reply = client.post('/account/preferences', headers={'Accept': accept},
                            data={'timezone': timezone, 'writing_tone': 'Explicit timezone'}, follow_redirects=False)
        assert reply.status_code == status_code
        if accept == 'application/json':
            assert reply.json() == {'saved': True}
        assert client.get('/api/native/account').json()['voice']['timezone'] == timezone


def test_timezone_omission_remains_compatible_but_duplicate_values_are_rejected(native):
    client, *_ = native
    reply = client.post('/account/preferences', headers={'Accept': 'application/json'}, data={'writing_tone': 'Legacy caller'})
    assert reply.status_code == 200 and reply.json() == {'saved': True}
    before = client.get('/api/native/account').json()['voice']
    assert before['timezone'] == 'Europe/London'
    reply = client.post('/account/preferences', headers={'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'},
                        content='timezone=America%2FNew_York&timezone=Etc%2FUTC&writing_tone=Must+not+change')
    assert reply.status_code == 422
    assert client.get('/api/native/account').json()['voice'] == before


def test_native_account_brands_and_revoked_device_are_rejected(native):
    client, _, uid, pair = native
    from test_account_integrity import account
    _, other_uid, _, _ = account()
    with SessionLocal() as db:
        brand = Brand(user_id=other_uid, name='Other brand')
        db.add(brand); db.commit(); db.refresh(brand); brand_id = brand.id
    assert client.get('/api/native/account', headers={'X-Zova-Brand': str(brand_id)}).status_code == 404
    assert client.get('/api/native/account', headers={'X-Zova-Brand': 'invalid'}).status_code == 400
    assert TestClient(app).get('/api/native/account').status_code == 401
    assert TestClient(app).get('/api/native/deletion-confirmation').status_code == 401
    assert client.post('/api/v1/auth/logout', headers={'Authorization': 'Bearer ' + pair['access_token']}).status_code == 204
    assert client.get('/api/native/account').status_code == 401


def test_native_client_retains_ai_origin_and_revision_guards(native, monkeypatch):
    client, _, uid, _ = native
    monkeypatch.setenv('ZOVA_AI_CONSENT_REQUIRED', 'true')
    reply = client.post('/api/ai/generate', json={'brief':'Synthetic post', 'platforms':['instagram']})
    assert reply.status_code == 403 and reply.json()['code'] == 'ai_permission_required'
    assert client.post('/api/drafts', json={}, headers={'Origin':'https://untrusted.example'}).status_code == 403
    draft = client.post('/api/drafts', json={}).json()
    payload = {'brief':'Native draft', 'revision':draft['revision'], 'platforms':[], 'variants':{},
               'workspace':{'composer':'Unsent idea', 'conversation':[]}}
    saved = client.patch('/api/drafts/' + str(draft['id']), json=payload)
    assert saved.status_code == 200
    assert client.patch('/api/drafts/' + str(draft['id']), json=payload).status_code == 409
    assert client.get('/api/drafts/' + str(draft['id'])).json()['workspace']['composer'] == 'Unsent idea'


def test_native_deletion_proof_is_bound_to_this_session(native):
    client, web, _, _ = native
    proof = client.get('/api/native/deletion-confirmation').json()['proof']
    reply = web.post('/account/deletion', data={'confirmation':'DELETE', 'current_password':'old-password-123', 'proof':proof})
    assert reply.status_code == 400


def test_native_checked_generation_keeps_device_origin_and_revision_boundaries(native, monkeypatch):
    import nova.app as module
    client, _, _, pair = native
    draft = client.post('/api/drafts', json={}).json()
    payload = {'draft_id': draft['id'], 'expected_revision': draft['revision'],
               'brief': 'Synthetic checked generation', 'platforms': ['instagram']}
    calls = []
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        calls.append(kw) or {'instagram': {'posts': ['Synthetic native copy']}})
    assert client.post('/api/ai/generate-checked', json=payload,
        headers={'Origin': 'https://untrusted.example'}).status_code == 403
    assert TestClient(app).post('/api/ai/generate-checked', json=payload).status_code == 401
    assert calls == []
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 200
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 409
    assert len(calls) == 1
    assert client.post('/api/v1/auth/logout', headers={'Authorization': 'Bearer ' + pair['access_token']}).status_code == 204
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 401


def test_native_history_pagination_retains_owner_filter_and_revisions(native):
    from nova.db import Draft
    client, _, uid, _ = native
    with SessionLocal() as db:
        db.add_all([Draft(user_id=uid, brief=f'Native history {n}', revision=n) for n in range(105)])
        db.commit()
    first = client.get('/api/drafts').json()
    second = client.get('/api/drafts?offset=100').json()
    assert len(first) == 100 and len(second) == 5
    assert not set(row['id'] for row in first).intersection(row['id'] for row in second)
    assert all(type(row['revision']) is int for row in first + second)
    assert client.get('/api/drafts?offset=-1').status_code == 422
    assert client.get('/api/drafts?offset=100001').status_code == 422
    found = client.get('/api/drafts?q=Native%20history%20104&offset=0').json()
    assert len(found) == 1 and found[0]['brief'] == 'Native history 104'


def test_native_schedule_status_filters_and_summary_match_web_semantics(native):
    from nova.db import Draft
    client, _, uid, _ = native
    with SessionLocal() as db:
        db.add_all([Draft(user_id=uid, brief='Native ' + state, status=state)
                    for state in ['draft', 'cancelled', 'failed', 'partial', 'needs_review', 'published']])
        db.commit()
    assert {r['status'] for r in client.get('/api/drafts?status=draft').json()} == {'draft', 'cancelled'}
    assert {r['status'] for r in client.get('/api/drafts?status=needs_review').json()} == {'failed', 'partial', 'needs_review'}
    assert {r['status'] for r in client.get('/api/drafts?status=published').json()} == {'published'}
    assert client.get('/api/drafts?status=invalid').status_code == 422
    result = client.get('/api/native/schedule-summary')
    assert result.status_code == 200 and 'no-store' in result.headers['cache-control']
    assert result.json() == {'drafts': 2, 'scheduled': 0, 'overdue': 0, 'unconfirmed': 0, 'needs_review': 3}
    assert TestClient(app).get('/api/native/schedule-summary').status_code == 401


def test_native_profile_voice_and_draft_edits_are_the_same_saved_web_data(native):
    client, web, _, _ = native
    assert client.post('/account/profile', data={'display_name': 'Native creator'}, follow_redirects=False).status_code == 303
    fields = {'writing_tone': 'Warm and direct', 'audience': 'New pottery learners', 'topics': 'Clay',
              'things_to_avoid': 'Hype', 'example_posts': 'A little clay and a fresh start.',
              'preferred_post_length': '180', 'timezone': 'America/New_York'}
    assert client.post('/account/preferences', data=fields, follow_redirects=False).status_code == 303
    data = client.get('/api/native/account').json()
    assert data['profile']['name'] == 'Native creator'
    assert data['voice']['writing_tone'] == fields['writing_tone']
    assert data['voice']['timezone'] == fields['timezone']
    assert 'Warm and direct' in web.get('/account').text
    row = client.post('/api/drafts', json={}).json()
    payload = {'revision': row['revision'], 'brief': 'Shared idea', 'platforms': ['x'],
               'variants': {'x': {'posts': ['Edited native caption']}},
               'workspace': {'composer': '', 'selected_platforms': ['x'],
                             'conversation': [{'role': 'user', 'content': 'Shared idea'}]}}
    assert client.patch(f"/api/drafts/{row['id']}", json=payload).status_code == 200
    result = web.get(f"/api/drafts/{row['id']}").json()
    assert result['variants'] == payload['variants']
    assert result['workspace']['conversation'] == payload['workspace']['conversation']


def test_native_snapshot_confirmation_preserves_explicit_approval_and_duplicate_guard(native, monkeypatch):
    import nova.app as module
    from nova.security import encrypt
    client, _, uid, _ = native
    with SessionLocal() as db:
        db.add(SocialConnection(user_id=uid, platform='x', account_id='native-synthetic',
                               display_name='Native test', scope='tweet.write', encrypted_access_token=encrypt('synthetic')))
        db.commit()
    calls = []
    monkeypatch.setattr(module, 'publish_platform', lambda *a, **kw: calls.append(kw) or {'post_id': 'synthetic'})
    row = client.post('/api/drafts', json={}).json()
    variants = {'x': {'posts': ['Only the reviewed caption']}}
    assert client.patch(f"/api/drafts/{row['id']}", json={'revision': row['revision'], 'platforms': ['x'], 'variants': variants}).status_code == 200
    body = {'draft_id': row['id'], 'platforms': ['x'], 'variants': variants, 'media_asset_ids': [], 'link_url': '', 'publish_options': {}}
    assert client.post('/api/publish', json=body).status_code == 400
    result = client.post('/api/publish-review', json=body)
    assert result.status_code == 200, result.text
    reviewed = result.json()
    assert not calls
    # This is precisely the payload constructed from NativePublishView's snapshot.
    confirmation = {key: reviewed['snapshot'][key] for key in body}
    confirmation['review_token'] = reviewed['review_token']
    changed = {**confirmation, 'variants': {'x': {'posts': ['Unapproved replacement']}}}
    assert client.post('/api/publish', json=changed).status_code == 409
    assert not calls
    assert client.post('/api/publish', json=confirmation).status_code == 200
    assert client.post('/api/publish', json=confirmation).status_code == 200
    assert len(calls) == 1 and calls[0]['posts'] == variants['x']['posts']
