"""Owned durable outcomes prevent replay after a lost generation acknowledgement."""
from uuid import uuid4
import pytest
from test_generation_expected_revision import prepared


def test_completed_operation_can_be_recovered_without_repeating_generation(monkeypatch):
    import nova.app as module
    client, draft, body = prepared()
    operation = str(uuid4())
    calls = []
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        calls.append(kw) or {'instagram': {'posts': ['Recover this synthetic result']}})
    path = f'/api/ai/generations/{operation}'
    first = client.post(path, json=body)
    assert first.status_code == 200, first.text
    assert first.json()['status'] == 'completed'
    result = client.get(f'/api/generations/{operation}')
    assert result.status_code == 200, result.text
    assert result.json() == first.json()
    assert result.json()['draft_id'] == draft['id']
    assert result.json()['revision'] == draft['revision'] + 1
    assert result.json()['result_created_at'] == client.get(f"/api/drafts/{draft['id']}").json()['created_at']
    assert client.post(path, json=body).json() == first.json()
    assert len(calls) == 1


@pytest.mark.parametrize('fork', [False, True])
def test_concurrent_duplicate_and_cancel_fence_late_provider_result(monkeypatch, fork):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import nova.app as module
    client, draft, body = prepared()
    if fork:
        body['source_draft_id'] = body.pop('draft_id')
        body['source_revision'] = body.pop('expected_revision')
    operation = str(uuid4()); path = f'/api/ai/generations/{operation}'
    started, release = threading.Event(), threading.Event(); calls = []
    def provider(**kwargs):
        calls.append(1); started.set()
        assert release.wait(15), 'Fixture release timed out'
        return {'instagram': {'posts': ['Must never be committed']}}
    monkeypatch.setattr(module.ai, 'generate_variants', provider)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, path, json=body)
        try:
            assert started.wait(5)
            duplicate = client.post(path, json=body)
            assert duplicate.status_code == 202, duplicate.text
            assert duplicate.json()['status'] == 'pending'
            assert client.post(f'/api/generations/{operation}/cancel').json()['status'] == 'cancelled'
        finally: release.set()
        assert future.result(timeout=10).status_code == 409
    assert len(calls) == 1
    assert client.get(f"/api/drafts/{draft['id']}").json() == draft
    assert client.get(f'/api/generations/{operation}').json()['status'] == 'cancelled'
    assert client.post(path, json=body).status_code == 409
    assert len(calls) == 1


def successful(monkeypatch, fork=False):
    import nova.app as module
    client, draft, body = prepared()
    if fork:
        body['source_draft_id'] = body.pop('draft_id')
        body['source_revision'] = body.pop('expected_revision')
    operation = str(uuid4()); calls=[]
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        calls.append(1) or {'instagram': {'posts': ['Synthetic recovery result']}})
    reply=client.post(f'/api/ai/generations/{operation}',json=body)
    assert reply.status_code==200,reply.text
    return client,draft,body,operation,calls,reply.json()


@pytest.mark.parametrize('change', ['brief', 'revision'])
def test_operation_id_cannot_be_reused_for_changed_input(monkeypatch, change):
    client,_,body,operation,calls,_=successful(monkeypatch)
    body['brief' if change=='brief' else 'expected_revision']='Changed input' if change=='brief' else body['expected_revision']+1
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==409
    assert len(calls)==1


def test_fork_result_is_recoverable_without_creating_another_draft(monkeypatch):
    client,source,body,operation,calls,result=successful(monkeypatch,True)
    assert result['draft_id']!=source['id']
    assert client.get(f'/api/generations/{operation}').json()==result
    assert client.post(f'/api/ai/generations/{operation}',json=body).json()==result
    assert len(calls)==1
    assert client.get(f"/api/drafts/{source['id']}").json()['workspace']['pending_message']==''


def test_cancellation_before_request_arrives_is_a_durable_tombstone(monkeypatch):
    import nova.app as module
    client,draft,body=prepared();operation=str(uuid4())
    monkeypatch.setattr(module.ai,'generate_variants',lambda **kw:pytest.fail('Cancelled request reached AI'))
    assert client.post(f'/api/generations/{operation}/cancel').json()['status']=='cancelled'
    reply=client.post(f'/api/ai/generations/{operation}',json=body)
    assert reply.status_code==409 and reply.json()['status']=='cancelled'
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft


