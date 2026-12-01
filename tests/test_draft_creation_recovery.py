"""A scoped creation receipt must survive retries without allocating another draft."""
from uuid import uuid4
from sqlalchemy import select,func
from test_account_integrity import account
from nova.db import SessionLocal,Draft


def test_same_creation_operation_returns_one_draft_after_lost_acknowledgement():
    client,uid,*_=account();operation=str(uuid4());path=f'/api/draft-creations/{operation}'
    first=client.post(path,json={})
    assert first.status_code==200,first.text
    # Treat the first acknowledgement as lost; retry the exact operation identifier.
    retry=client.post(path,json={});assert retry.status_code==200,retry.text
    assert retry.json()==first.json()
    result=retry.json();assert result['status']=='created' and result['result_available']
    loaded=client.get(f"/api/drafts/{result['draft_id']}").json()
    assert loaded['created_at']==result['result_created_at'] and loaded['revision']==result['revision']==0
    assert client.get(path).json()==result
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==1


def test_legacy_creation_has_no_replay_identity_and_remains_compatible():
    client,uid,*_=account()
    first=client.post('/api/drafts',json={});second=client.post('/api/drafts',json={})
    assert first.status_code==second.status_code==200
    assert first.json()['id']!=second.json()['id']
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==2


import pytest
from nova.db import DraftCreationOperation, User


def created():
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    result=client.post(path,json={});assert result.status_code==200,result.text
    return client,uid,path,result.json()


def test_cancel_before_arrival_prevents_creation_and_cancel_after_preserves_result():
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    first=client.post(path+'/cancel').json()
    assert first['status']=='cancelled' and not first['result_available']
    assert client.post(path,json={}).status_code==409
    assert client.post(path+'/cancel').json()==first
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==0
    client,_,path,result=created()
    assert client.post(path+'/cancel').json()==result
    assert client.get(f"/api/drafts/{result['draft_id']}").status_code==200


@pytest.mark.parametrize('cancel',[False,True])
def test_simultaneous_requests_serialize_creation_and_cancellation(monkeypatch,cancel):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from nova import draft_creation
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    barrier=Barrier(2);original=draft_creation.lock_account
    def synchronized_lock(*args):
        barrier.wait(10)
        return original(*args)
    monkeypatch.setattr(draft_creation,'lock_account',synchronized_lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(client.post,path,json={})
        second=pool.submit(client.post,path+'/cancel' if cancel else path,json={})
        replies=[first.result(timeout=20),second.result(timeout=20)]
    result=client.get(path).json()
    with SessionLocal() as db:
        count=db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))
        receipts=db.scalar(select(func.count(DraftCreationOperation.id)).where(DraftCreationOperation.user_id==uid))
    assert receipts==1
    if result['status']=='created':
        assert count==1 and all(r.status_code==200 and r.json()==result for r in replies)
    else:
        assert cancel and count==0 and replies[0].status_code==409 and replies[1].status_code==200


def test_receipt_keeps_initial_revision_after_another_device_edits():
    from test_draft_write_identity import checked_payload
    client,_,path,result=created();draftpath=f"/api/drafts/{result['draft_id']}"
    draft=client.get(draftpath).json();body=checked_payload(draft)
    assert client.patch(draftpath+'/checked',json=body).status_code==200
    assert client.post(path,json={}).json()==result
    assert client.patch(draftpath+'/checked',json=body).status_code==409
    assert client.get(draftpath).json()['brief']=='Checked edit'


@pytest.mark.parametrize('reuse',[False,True])
def test_deleted_or_replaced_result_is_not_recreated(reuse):
    from sqlalchemy import delete
    from datetime import timedelta
    client,uid,path,result=created();draftpath=f"/api/drafts/{result['draft_id']}"
    if reuse:
        with SessionLocal() as db:
            old=db.get(Draft,result['draft_id']);date=old.created_at+timedelta(seconds=1)
            db.execute(delete(Draft).where(Draft.id==old.id));db.commit()
            db.add(Draft(id=result['draft_id'],user_id=uid,brief='Replacement',created_at=date));db.commit()
    else:assert client.delete(draftpath).status_code==204
    receipt=client.get(path).json()
    assert not receipt['result_available'] and receipt['draft_id'] is None
    assert receipt['result_created_at']==result['result_created_at']
    assert client.post(path,json={}).status_code==410
    assert client.post(path+'/cancel').json()==receipt
    if reuse:assert client.get(draftpath).json()['brief']=='Replacement'


