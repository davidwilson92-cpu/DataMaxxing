"""Deletion must target the exact reviewed revision/identity, including in-flight races."""
from datetime import timedelta
import pytest
from sqlalchemy import delete
from nova.db import Draft,SessionLocal
from test_account_integrity import account


def prepared():
    client,uid,*_=account();created=client.post('/api/drafts',json={}).json()
    return client,uid,client.get(f"/api/drafts/{created['id']}").json()


@pytest.mark.parametrize('change',['replacement','revision','status'])
@pytest.mark.parametrize('checked',[False,True])
def test_deletion_does_not_remove_a_record_changed_after_lookup(monkeypatch,change,checked):
    from nova import workspace
    client,uid,original=prepared();remove=workspace.delete_unsubmitted_draft
    def race(db,row,**kwargs):
        with SessionLocal() as other:
            current=other.get(Draft,row.id)
            if change=='replacement':
                fields=dict(id=current.id,user_id=uid,brand_id=current.brand_id,revision=current.revision,created_at=current.created_at+timedelta(seconds=1))
                other.execute(delete(Draft).where(Draft.id==current.id));other.add(Draft(**fields,brief='Replacement must remain'))
            elif change=='revision':current.brief='Newer edit must remain';current.revision+=1
            else:current.status='scheduled'
            other.commit()
        return remove(db,row,**kwargs)
    monkeypatch.setattr(workspace,'delete_unsubmitted_draft',race)
    result=client.request("DELETE",f"/api/drafts/{original['id']}"+("/checked" if checked else ""),json={"revision":original["revision"],"expected_created_at":original["created_at"]})
    assert result.status_code==409,result.text
    current=client.get(f"/api/drafts/{original['id']}")
    assert current.status_code==200,current.text
    if change=='replacement':assert current.json()['brief']=='Replacement must remain'
    elif change=='revision':assert current.json()['revision']==original['revision']+1
    else:assert current.json()['status']=='scheduled'


def test_checked_deletion_requires_reviewed_identity_and_revision():
    client,uid,draft=prepared()
    response=client.request('DELETE',f"/api/drafts/{draft['id']}/checked",json={'revision':draft['revision'],'expected_created_at':draft['created_at']})
    assert response.status_code==204,response.text
    assert client.get(f"/api/drafts/{draft['id']}").status_code==404


def checked(client,draft,**overrides):
    return client.request('DELETE',f"/api/drafts/{draft['id']}/checked",json={
        'revision':draft['revision'],'expected_created_at':draft['created_at'],**overrides})


@pytest.mark.parametrize('change',['replacement','revision'])
def test_stale_review_before_request_cannot_delete_newer_record(change):
    client,uid,draft=prepared()
    with SessionLocal() as db:
        current=db.get(Draft,draft['id'])
        if change=='revision':current.revision+=1;current.brief='Keep newer content'
        else:
            fields=dict(id=current.id,user_id=uid,brand_id=current.brand_id,revision=current.revision,created_at=current.created_at+timedelta(seconds=1))
            db.execute(delete(Draft).where(Draft.id==current.id));db.add(Draft(**fields,brief='Keep replacement'))
        db.commit()
    assert checked(client,draft).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").status_code==200


@pytest.mark.parametrize('field,value',[('revision',None),('revision','0'),('revision',True),('revision',-1),('revision',2**63),
    ('expected_created_at',None),('expected_created_at',''),('expected_created_at',123),('expected_created_at','x'*65)])
def test_invalid_review_cannot_delete(field,value):
    client,_,draft=prepared()
    assert checked(client,draft,**{field:value}).status_code==422
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft


def test_replayed_delete_cannot_remove_reused_id_after_lost_acknowledgement():
    client,uid,draft=prepared()
    assert checked(client,draft).status_code==204
    assert checked(client,draft).status_code==404
    from datetime import datetime
    with SessionLocal() as db:
        db.add(Draft(id=draft['id'],user_id=uid,brief='Replacement after successful deletion',created_at=datetime.fromisoformat(draft['created_at'])+timedelta(seconds=1)));db.commit()
    assert checked(client,draft).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").json()['brief']=='Replacement after successful deletion'


