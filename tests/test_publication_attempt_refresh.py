"""Owned exact-attempt refresh with synthetic provider receipts, never publication."""
import json
import secrets
import pytest
from datetime import timedelta
from sqlalchemy import select, update
from nova.db import SessionLocal, Draft, PublishReview, Publication, SocialConnection, utcnow
from nova.publication_outcomes import draft_stamp
from test_reviewed_publication import prepared


def pending(platform='tiktok'):
    client, uid, _, body=prepared((platform,));token=secrets.token_urlsafe(24)
    with SessionLocal() as db:
        draft=db.get(Draft,body['draft_id']);draft.status='pending'
        conn=db.scalar(select(SocialConnection).where(SocialConnection.user_id==uid))
        payload={'draft_created_at':draft_stamp(draft.created_at),'draft_revision':draft.revision,
            'platforms':[platform],'targets':{platform:{'connection_id':conn.id}},'media':[{'kind':'video'}]}
        db.add(PublishReview(code=token,user_id=uid,draft_id=draft.id,revision=draft.revision,
            payload_json=json.dumps(payload),status='submitted',expires_at=utcnow()+timedelta(minutes=15)))
        row=Publication(user_id=uid,draft_id=draft.id,platform=platform,connection_id=conn.id,review_code=token,
            status='pending' if platform=='tiktok' else 'unknown',result_json=json.dumps(
                {'post_id':'synthetic-receipt','privacy_level':'PUBLIC_TO_EVERYONE'} if platform=='tiktok' else {'container_id':'synthetic-container'}))
        db.add(row);db.commit();return client,uid,token,row.id


def test_explicit_refresh_updates_exact_receipt_and_returns_real_post_link(monkeypatch):
    client,_,token,_=pending();calls=[]
    assert client.get('/api/native/account').json()['capabilities']['publication_attempt_refresh']==1
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',lambda *a:calls.append(a[-1]) or {'status':'PUBLISH_COMPLETE','public_ids':['123456789']})
    stored=client.post('/api/publication-outcomes/check',json={'review_token':token})
    assert stored.status_code==200 and stored.json()['complete'] is False and calls==[]
    reply=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert reply.status_code==200,reply.text
    assert reply.json()['complete'] is True
    assert reply.json()['results']['tiktok']['url']=='https://www.tiktok.com/@demo/video/123456789'
    assert calls==['synthetic-receipt'] and token not in reply.text


def test_different_attempt_is_not_refreshed(monkeypatch):
    client,_,token,row_id=pending();calls=[]
    with SessionLocal() as db:
        row=db.get(Publication,row_id);row.review_code='other-attempt';db.commit()
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',lambda *a:calls.append(True) or {})
    reply=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert reply.status_code==200,reply.text
    assert reply.json()['complete'] is False and reply.json()['results']['tiktok']['state']=='different_attempt'
    assert calls==[]


def test_foreign_account_cannot_refresh_owned_attempt(monkeypatch):
    _,_,token,_=pending();other,_,_,_=prepared();calls=[]
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',lambda *a:calls.append(True) or {})
    assert other.post('/api/publication-outcomes/refresh',json={'review_token':token}).status_code==404
    assert calls==[]


def test_tiktok_reply_cannot_update_a_destination_changed_in_flight(monkeypatch):
    client,uid,token,row_id=pending()
    with SessionLocal() as db:
        original=db.get(SocialConnection,db.get(Publication,row_id).connection_id)
        replacement=SocialConnection(user_id=uid,platform='tiktok',account_id='synthetic-other',encrypted_access_token=original.encrypted_access_token)
        db.add(replacement);db.commit();connection_id=replacement.id
    def reply(*args):
        with SessionLocal() as other:
            other.execute(update(Publication).where(Publication.id==row_id).values(connection_id=connection_id));other.commit()
        return {'status':'PUBLISH_COMPLETE','public_ids':['123456789']}
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',reply)
    response=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert response.status_code==200
    assert response.json()['results']['tiktok']['state']=='destination_changed'
    with SessionLocal() as db:
        row=db.get(Publication,row_id)
        assert row.status=='pending'
        assert row.connection_id==connection_id


def test_inbox_stops_poll_hint_but_explicit_refresh_can_find_completion(monkeypatch):
    client,_,token,row_id=pending()
    with SessionLocal() as db:
        row=db.get(Publication,row_id);saved=json.loads(row.result_json);saved['delivered_to_inbox']=True
        row.result_json=json.dumps(saved);db.commit()
    stored=client.post('/api/publication-outcomes/check',json={'review_token':token}).json()['results']['tiktok']
    assert stored['refresh_needed'] is False and stored['refresh_available'] is True
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',lambda *a:{'status':'PUBLISH_COMPLETE','public_ids':['123456789']})
    reply=client.post('/api/publication-outcomes/refresh',json={'review_token':token}).json()
    assert reply['complete'] is True and reply['results']['tiktok']['refresh_needed'] is False
    assert 'delivered_to_inbox' not in reply['results']['tiktok']


