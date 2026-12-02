"""Synthetic provider responses; real isolated database and concurrent sessions."""
import json
import pytest
from sqlalchemy import select, update
from nova.db import SessionLocal, Publication, SocialConnection, Draft, Activity
from nova.publishing_workflow import reconcile_instagram
from test_reviewed_publication import prepared


def pending(return_client=False):
    client, uid, _, body = prepared(('instagram',))
    with SessionLocal() as db:
        connection = db.scalar(select(SocialConnection).where(SocialConnection.user_id == uid))
        draft = db.get(Draft, body['draft_id']); draft.status = 'needs_review'
        row = Publication(user_id=uid, draft_id=draft.id, platform='instagram', connection_id=connection.id,
            review_code='synthetic-original-attempt', status='unknown', result_json=json.dumps({'container_id':'synthetic-container', 'phase':'publishing'}))
        db.add(row); db.flush()
        db.add(Activity(user_id=uid, draft_id=draft.id, platform='instagram', status='unknown', error='Keep uncertain history'))
        db.commit()
        return (client, uid, draft.id, row.id) if return_client else (uid, draft.id, row.id)


class Published:
    status_code = 200
    def json(self): return {'status_code':'PUBLISHED'}


def test_legacy_result_route_returns_the_reconciled_ledger_without_resend(monkeypatch):
    client, _, draft_id, _ = pending(True); calls=[]
    monkeypatch.setattr('httpx.get', lambda *a, **k: calls.append(True) or Published())
    response=client.get('/api/publications/'+str(draft_id))
    assert response.status_code==200
    assert response.json()['draft_status']=='published'
    assert response.json()['results']['instagram']['status']=='published'
    assert calls==[True]
    response=client.get('/api/publications/'+str(draft_id))
    assert response.status_code==200 and calls==[True]


def test_late_instagram_response_cannot_overwrite_another_attempt(monkeypatch):
    uid, draft_id, row_id = pending()
    replacement = json.dumps({'container_id':'synthetic-new-container','phase':'publishing'})
    def reply(*args, **kwargs):
        with SessionLocal() as other:
            other.execute(update(Publication).where(Publication.id == row_id).values(
                review_code='synthetic-new-attempt', result_json=replacement, status='unknown'))
            other.commit()
        return Published()
    monkeypatch.setattr('httpx.get', reply)
    with SessionLocal() as db:
        reconcile_instagram(db, db.get(Publication, row_id))
    with SessionLocal() as db:
        row = db.get(Publication, row_id)
        assert row.status == 'unknown' and row.result_json == replacement
        assert row.review_code == 'synthetic-new-attempt'
        assert db.get(Draft, draft_id).status == 'needs_review'
        assert db.scalar(select(Activity).where(Activity.user_id == uid)).status == 'unknown'


@pytest.mark.parametrize('change', ['cancelled', 'connection'])
def test_late_reply_cannot_override_new_status_or_destination(monkeypatch, change):
    uid, _, row_id = pending()
    with SessionLocal() as db:
        original = db.get(Publication, row_id).connection_id
        connection = db.get(SocialConnection, original)
        second = SocialConnection(user_id=uid, platform='instagram', account_id='synthetic-second',
            encrypted_access_token=connection.encrypted_access_token)
        db.add(second); db.commit(); replacement = second.id
    def reply(*args, **kwargs):
        with SessionLocal() as other:
            values = {'status':'cancelled'} if change == 'cancelled' else {'connection_id':replacement}
            other.execute(update(Publication).where(Publication.id == row_id).values(**values)); other.commit()
        return Published()
    monkeypatch.setattr('httpx.get', reply)
    with SessionLocal() as db: reconcile_instagram(db, db.get(Publication, row_id))
    with SessionLocal() as db:
        row = db.get(Publication, row_id)
        assert row.status == ('cancelled' if change == 'cancelled' else 'unknown')
        assert row.connection_id == (original if change == 'cancelled' else replacement)
        assert json.loads(row.result_json)['phase'] == 'publishing'