def test_receipts_are_scoped_to_account_and_brand():
    client,_,path,result=created();stranger,*_=account()
    assert stranger.get(path).status_code==404
    foreign=stranger.post(path,json={}).json();assert foreign['draft_id']!=result['draft_id']
    assert stranger.post(path+'/cancel').json()==foreign
    assert client.get(path).json()==result
    assert client.post('/brands',data={'name':'Creation isolation'},follow_redirects=False).status_code==303
    assert client.get(path).status_code==404
    assert client.post(path+'/cancel').json()['status']=='cancelled'
    assert client.post(path,json={}).status_code==409
    assert client.get(path,headers={'X-Zova-Brand':'0'}).json()==result


@pytest.mark.parametrize('body',[{'brief':'must not silently discard'},[],None,'text',123])
def test_invalid_body_has_no_creation_side_effect(body):
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    assert client.post(path,json=body).status_code==422
    assert client.get(path).status_code==404
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==0


def test_malformed_operation_and_unknown_receipt():
    client,*_=account()
    for method,suffix in [('get',''),('post',''),('post','/cancel')]:
        response=getattr(client,method)('/api/draft-creations/not-a-uuid'+suffix,**({'json':{}} if method=='post' else {}))
        assert response.status_code==422
    assert client.get(f'/api/draft-creations/{uuid4()}').status_code==404


def test_entitlement_is_checked_only_for_new_allocation(monkeypatch):
    from fastapi import HTTPException
    import nova.app as module
    client,uid,path,result=created()
    def denied(*args):raise HTTPException(402,'Synthetic entitlement denied')
    monkeypatch.setattr(module,'subscription_guard',denied)
    assert client.post(path,json={}).json()==result
    other=f'/api/draft-creations/{uuid4()}'
    assert client.post(other,json={}).status_code==402
    assert client.get(other).status_code==404
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==1


def test_receipt_insert_failure_rolls_back_draft(monkeypatch):
    from sqlalchemy import event
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    def failed(*args):raise RuntimeError('Synthetic receipt insert failure')
    event.listen(DraftCreationOperation,'before_insert',failed)
    try:assert client.post(path,json={}).status_code==500
    finally:event.remove(DraftCreationOperation,'before_insert',failed)
    assert client.get(path).status_code==404
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==0
    assert client.post(path,json={}).status_code==200


def test_lost_postcommit_reply_is_recovered_without_second_creation(monkeypatch):
    from nova import draft_creation
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    original=draft_creation.outcome
    def lost(*args):raise RuntimeError('Synthetic postcommit reply loss')
    monkeypatch.setattr(draft_creation,'outcome',lost)
    assert client.post(path,json={}).status_code==500
    monkeypatch.setattr(draft_creation,'outcome',original)
    receipt=client.get(path).json()
    assert client.post(path,json={}).json()==receipt
    with SessionLocal() as db:assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==1


@pytest.mark.parametrize('cancel',[False,True])
def test_revocation_between_authentication_and_lock_prevents_mutation(monkeypatch,cancel):
    from nova import draft_creation
    client,uid,*_=account();path=f'/api/draft-creations/{uuid4()}'
    original=draft_creation.lock_account
    def revoked(*args):
        with SessionLocal() as db:
            db.get(User,uid).auth_version+=1;db.commit()
        return original(*args)
    monkeypatch.setattr(draft_creation,'lock_account',revoked)
    assert client.post(path+'/cancel' if cancel else path,json={}).status_code==401
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Draft.id)).where(Draft.user_id==uid))==0
        assert db.scalar(select(func.count(DraftCreationOperation.id)).where(DraftCreationOperation.user_id==uid))==0


