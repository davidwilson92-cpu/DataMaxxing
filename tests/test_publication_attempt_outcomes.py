import hashlib
import json
from datetime import timedelta
from sqlalchemy import select
from nova.db import SessionLocal, Publication, PublishReview, Draft
from test_reviewed_publication import prepared, review


def check(client, approved):
    response = client.post('/api/publication-outcomes/check', json={'review_token': approved['review_token']})
    assert response.status_code == 200, response.text
    return response.json()


def submitted(monkeypatch, platforms=('x',)):
    import nova.app as module
    client, uid, _, body = prepared(platforms)
    approved = review(client, body)
    monkeypatch.setattr(module, 'publish_platform', lambda *a, **k: {'post_id': 'synthetic'})
    assert client.post('/api/publish', json=approved).status_code == 200
    return client, uid, approved


def test_outcome_binds_review_draft_and_every_destination(monkeypatch):
    client, uid, approved = submitted(monkeypatch, ('x', 'facebook'))
    assert client.get('/api/native/account').json()['capabilities']['publication_attempt_outcome'] == 1
    value = check(client, approved)
    assert value['review_identity'] == hashlib.sha256(approved['review_token'].encode()).hexdigest()
    assert value['draft_id'] == approved['draft_id']
    assert value['expected_platforms'] == ['x', 'facebook']
    assert value['complete'] is True
    assert {row['status'] for row in value['results'].values()} == {'published'}
    with SessionLocal() as db:
        frozen = json.loads(db.get(PublishReview, approved['review_token']).payload_json)
        assert value['draft_created_at'] == frozen['draft_created_at']
        assert db.get(PublishReview, approved['review_token']).status == 'submitted'


def test_scheduled_acceptance_is_known_without_running_the_job():
    from nova.db import utcnow, ScheduledPost
    client, uid, _, body = prepared()
    body['scheduled_local'] = (utcnow() + timedelta(days=1)).isoformat()
    approved = review(client, body)
    assert client.post('/api/schedule', json=approved).status_code == 200
    value = check(client, approved)
    assert value['complete'] is True and value['results']['x']['status'] == 'scheduled'
    with SessionLocal() as db:
        assert db.scalar(select(ScheduledPost).where(ScheduledPost.user_id == uid)).status == 'scheduled'


def test_malformed_snapshot_is_unverifiable_without_reflecting_private_data():
    client, _, _, body = prepared(); approved = review(client, body)
    with SessionLocal() as db:
        row = db.get(PublishReview, approved['review_token']); original = row.payload_json
    for raw in ['private malformed snapshot', '[]', json.dumps({**json.loads(original), 'platforms': ['x', 'x']})]:
        with SessionLocal() as db:
            row = db.get(PublishReview, approved['review_token']); row.payload_json = raw; db.commit()
        value = check(client, approved)
        assert value['complete'] is False and value['state'] == 'unverifiable'
        assert 'private malformed' not in json.dumps(value)


def test_other_attempt_cannot_supply_an_old_attempt_outcome(monkeypatch):
    client, uid, approved = submitted(monkeypatch)
    with SessionLocal() as db:
        row = db.scalar(select(Publication).where(Publication.user_id == uid))
        row.review_code = 'different-reviewed-attempt'; db.commit()
    assert client.get('/api/publications/' + str(approved['draft_id'])).json()['draft_status'] == 'published'
    value = check(client, approved)
    assert value['complete'] is False
    assert value['results']['x']['state'] == 'different_attempt'


def test_missing_destination_and_replaced_draft_remain_unresolved(monkeypatch):
    client, uid, approved = submitted(monkeypatch, ('x', 'facebook'))
    with SessionLocal() as db:
        row = db.scalar(select(Publication).where(Publication.user_id == uid, Publication.platform == 'facebook'))
        db.delete(row); db.commit()
    value = check(client, approved)
    assert value['complete'] is False
    assert value['results']['facebook']['state'] == 'missing'
    with SessionLocal() as db:
        draft = db.get(Draft, approved['draft_id']); draft.created_at += timedelta(days=1); db.commit()
    value = check(client, approved)
    assert value['complete'] is False
    assert value['state'] == 'draft_identity_changed'


