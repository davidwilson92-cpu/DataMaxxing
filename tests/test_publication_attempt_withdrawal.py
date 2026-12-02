"""Withdrawal revokes unused review authority; it never cancels or retries a delivery."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from sqlalchemy import select
from nova.db import SessionLocal,PublishReview,Publication,ScheduledPost
from test_reviewed_publication import prepared,review


@pytest.mark.parametrize('mode',['publish','schedule'])
def test_withdraw_unused_review_blocks_late_confirmation_and_is_idempotent(monkeypatch,mode):
    from nova.db import utcnow
    client,uid,_,body=prepared()
    if mode=='schedule':body['scheduled_local']=(utcnow()+timedelta(days=1)).isoformat()
    approved=review(client,body);calls=[]
    monkeypatch.setattr('nova.app.publish_platform',lambda *a,**k:calls.append(True) or {'post_id':'synthetic'})
    reply=client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']})
    assert reply.status_code==200,reply.text
    result=reply.json();assert result['state']=='withdrawn' and result['complete'] is True
    assert result['results']['x']['state']=='not_submitted'
    assert approved['review_token'] not in reply.text
    assert client.post('/api/'+mode,json=approved).status_code==409
    assert client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']}).json()==result
    assert client.post('/api/publication-outcomes/check',json={'review_token':approved['review_token']}).json()==result
    with SessionLocal() as db:
        assert db.get(PublishReview,approved['review_token']).status=='withdrawn'
        assert db.scalar(select(Publication).where(Publication.user_id==uid)) is None
        assert db.scalar(select(ScheduledPost).where(ScheduledPost.user_id==uid)) is None
    assert calls==[]


def test_submitted_review_cannot_be_withdrawn(monkeypatch):
    client,_,_,body=prepared();approved=review(client,body);calls=[]
    monkeypatch.setattr('nova.app.publish_platform',lambda *a,**k:calls.append(True) or {'post_id':'synthetic'})
    assert client.post('/api/publish',json=approved).status_code==200
    reply=client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']})
    assert reply.status_code==409
    assert calls==[True]
    with SessionLocal() as db:assert db.get(PublishReview,approved['review_token']).status=='submitted'


def test_concurrent_confirmation_and_withdrawal_have_one_winner(monkeypatch):
    client,_,_,body=prepared();approved=review(client,body);calls=[];gate=threading.Barrier(2)
    monkeypatch.setattr('nova.app.publish_platform',lambda *a,**k:calls.append(True) or {'post_id':'synthetic'})
    def send():gate.wait();return client.post('/api/publish',json=approved)
    def withdraw():gate.wait();return client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']})
    with ThreadPoolExecutor(2) as pool:
        sending=pool.submit(send);withdrawing=pool.submit(withdraw)
        sent,stopped=sending.result(timeout=15),withdrawing.result(timeout=15)
    assert (sent.status_code,stopped.status_code) in {(200,409),(409,200)}
    assert len(calls)==(1 if sent.status_code==200 else 0)


def test_foreign_owner_and_brand_cannot_withdraw():
    client,_,_,body=prepared();approved=review(client,body);other,_,_,_=prepared()
    assert other.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']}).status_code==404
    assert client.post('/api/publication-outcomes/withdraw',headers={'X-Zova-Brand':'999999'},json={'review_token':approved['review_token']}).status_code in {403,404}
    with SessionLocal() as db:assert db.get(PublishReview,approved['review_token']).status=='review'


def test_expired_unused_review_can_be_revoked_without_changing_snapshot():
    from nova.db import utcnow
    client,_,_,body=prepared();approved=review(client,body)
    assert client.get('/api/native/account').json()['capabilities']['publication_attempt_withdrawal']==1
    with SessionLocal() as db:
        row=db.get(PublishReview,approved['review_token']);snapshot=row.payload_json;row.expires_at=utcnow()-timedelta(minutes=1);db.commit()
    assert client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']}).status_code==200
    with SessionLocal() as db:assert db.get(PublishReview,approved['review_token']).payload_json==snapshot


@pytest.mark.parametrize('kind',['publication','schedule','malformed_schedule'])
def test_inconsistent_delivery_evidence_prevents_withdrawal(kind):
    from nova.db import SocialConnection,utcnow
    client,uid,_,body=prepared();approved=review(client,body)
    with SessionLocal() as db:
        conn=db.scalar(select(SocialConnection).where(SocialConnection.user_id==uid))
        if kind=='publication':
            db.add(Publication(user_id=uid,draft_id=body['draft_id'],platform='x',connection_id=conn.id,review_code=approved['review_token'],status='unknown'))
        else:
            db.add(ScheduledPost(user_id=uid,draft_id=body['draft_id'],platform='x',connection_id=conn.id,scheduled_at=utcnow()+timedelta(days=1),status='scheduled',
                content_json='broken' if kind=='malformed_schedule' else json.dumps({'review_code':approved['review_token']})))
        db.commit()
    assert client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']}).status_code==409
    with SessionLocal() as db:assert db.get(PublishReview,approved['review_token']).status=='review'


@pytest.mark.parametrize('payload',['{}','not-json'])
def test_legacy_or_unverifiable_review_cannot_be_withdrawn(payload):
    client,_,_,body=prepared();approved=review(client,body)
    with SessionLocal() as db:
        row=db.get(PublishReview,approved['review_token']);row.payload_json=payload;db.commit()
    assert client.post('/api/publication-outcomes/withdraw',json={'review_token':approved['review_token']}).status_code==409


def test_invalid_body_does_not_echo_confirmation_secret():
    client,_,_,_=prepared()
    response=client.post('/api/publication-outcomes/withdraw',json={'review_token':'private-synthetic-value','extra':'private-synthetic-value'})
    assert response.status_code==422 and 'private-synthetic-value' not in response.text


def test_withdrawn_review_with_conflicting_later_evidence_is_not_terminal():
    from nova.db import SocialConnection
    client,uid,_,body=prepared();approved=review(client,body);token={'review_token':approved['review_token']}
    assert client.post('/api/publication-outcomes/withdraw',json=token).status_code==200
    with SessionLocal() as db:
        conn=db.scalar(select(SocialConnection).where(SocialConnection.user_id==uid))
        db.add(Publication(user_id=uid,draft_id=body['draft_id'],platform='x',connection_id=conn.id,review_code=approved['review_token'],status='unknown'));db.commit()
    result=client.post('/api/publication-outcomes/check',json=token).json()
    assert result['state']=='unverifiable' and result['complete'] is False and result['results']=={}
    assert client.post('/api/publication-outcomes/withdraw',json=token).status_code==409