def test_export_erasure_and_delayed_request_cannot_restore_receipts():
    from nova import data_lifecycle,draft_creation
    from fastapi import HTTPException
    client,uid,path,result=created()
    with SessionLocal() as db:
        old_user=db.get(User,uid);db.expunge(old_user)
        rows=data_lifecycle.export_account(db,uid)['zova_draft_creation_operations']
        assert len(rows)==1 and rows[0]['operation_id']==result['operation_id']
        data_lifecycle.erase_local_account(db,uid,'SYNTHETIC-CREATION-ERASURE',writes_paused=True)
    for operation in [draft_creation.cancel,lambda db,user,op:draft_creation.create(db,user,op,lambda _:None)]:
        with SessionLocal() as db:
            with pytest.raises(HTTPException) as error:operation(db,old_user,uuid4())
            assert error.value.status_code==401
            assert not db.scalars(select(DraftCreationOperation).where(DraftCreationOperation.user_id==uid)).all()


@pytest.mark.parametrize('method,suffix',[('get',''),('post',''),('post','/cancel')])
def test_signed_out_requests_cannot_access_creation_receipts(method,suffix):
    from fastapi.testclient import TestClient
    from nova.app import app
    _,_,path,_=created()
    client=TestClient(app)
    response=getattr(client,method)(path+suffix,**({'json':{}} if method=='post' else {}))
    assert response.status_code==401


def test_additive_table_preparation_preserves_existing_account_and_draft(tmp_path,monkeypatch):
    import os
    from sqlalchemy import create_engine,text
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import Session
    from nova.db import Base
    from nova.runtime import prepare_schema
    url=os.environ.get('ZOVA_TEST_POSTGRES')
    admin=None
    if url:
        parsed=make_url(url)
        assert parsed.host in {'localhost','127.0.0.1'} and parsed.database.startswith('zova_test_')
        schema='creation_recovery_'+uuid4().hex
        admin=create_engine(url)
        with admin.begin() as conn:conn.execute(text(f'CREATE SCHEMA {schema}'))
        isolated=create_engine(url,connect_args={'options':f'-csearch_path={schema}'})
    else:isolated=create_engine('sqlite:///'+str(tmp_path/'creation-upgrade.sqlite'))
    try:
        # Construct the pre-change schema, with a real retained account/draft.
        Base.metadata.create_all(isolated,tables=[t for t in Base.metadata.sorted_tables if t is not DraftCreationOperation.__table__])
        with Session(isolated) as db:
            user=User(email='creation-upgrade@example.test',password_hash='synthetic',auth_version=7)
            db.add(user);db.flush();uid=user.id
            draft=Draft(user_id=uid,brief='Preserve existing content',revision=9)
            db.add(draft);db.commit();did=draft.id;date=draft.created_at
        monkeypatch.setenv('ZOVA_SCHEMA_MODE','verify')
        with pytest.raises(RuntimeError,match='schema is incomplete'):prepare_schema(Base.metadata,isolated)
        # Only the new receipt table is prepared; no broad account/service/RLS change.
        DraftCreationOperation.__table__.create(isolated,checkfirst=True)
        DraftCreationOperation.__table__.create(isolated,checkfirst=True)
        prepare_schema(Base.metadata,isolated)
        with Session(isolated) as db:
            assert db.get(User,uid).auth_version==7
            draft=db.get(Draft,did)
            assert (draft.brief,draft.revision,draft.created_at)==('Preserve existing content',9,date)
            receipt=DraftCreationOperation(user_id=uid,brand_id=0,operation_id=str(uuid4()),status='created',result_draft_id=did,result_revision=9,result_created_at=date)
            db.add(receipt);db.commit()
            assert db.scalar(select(func.count(DraftCreationOperation.id)))==1
    finally:
        isolated.dispose()
        if admin:
            with admin.begin() as conn:conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
            admin.dispose()