def test_unsubmitted_and_legacy_review_cannot_be_closed_by_reading():
    client, _, _, body = prepared()
    approved = review(client, body)
    assert check(client, approved)['complete'] is False
    with SessionLocal() as db:
        row = db.get(PublishReview, approved['review_token']); payload = json.loads(row.payload_json)
        payload.pop('draft_created_at', None); row.payload_json = json.dumps(payload); db.commit()
    value = check(client, approved)
    assert value['complete'] is False
    assert value['state'] == 'legacy_review'


def test_another_account_cannot_read_review_outcome():
    client, _, _, body = prepared(); approved = review(client, body)
    other, _, _, _ = prepared()
    response = other.post('/api/publication-outcomes/check', json={'review_token': approved['review_token']})
    assert response.status_code == 404


def test_malformed_request_is_rejected_without_echoing_token():
    client, _, _, _ = prepared()
    for value in [None, 42, 'private invalid token', 'x' * 65]:
        response = client.post('/api/publication-outcomes/check', json={'review_token': value})
        assert response.status_code == 422
        if isinstance(value, str):
            assert value not in response.text


def test_brand_scope_and_private_snapshot_are_not_exposed(monkeypatch):
    from nova.db import Brand
    client, uid, approved = submitted(monkeypatch)
    with SessionLocal() as db:
        brand = Brand(user_id=uid, name='Other synthetic workspace'); db.add(brand); db.commit(); other_id = brand.id
    response = client.post('/api/publication-outcomes/check', headers={'X-Zova-Brand': str(other_id)}, json={'review_token': approved['review_token']})
    assert response.status_code == 404
    response = client.post('/api/publication-outcomes/check', json={'review_token': approved['review_token']})
    assert response.status_code == 200
    assert approved['review_token'] not in response.text
    assert 'Approved text' not in response.text


def test_malformed_ledger_and_changed_destination_cannot_complete(monkeypatch):
    client, uid, approved = submitted(monkeypatch, ('x', 'facebook'))
    with SessionLocal() as db:
        row = db.scalar(select(Publication).where(Publication.user_id == uid, Publication.platform == 'x'))
        row.result_json = 'private malformed provider evidence'; db.commit()
    value = check(client, approved)
    assert value['complete'] is False and value['results']['x']['state'] == 'unverifiable'
    assert 'private malformed' not in json.dumps(value)
    with SessionLocal() as db:
        row = db.scalar(select(Publication).where(Publication.user_id == uid, Publication.platform == 'x'))
        other = db.scalar(select(Publication).where(Publication.user_id == uid, Publication.platform == 'facebook'))
        row.result_json = '{}'; row.connection_id = other.connection_id; db.commit()
    value = check(client, approved)
    assert value['complete'] is False and value['results']['x']['state'] == 'destination_changed'


def test_frozen_identity_is_checked_before_provider_dispatch(monkeypatch):
    import nova.app as module
    client, _, _, body = prepared(); approved = review(client, body); calls = []
    with SessionLocal() as db:
        row = db.get(Draft, body['draft_id']); row.created_at += timedelta(days=1); db.commit()
    monkeypatch.setattr(module, 'publish_platform', lambda *a, **k: calls.append(True) or {'post_id': 'synthetic'})
    response = client.post('/api/publish', json=approved)
    assert response.status_code == 409
    assert calls == []
    with SessionLocal() as db:
        assert db.get(PublishReview, approved['review_token']).status == 'review'
        assert not db.scalars(select(Publication).where(Publication.draft_id == body['draft_id'])).all()


def test_read_does_not_refresh_provider_or_change_pending_evidence(monkeypatch):
    client, uid, approved = submitted(monkeypatch)
    with SessionLocal() as db:
        row = db.scalar(select(Publication).where(Publication.user_id == uid)); row.status = 'unknown'
        row.result_json = json.dumps({'phase': 'publishing', 'private': 'synthetic-secret'}); db.commit(); before = row.result_json
    value = check(client, approved)
    assert value['complete'] is False and value['results']['x']['state'] == 'pending'
    assert 'synthetic-secret' not in json.dumps(value)
    with SessionLocal() as db:
        row = db.scalar(select(Publication).where(Publication.user_id == uid))
        assert row.status == 'unknown' and row.result_json == before