def test_receipt_and_draft_roll_back_together(monkeypatch):
    from fastapi import HTTPException
    import nova.app as module
    from nova import generation_recovery
    client,draft,body=prepared();operation=str(uuid4())
    monkeypatch.setattr(module.ai,'generate_variants',lambda **kw:{'instagram':{'posts':['Uncommitted copy']}})
    def fail_commit(*args):raise HTTPException(409,'Synthetic receipt failure')
    monkeypatch.setattr(generation_recovery,'complete',fail_commit)
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft
    assert client.get(f'/api/generations/{operation}').json()['status']=='failed'
    assert client.post(f'/api/ai/generations/{operation}',json=body).json()['status']=='failed'


def test_failure_after_commit_does_not_destroy_recorded_result(monkeypatch):
    import nova.app as module
    client,_,body=prepared();operation=str(uuid4());calls=[]
    monkeypatch.setattr(module.ai,'generate_variants',lambda **kw:calls.append(1) or {'instagram':{'posts':['Committed copy']}})
    def lost_reply(*args):raise RuntimeError('Synthetic postcommit response loss')
    monkeypatch.setattr(module.readiness,'event',lost_reply)
    # Request diagnostics deliberately converts unhandled errors to a safe500.
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==500
    result=client.get(f'/api/generations/{operation}').json()
    assert result['status']=='completed' and result['result_available']
    assert client.post(f'/api/ai/generations/{operation}',json=body).json()==result
    assert len(calls)==1
    from sqlalchemy import select
    from nova.db import SessionLocal,Draft,UsageEntry
    with SessionLocal() as db:
        uid=db.get(Draft,result['draft_id']).user_id
        usage=db.scalars(select(UsageEntry).where(UsageEntry.user_id==uid,UsageEntry.kind=='ai')).all()
        assert len(usage)==1 and usage[0].state=='used'


def test_deleted_result_cannot_be_recreated_by_replay(monkeypatch):
    client,_,body,operation,calls,result=successful(monkeypatch)
    original_identity = result["result_created_at"]
    assert client.delete(f"/api/drafts/{result['draft_id']}").status_code==204
    result=client.get(f'/api/generations/{operation}').json()
    assert result['status']=='completed' and not result['result_available'] and result['draft_id'] is None
    assert result['result_created_at'] == original_identity
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==410
    assert len(calls)==1


def test_operations_do_not_cross_account_or_brand_boundaries(monkeypatch):
    from test_account_integrity import account
    client,_,body,operation,calls,result=successful(monkeypatch)
    stranger,*_=account()
    assert stranger.get(f'/api/generations/{operation}').status_code==404
    assert stranger.post(f'/api/ai/generations/{operation}',json=body).status_code==404
    assert stranger.post(f'/api/generations/{operation}/cancel').json()['status']=='cancelled'
    assert client.get(f'/api/generations/{operation}').json()==result
    assert client.post('/brands',data={'name':'Separate brand'},follow_redirects=False).status_code==303
    assert client.get(f'/api/generations/{operation}').status_code==404
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==404
    assert client.post(f'/api/generations/{operation}/cancel').json()['status']=='cancelled'
    assert client.get(f'/api/generations/{operation}',headers={'X-Zova-Brand':'0'}).json()==result
    assert len(calls)==1


def test_export_and_erasure_include_operations_without_content_fingerprint(monkeypatch):
    from sqlalchemy import select
    from nova.db import SessionLocal,GenerationOperation
    from nova import data_lifecycle
    _,_,_,operation,_,_=successful(monkeypatch)
    with SessionLocal() as db:
        row=db.scalar(select(GenerationOperation).where(GenerationOperation.operation_id==operation));uid=row.user_id
        exported=data_lifecycle.export_account(db,uid)['zova_generation_operations']
        assert exported[0]['operation_id']==operation and 'request_hash' not in exported[0]
        data_lifecycle.erase_local_account(db,uid,'SYNTHETIC-GENERATION-ERASURE',writes_paused=True)
        assert not db.scalars(select(GenerationOperation).where(GenerationOperation.user_id==uid)).all()