def test_instagram_container_refresh_is_scoped_and_does_not_dispatch(monkeypatch):
    client,_,token,_=pending('instagram');calls=[]
    class Published:
        status_code=200
        def json(self):return {'status_code':'PUBLISHED'}
    monkeypatch.setattr('httpx.get',lambda *a,**k:calls.append(a[0]) or Published())
    reply=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert reply.status_code==200 and reply.json()['complete'] is True
    assert reply.json()['results']['instagram']['status']=='published' and len(calls)==1


def test_provider_failure_preserves_unknown_without_private_diagnostics(monkeypatch):
    client,_,token,row_id=pending()
    def failure(*a):raise RuntimeError('synthetic-private-provider-diagnostic')
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',failure)
    reply=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert reply.status_code==200 and reply.json()['complete'] is False
    assert 'synthetic-private' not in reply.text
    with SessionLocal() as db:assert db.get(Publication,row_id).status=='pending'


@pytest.mark.parametrize('url', ['https://evil.test/post','https://www.tiktok.com.evil.test/@demo/video/123',
    'https://secret@www.tiktok.com/@demo/video/123','https://www.tiktok.com/@demo/video/123?token=secret',
    'javascript:alert(1)','https://www.tiktok.com/redirect','https://www.tiktok.com/@demo/video/123#secret',
    'https://www.tiktok.com:8080/@demo/video/123','https://www.tiktok.com/@demo/video/123\n'])
def test_untrusted_post_links_are_not_projected(url):
    client,_,token,row_id=pending()
    with SessionLocal() as db:
        row=db.get(Publication,row_id);row.status='published';row.result_json=json.dumps({'url':url});db.commit()
    response=client.post('/api/publication-outcomes/check',json={'review_token':token})
    assert response.status_code==200 and 'url' not in response.json()['results']['tiktok']


@pytest.mark.parametrize('platform,url', [('x','https://x.com/demo/status/123'),('facebook','https://www.facebook.com/123/posts/456'),
    ('instagram','https://www.instagram.com/reel/AbC_12-/'),('tiktok','https://www.tiktok.com/@demo/video/123')])
def test_known_direct_post_links_are_preserved(platform,url):
    from nova.publication_outcomes import post_url
    assert post_url(platform,url)==url


def test_wrong_brand_legacy_or_unsubmitted_review_never_calls_provider(monkeypatch):
    from nova.db import Brand
    client,uid,token,_=pending();calls=[]
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',lambda *a:calls.append(True) or {})
    with SessionLocal() as db:
        brand=Brand(user_id=uid,name='Synthetic other brand');db.add(brand);db.commit();brand_id=brand.id
    assert client.post('/api/publication-outcomes/refresh',headers={'X-Zova-Brand':str(brand_id)},json={'review_token':token}).status_code==404
    with SessionLocal() as db:row=db.get(PublishReview,token);row.status='review';db.commit()
    response=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert response.status_code==200 and response.json()['state']=='unsubmitted' and calls==[]
    with SessionLocal() as db:
        row=db.get(PublishReview,token);row.status='submitted';payload=json.loads(row.payload_json);payload.pop('draft_created_at')
        row.payload_json=json.dumps(payload);db.commit()
    response=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert response.status_code==200 and response.json()['state']=='legacy_review' and calls==[]


def test_malformed_refresh_body_is_not_echoed():
    client,_,_,_=pending()
    response=client.post('/api/publication-outcomes/refresh',json={'review_token':'synthetic private secret'})
    assert response.status_code==422 and 'synthetic private secret' not in response.text


def test_late_provider_reply_cannot_refresh_a_replaced_attempt(monkeypatch):
    client,_,token,row_id=pending()
    def reply(*args):
        with SessionLocal() as other:
            other.execute(update(Publication).where(Publication.id==row_id).values(
                review_code='replacement-attempt',result_json=json.dumps({'post_id':'replacement-receipt'})))
            other.commit()
        return {'status':'PUBLISH_COMPLETE','public_ids':['123456789']}
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',reply)
    response=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert response.status_code==200 and response.json()['complete'] is False
    assert response.json()['results']['tiktok']['state']=='different_attempt'
    with SessionLocal() as db:
        row=db.get(Publication,row_id);assert row.status=='pending'
        assert json.loads(row.result_json)=={'post_id':'replacement-receipt'}


def test_public_completion_without_link_remains_pollable_without_invented_url(monkeypatch):
    client,_,token,_=pending()
    monkeypatch.setattr('nova.tiktok_status.resolve_tiktok_post',lambda *a:{'status':'PUBLISH_COMPLETE','public_ids':[]})
    response=client.post('/api/publication-outcomes/refresh',json={'review_token':token})
    assert response.status_code==200 and response.json()['complete'] is True
    row=response.json()['results']['tiktok']
    assert row['status']=='published' and row['refresh_needed'] is True and 'url' not in row