def test_delete_isolated_by_account_brand_and_authentication():
    from fastapi.testclient import TestClient
    from nova.app import app
    client,_,draft=prepared();stranger,*_=account()
    assert checked(stranger,draft).status_code==404
    assert checked(TestClient(app),draft).status_code==401
    assert client.post('/brands',data={'name':'Other deletion scope'},follow_redirects=False).status_code==303
    assert checked(client,draft).status_code==404
    assert client.get(f"/api/drafts/{draft['id']}",headers={'X-Zova-Brand':'0'}).json()==draft


@pytest.mark.parametrize('checked_route',[False,True])
def test_revocation_after_authentication_blocks_deletion(monkeypatch,checked_route):
    from nova import generation_recovery
    from nova.db import User
    client,uid,draft=prepared();original=generation_recovery.lock_account
    def revoked(*args):
        with SessionLocal() as db:db.get(User,uid).auth_version+=1;db.commit()
        return original(*args)
    monkeypatch.setattr(generation_recovery,'lock_account',revoked)
    result=checked(client,draft) if checked_route else client.delete(f"/api/drafts/{draft['id']}")
    assert result.status_code==401
    with SessionLocal() as db:assert db.get(Draft,draft['id']) is not None


@pytest.mark.parametrize('status',['published','scheduled','publishing','needs_review','partial'])
def test_submitted_or_partial_history_is_retained(status):
    client,_,draft=prepared()
    with SessionLocal() as db:db.get(Draft,draft['id']).status=status;db.commit()
    assert checked(client,draft).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").json()['status']==status


def test_delivery_reference_added_after_lookup_prevents_deletion(monkeypatch):
    from nova import workspace
    from nova.db import ScheduledPost,utcnow
    client,uid,draft=prepared();remove=workspace.delete_unsubmitted_draft
    def referenced(db,row,**kwargs):
        with SessionLocal() as other:
            other.add(ScheduledPost(user_id=uid,draft_id=row.id,platform='x',content_json='{}',scheduled_at=utcnow()));other.commit()
        return remove(db,row,**kwargs)
    monkeypatch.setattr(workspace,'delete_unsubmitted_draft',referenced)
    assert checked(client,draft).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").status_code==200


def test_failed_delete_rolls_back_reference_cleanup_and_keeps_receipts(monkeypatch):
    from sqlalchemy import event,select
    from nova.db import DraftCreationOperation,GenerationOperation
    from uuid import uuid4
    client,uid,*_=account();operation=str(uuid4());path=f'/api/draft-creations/{operation}'
    receipt=client.post(path,json={}).json();draft=client.get(f"/api/drafts/{receipt['draft_id']}").json()
    with SessionLocal() as db:
        generation=GenerationOperation(user_id=uid,operation_id=str(uuid4()),status='pending',input_draft_id=draft['id'])
        db.add(generation);db.commit();gid=generation.id
    def failed(*args):raise RuntimeError('Synthetic deletion failure')
    event.listen(Draft,'before_delete',failed)
    try:assert checked(client,draft).status_code==500
    finally:event.remove(Draft,'before_delete',failed)
    assert client.get(path).json()==receipt
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft
    with SessionLocal() as db:
        generation=db.get(GenerationOperation,gid);assert generation.status=='pending' and generation.input_draft_id==draft['id']
    assert checked(client,draft).status_code==204
    assert client.get(path).json()['result_available'] is False
    with SessionLocal() as db:
        generation=db.get(GenerationOperation,gid);assert generation.status=='cancelled' and generation.input_draft_id is None


