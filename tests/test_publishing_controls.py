from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from nova.app import app
from nova.db import PublishingControlEvent, SessionLocal
from nova.publishing_controls import snapshot,change
from test_reviewed_publication import prepared,review
from test_account_integrity import account


@pytest.fixture(autouse=True)
def reset_global_pause():
    yield
    with SessionLocal() as db:
        state=snapshot(db,'global')
        change(db,'global',False,state['revision'],'synthetic-cleanup')


def test_owner_pause_preserves_job_and_resume_sends_once(monkeypatch):
    from nova.scheduler import process_due
    client,uid,_,body=prepared()
    approved=review(client,body)
    assert client.post('/api/publish',json=approved).status_code==200
    initial=client.get('/api/publishing-control').json()
    paused=client.post('/api/publishing-control',json={'paused':True,'revision':initial['revision']})
    assert paused.status_code==200
    calls=[]
    monkeypatch.setattr('nova.scheduler.publish_platform',lambda *a,**kw:calls.append(kw['user_id']) or {'post_id':'synthetic'})
    process_due()
    assert uid not in calls
    assert client.get('/api/publications/'+str(body['draft_id'])).json()['draft_status']=='queued'
    assert client.post('/api/publishing-control',json={'paused':False,'revision':initial['revision']}).status_code==409
    assert client.post('/api/publishing-control',json={'paused':False,'revision':paused.json()['revision']}).status_code==200
    process_due();process_due()
    assert calls.count(uid)==1


def test_owner_cannot_change_other_workspace_or_global(monkeypatch):
    from nova.db import Brand
    owner,uid,_,_=account();other,_,_,_=account()
    with SessionLocal() as db:
        brand=Brand(user_id=uid,name='Protected');db.add(brand);db.commit();bid=brand.id
    assert other.post('/api/publishing-control?workspace='+str(bid),json={'paused':True,'revision':0}).status_code==404
    assert TestClient(app).get('/api/publishing-control').status_code==401
    monkeypatch.setenv('SCHEDULER_SECRET','read-only-operations')
    monkeypatch.setenv('PUBLISHING_CONTROL_SECRET','synthetic-control')
    assert owner.post('/internal/publishing-control',headers={'Authorization':'Bearer read-only-operations'},json={'paused':True,'revision':0}).status_code==401
    headers={'Authorization':'Bearer synthetic-control'}
    current=owner.get('/internal/publishing-control',headers=headers).json()
    assert owner.post('/internal/publishing-control',headers=headers,json={'paused':True,'revision':current['revision']}).status_code==200
    local=owner.get('/api/publishing-control').json()
    changed=owner.post('/api/publishing-control',json={'paused':False,'revision':local['revision']}).json()
    assert changed['effective_paused'] is True


def test_global_pause_blocks_legacy_without_losing_job():
    from test_legacy_queue import account as legacy_account,submit
    from nova.legacy_queue import process_legacy
    client,uid,headers=legacy_account();job=submit(client,headers).json()
    with SessionLocal() as db:
        state=snapshot(db,'global');change(db,'global',True,state['revision'],'synthetic-operator')
    calls=[]
    process_legacy(publisher=lambda *args:calls.append(args) or {'post_id':'synthetic'})
    assert not calls
    assert client.get(job['status_url'],headers=headers).json()['status']=='queued'
    with SessionLocal() as db:
        state=snapshot(db,'global');change(db,'global',False,state['revision'],'synthetic-operator')
    process_legacy(publisher=lambda *args:calls.append(args) or {'post_id':'synthetic'})
    assert len(calls)==1


def test_concurrent_control_changes_reject_stale_revision_and_audit():
    client,uid,token,_=account()
    current=client.get('/api/publishing-control').json()
    def write(paused):
        c=TestClient(app);c.cookies.set('nova_session',token)
        return c.post('/api/publishing-control',json={'paused':paused,'revision':current['revision']}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses=list(pool.map(write,[True,False]))
    assert sorted(statuses)==[200,409]
    with SessionLocal() as db:
        events=db.scalars(select(PublishingControlEvent).where(PublishingControlEvent.control_key==f'workspace:{uid}:0')).all()
        assert len(events)==1 and events[0].actor==f'user:{uid}'
        events[0].actor='rewritten'
        with pytest.raises(HTTPException):db.commit()
        db.rollback()


def test_form_is_accessible_and_preserves_workspace():
    client,_,_,_=account()
    page=client.get('/publishing-controls')
    assert page.status_code==200
    assert 'Pause publishing' in page.text and 'cannot recall' in page.text
    state=client.get('/api/publishing-control').json()
    result=client.post('/publishing-controls',data={'paused':'true','revision':state['revision']})
    assert 'Resume saved posts' in result.text
    assert 'Pause or resume publishing' in client.get('/account').text


def test_database_rejects_control_history_rewrite():
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    with SessionLocal() as db:
        state=snapshot(db,'global');change(db,'global',False,state['revision'],'synthetic-operator')
        for statement in ('UPDATE zova_publishing_control_events SET actor=:actor',
                          'DELETE FROM zova_publishing_control_events WHERE actor=:actor'):
            with pytest.raises(DBAPIError):db.execute(text(statement),{'actor':'synthetic-operator'})
            db.rollback()
        if db.bind.dialect.name=='postgresql':
            with pytest.raises(DBAPIError):db.execute(text('TRUNCATE zova_publishing_control_events'))
            db.rollback()


def test_pause_after_first_claim_stops_next_older_schedule(monkeypatch):
    import json
    from nova.db import ScheduledPost,SocialConnection,utcnow
    from nova.scheduler import process_due
    client,uid,_,body=prepared()
    with SessionLocal() as db:
        conn=db.scalar(select(SocialConnection).where(SocialConnection.user_id==uid))
        for _ in range(2):
            db.add(ScheduledPost(user_id=uid,draft_id=body['draft_id'],platform='x',connection_id=conn.id,
                                 scheduled_at=utcnow(),content_json=json.dumps({'posts':['Synthetic']})))
        db.commit()
    calls=[]
    def publisher(*args,**kwargs):
        calls.append(kwargs['user_id'])
        with SessionLocal() as db:
            state=snapshot(db,'global');change(db,'global',True,state['revision'],'synthetic-in-flight-pause')
        return {'post_id':'in-flight-completed'}
    monkeypatch.setattr('nova.scheduler.publish_platform',publisher)
    process_due()
    assert calls==[uid]
    with SessionLocal() as db:
        statuses=db.scalars(select(ScheduledPost.status).where(ScheduledPost.user_id==uid)).all()
        assert sorted(statuses)==['published','scheduled']
        # Preserve evidence without leaving a synthetic send for another test.
        for row in db.scalars(select(ScheduledPost).where(ScheduledPost.user_id==uid,ScheduledPost.status=='scheduled')):
            row.status='cancelled'
        db.commit()