def test_simultaneous_first_requests_claim_only_one_provider_action(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import nova.app as module
    from nova import generation_recovery
    from nova.db import SessionLocal,Draft,UsageEntry
    from sqlalchemy import select
    client,draft,body=prepared();operation=str(uuid4());calls=[]
    barrier=threading.Barrier(2);original=generation_recovery.find;seen=threading.local()
    def synchronized_find(db,uid,op):
        row=original(db,uid,op)
        if str(op)==operation and row is None and not getattr(seen,'waited',False):
            seen.waited=True;barrier.wait(5)
        return row
    monkeypatch.setattr(generation_recovery,'find',synchronized_find)
    monkeypatch.setattr(module.ai,'generate_variants',lambda **kw:calls.append(1) or {'instagram':{'posts':['One provider result']}})
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(client.post,f'/api/ai/generations/{operation}',json=body) for _ in range(2)]
        replies=[future.result(timeout=15) for future in futures]
    assert all(reply.status_code in {200,202} for reply in replies),[reply.text for reply in replies]
    assert len(calls)==1
    assert client.get(f'/api/generations/{operation}').json()['status']=='completed'
    with SessionLocal() as db:
        uid=db.get(Draft,draft['id']).user_id
        rows=db.scalars(select(UsageEntry).where(UsageEntry.user_id==uid,UsageEntry.kind=='ai')).all()
        assert len(rows)==1 and rows[0].state=='used'


def test_cancel_after_completion_returns_the_result_without_deleting_it(monkeypatch):
    client,_,_,operation,calls,result=successful(monkeypatch)
    assert client.post(f'/api/generations/{operation}/cancel').json()==result
    assert client.get(f"/api/drafts/{result['draft_id']}").status_code==200
    assert len(calls)==1


def test_reused_draft_id_does_not_become_the_recorded_result(monkeypatch):
    from nova.db import SessionLocal,Draft,utcnow
    from sqlalchemy import delete
    client,_,body,operation,calls,result=successful(monkeypatch)
    with SessionLocal() as db:
        old=db.get(Draft,result['draft_id']);uid=old.user_id
        db.execute(delete(Draft).where(Draft.id==old.id));db.commit()
        db.add(Draft(id=result['draft_id'],user_id=uid,brief='Different draft',created_at=utcnow()));db.commit()
    receipt=client.get(f'/api/generations/{operation}').json()
    assert receipt['status']=='completed' and not receipt['result_available'] and receipt['draft_id'] is None
    assert receipt['result_created_at'] == result['result_created_at']
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==410
    assert client.get(f"/api/drafts/{result['draft_id']}").json()['brief']=='Different draft'
    assert len(calls)==1


def test_recorded_result_is_readable_after_ai_permission_is_withdrawn(monkeypatch):
    client,_,body,operation,calls,result=successful(monkeypatch)
    monkeypatch.setenv('ZOVA_AI_CONSENT_REQUIRED','true')
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==403
    assert client.get(f'/api/generations/{operation}').json()==result
    assert client.post(f'/api/generations/{operation}/cancel').json()==result
    assert len(calls)==1


@pytest.mark.parametrize('field,value',[('draft_id',0),('draft_id',True),('expected_revision',True),('source_draft_id',True),('source_revision',1.5),('draft_id',2**63),('source_draft_id',2**63),('expected_revision',2**63),('source_revision',2**63)])
def test_recoverable_generation_rejects_invalid_target_types_before_provider(monkeypatch,field,value):
    import nova.app as module
    client,draft,body=prepared()
    if field.startswith('source_'):
        body['source_draft_id']=body.pop('draft_id');body['source_revision']=body.pop('expected_revision')
    body[field]=value
    monkeypatch.setattr(module.ai,'generate_variants',lambda **kw:pytest.fail('Invalid request reached AI'))
    operation=str(uuid4())
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==422
    assert client.get(f'/api/generations/{operation}').status_code==404
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft


@pytest.mark.parametrize('fork',[False,True])
def test_replaced_input_identity_cannot_receive_a_late_result(monkeypatch,fork):
    from sqlalchemy import delete
    from nova.db import SessionLocal,Draft,utcnow
    import nova.app as module
    client,draft,body=prepared();operation=str(uuid4())
    if fork:
        body['source_draft_id']=body.pop('draft_id');body['source_revision']=body.pop('expected_revision')
    def provider(**kwargs):
        with SessionLocal() as db:
            uid=db.get(Draft,draft['id']).user_id
            db.execute(delete(Draft).where(Draft.id==draft['id']));db.commit()
            db.add(Draft(id=draft['id'],user_id=uid,revision=draft['revision'],brief='Replacement identity',created_at=utcnow()));db.commit()
        return {'instagram':{'posts':['Do not overwrite the replacement']}}
    monkeypatch.setattr(module.ai,'generate_variants',provider)
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==409
    current=client.get(f"/api/drafts/{draft['id']}").json()
    assert current['brief']=='Replacement identity' and not current['variants']
    assert client.get(f'/api/generations/{operation}').json()['status']=='failed'


def test_account_erasure_fences_provider_result_already_in_flight(monkeypatch):
    from sqlalchemy import select
    from nova.db import SessionLocal,Draft,GenerationOperation,User
    from nova import data_lifecycle
    import nova.app as module
    client,draft,body=prepared();operation=str(uuid4());owners=[]
    def provider(**kwargs):
        with SessionLocal() as db:
            uid=db.get(Draft,draft['id']).user_id;owners.append(uid)
            data_lifecycle.erase_local_account(db,uid,'SYNTHETIC-INFLIGHT-ERASURE',writes_paused=True)
        return {'instagram':{'posts':['Never restore erased content']}}
    monkeypatch.setattr(module.ai,'generate_variants',provider)
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==409
    with SessionLocal() as db:
        assert not db.get(User,owners[0]).active
        current=db.get(Draft,draft['id']);assert current.brief=='' and current.variants_json=='{}'
        assert not db.scalars(select(GenerationOperation).where(GenerationOperation.user_id==owners[0])).all()


@pytest.mark.parametrize('revocation',['password','deletion'])
def test_account_revocation_fences_late_generation_commit(monkeypatch,revocation):
    from sqlalchemy import select
    from nova.db import SessionLocal,Draft,GenerationOperation,User
    from nova.account_deletion import initiate
    import nova.app as module
    client,draft,body=prepared();operation=str(uuid4())
    def provider(**kwargs):
        with SessionLocal() as db:
            uid=db.get(Draft,draft['id']).user_id
            if revocation=='deletion':initiate(db,uid,'old-password-123')
            else:
                db.get(User,uid).auth_version+=1;db.commit()
        return {'instagram':{'posts':['Do not save after revocation']}}
    monkeypatch.setattr(module.ai,'generate_variants',provider)
    assert client.post(f'/api/ai/generations/{operation}',json=body).status_code==401
    with SessionLocal() as db:
        row=db.get(Draft,draft['id']);assert row.brief==draft['brief'] and row.revision==draft['revision']
        receipt=db.scalar(select(GenerationOperation).where(GenerationOperation.operation_id==operation))
        assert receipt.status==('cancelled' if revocation=='deletion' else 'failed')
        assert receipt.result_draft_id is None


def test_delayed_cancel_cannot_recreate_ledger_after_account_erasure(monkeypatch):
    from fastapi import HTTPException
    from sqlalchemy import select
    from nova.db import SessionLocal,Draft,GenerationOperation
    from nova import data_lifecycle,generation_recovery
    _,draft,_,_,_,_=successful(monkeypatch)
    with SessionLocal() as db:
        uid=db.get(Draft,draft['id']).user_id
        data_lifecycle.erase_local_account(db,uid,'SYNTHETIC-LATE-CANCEL-ERASURE',writes_paused=True)
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as error:generation_recovery.cancel(db,uid,uuid4(),0)
        assert error.value.status_code==401
        assert not db.scalars(select(GenerationOperation).where(GenerationOperation.user_id==uid)).all()