def test_only_receipted_activity_and_exact_scheduled_attempt_are_updated(monkeypatch):
    from nova.db import ScheduledPost, utcnow
    uid, draft_id, row_id = pending()
    with SessionLocal() as db:
        row = db.get(Publication, row_id); evidence = json.loads(row.result_json)
        evidence['post_id'] = 'synthetic-post'; row.result_json = json.dumps(evidence)
        matching = Activity(user_id=uid, draft_id=draft_id, platform='instagram', status='unknown',
            platform_post_id='synthetic-post', error='old uncertainty')
        other = Activity(user_id=uid, draft_id=draft_id, platform='instagram', status='unknown', platform_post_id='other-post')
        db.add_all([matching,other]); db.flush(); matching_id, other_id = matching.id, other.id
        jobs=[]
        for content in [json.dumps({'publication_id':row_id,'review_code':row.review_code}),
                        json.dumps({'publication_id':row_id,'review_code':'other-attempt'}), 'private invalid schedule', '[]']:
            job=ScheduledPost(user_id=uid,draft_id=draft_id,platform='instagram',connection_id=row.connection_id,
                content_json=content,scheduled_at=utcnow(),status='unknown',error='keep until attributed')
            db.add(job);db.flush();jobs.append(job.id)
        db.commit()
    monkeypatch.setattr('httpx.get', lambda *a, **k: Published())
    with SessionLocal() as db: reconcile_instagram(db, db.get(Publication, row_id))
    with SessionLocal() as db:
        assert db.get(Activity, matching_id).status == 'published' and db.get(Activity, matching_id).error is None
        assert db.get(Activity, other_id).status == 'unknown'
        assert db.get(ScheduledPost, jobs[0]).status == 'published' and db.get(ScheduledPost, jobs[0]).error is None
        assert all(db.get(ScheduledPost, item).status == 'unknown' for item in jobs[1:])


@pytest.mark.parametrize('raw', ['private malformed evidence', '[]', '{"container_id":42}', '{}'])
def test_bad_stored_receipt_does_not_call_provider_or_change_state(monkeypatch, raw):
    _, _, row_id = pending(); calls=[]
    with SessionLocal() as db:
        row=db.get(Publication,row_id);row.result_json=raw;db.commit()
    monkeypatch.setattr('httpx.get', lambda *a, **k: calls.append(True) or Published())
    with SessionLocal() as db: reconcile_instagram(db, db.get(Publication, row_id))
    with SessionLocal() as db:
        row=db.get(Publication,row_id);assert row.status=='unknown' and row.result_json==raw
    assert calls==[]


def test_nonpublished_response_preserves_receipt_and_throttles_repeat_checks(monkeypatch):
    _, _, row_id = pending(); calls=[]
    class Processing:
        status_code=200
        def json(self): return {'status_code':'IN_PROGRESS'}
    monkeypatch.setattr('httpx.get', lambda *a, **k: calls.append(True) or Processing())
    with SessionLocal() as db:
        row=db.get(Publication,row_id);before=row.result_json
        for _ in range(3):reconcile_instagram(db,row)
        db.refresh(row);assert row.status=='unknown' and row.result_json==before
    assert calls==[True]


def test_late_instagram_response_cannot_replace_newer_receipt_same_attempt(monkeypatch):
    _, _, row_id = pending()
    replacement = json.dumps({'container_id':'synthetic-newer-receipt','phase':'publishing'})
    def reply(*args, **kwargs):
        with SessionLocal() as other:
            other.execute(update(Publication).where(Publication.id == row_id).values(result_json=replacement))
            other.commit()
        return Published()
    monkeypatch.setattr('httpx.get', reply)
    with SessionLocal() as db: reconcile_instagram(db, db.get(Publication, row_id))
    with SessionLocal() as db:
        row = db.get(Publication, row_id)
        assert row.status == 'unknown' and row.result_json == replacement


def test_published_container_does_not_confirm_unattributed_history(monkeypatch):
    uid, draft_id, row_id = pending()
    monkeypatch.setattr('httpx.get', lambda *a, **k: Published())
    with SessionLocal() as db: reconcile_instagram(db, db.get(Publication, row_id))
    with SessionLocal() as db:
        assert db.get(Publication, row_id).status == 'published'
        assert db.get(Draft, draft_id).status == 'published'
        # Historical activity has no attempt identity; draft/platform alone is insufficient.
        assert db.scalar(select(Activity).where(Activity.user_id == uid)).status == 'unknown'