@pytest.mark.parametrize('first',['delete','publish'])
def test_checked_deletion_serializes_with_reviewed_publication(monkeypatch,first):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from sqlalchemy import select,func
    from nova import allowances
    from nova.db import Publication
    import nova.app as module
    from test_reviewed_publication import prepared as publication_fixture,review
    client,uid,_,body=publication_fixture();approved=review(client,body)
    draft=client.get(f"/api/drafts/{body['draft_id']}").json()
    calls=[];monkeypatch.setattr(module,'publish_platform',lambda *a,**k:calls.append(1) or {'post_id':'synthetic-only'})
    original=allowances.lock;locked=threading.Event();attempted=threading.Event();release=threading.Event()
    counter=0;counter_lock=threading.Lock()
    def hold_first(db,owner):
        nonlocal counter
        with counter_lock:counter+=1;position=counter
        if position==2:attempted.set()
        original(db,owner)
        if position==1:
            locked.set();assert release.wait(15),'Synthetic lock release timed out'
    monkeypatch.setattr(allowances,'lock',hold_first)
    # SQLite serializes the middleware rate-limit write before the account lock.
    # Observe the second incoming HTTP mutation before that write, rather than
    # requiring it to cross a global writer lock deliberately held by this fixture.
    from nova import request_security
    allowed=request_security.allowed_request
    def observe_arrival(*args):
        if locked.is_set() and not release.is_set():attempted.set()
        return allowed(*args)
    monkeypatch.setattr(request_security,'allowed_request',observe_arrival)
    actions={'delete':lambda:checked(client,draft),'publish':lambda:client.post('/api/publish',json=approved)}
    second='publish' if first=='delete' else 'delete'
    with ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(actions[first])
        try:
            assert locked.wait(10)
            b=pool.submit(actions[second]);assert attempted.wait(10)
            assert not b.done()
        finally:release.set()
        results={first:a.result(timeout=20),second:b.result(timeout=20)}
    if first=='delete':
        assert results['delete'].status_code==204
        assert results['publish'].status_code==400,results['publish'].text
        assert calls==[]
        with SessionLocal() as db:assert db.scalar(select(func.count(Publication.id)).where(Publication.user_id==uid))==0
    else:
        assert results['publish'].status_code==200,results['publish'].text
        assert results['delete'].status_code==409,results['delete'].text
        assert calls==[1]
        assert client.get(f"/api/drafts/{draft['id']}").json()['status']=='published'


def test_existing_browser_delete_remains_compatible_and_rejects_inflight_edit(monkeypatch):
    from nova import workspace
    client,uid,draft=prepared();remove=workspace.delete_unsubmitted_draft
    def changed(db,row,**kwargs):
        with SessionLocal() as other:
            current=other.get(Draft,row.id);current.revision+=1;current.brief='New browser edit';other.commit()
        return remove(db,row,**kwargs)
    monkeypatch.setattr(workspace,'delete_unsubmitted_draft',changed)
    result=client.post(f"/drafts/{draft['id']}/delete",follow_redirects=False)
    assert result.status_code==303 and 'error=' in result.headers['location']
    from urllib.parse import unquote_plus
    assert 'draft changed' in unquote_plus(result.headers['location']).lower()
    assert client.get(f"/api/drafts/{draft['id']}").json()['brief']=='New browser edit'
    monkeypatch.setattr(workspace,'delete_unsubmitted_draft',remove)
    result=client.post(f"/drafts/{draft['id']}/delete",follow_redirects=False)
    assert result.status_code==303 and 'deleted=1' in result.headers['location']
    assert client.get(f"/api/drafts/{draft['id']}").status_code==404


def test_legacy_delivery_reference_with_wrong_brand_still_retains_history():
    from nova.db import Brand,ScheduledPost,utcnow
    client,uid,draft=prepared()
    with SessionLocal() as db:
        brand=Brand(user_id=uid,name='Synthetic legacy workspace');db.add(brand);db.flush()
        db.add(ScheduledPost(user_id=uid,brand_id=brand.id,draft_id=draft['id'],platform='x',content_json='{}',scheduled_at=utcnow()));db.commit()
    assert checked(client,draft).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").status_code==200


@pytest.mark.parametrize('draft_id',[0,-1,2**63])
def test_checked_delete_rejects_out_of_range_identifier_without_mutation(draft_id):
    client,_,draft=prepared()
    reply=client.request('DELETE',f'/api/drafts/{draft_id}/checked',json={'revision':draft['revision'],'expected_created_at':draft['created_at']})
    assert reply.status_code==422
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft


def test_browser_delete_revocation_keeps_authentication_error(monkeypatch):
    from nova import generation_recovery
    from nova.db import User
    client,uid,draft=prepared();lock=generation_recovery.lock_account
    def revoked(*args):
        with SessionLocal() as other:
            user=other.get(User,uid);user.auth_version+=1;other.commit()
        return lock(*args)
    monkeypatch.setattr(generation_recovery,'lock_account',revoked)
    response=client.post(f"/drafts/{draft['id']}/delete",follow_redirects=False)
    assert response.status_code==401,response.text
    assert 'Sign in again' in response.json()['detail']
    with SessionLocal() as db:assert db.get(Draft,draft['id']) is not None
