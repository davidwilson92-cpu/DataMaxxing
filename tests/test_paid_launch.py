"""Synthetic server/Apple responses. No live billing or physical-device evidence."""
import json
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from test_account_integrity import account
from test_apple_review_billing import DecodedApple, designate, review_environment
from test_stripe_billing import stripe
from nova import membership, billing, allowances, scheduler, publishing_workflow
from nova.db import SessionLocal, BillingAccount, User, Draft, ContentSeries, SeriesOccurrence, ScheduledPost, Publication, utcnow


def subscriber(monkeypatch, tier='basic'):
    client, uid, *_ = account()
    designate(monkeypatch, uid)
    apple = DecodedApple(monkeypatch)
    info = client.get('/api/native/account').json()['billing']
    tx, item = apple.purchase(info['account_token'])
    apple.payloads[tx]['productId'] = membership.PREFIX + tier + '.monthly'
    assert client.post('/api/native/subscription/transaction', json={'transaction': tx}).status_code == 200
    return client, uid, apple, tx, item


def test_scheduled_downgrade_does_not_change_current_entitlement_early(monkeypatch):
    client, uid, apple, tx, item = subscriber(monkeypatch, 'premium')
    renewal = apple.payloads[item.signedRenewalInfo]
    renewal.update(autoRenewProductId=membership.PREFIX+'basic.annual', renewalDate=apple.payloads[tx]['expiresDate'])
    info = client.post('/api/native/subscription/refresh', json={}).json()
    assert info['tier'] == 'premium' and info['next_product_id'].endswith('basic.annual')
    assert info['renewal_at'] == info['expires']
    # Effective renewal switches content access only when Apple reports the new transaction.
    apple.payloads[tx]['productId'] = membership.PREFIX+'basic.annual'
    info = client.post('/api/native/subscription/transaction', json={'transaction': tx}).json()
    assert info['tier'] == 'basic' and info['next_product_id'] is None


def test_cancel_renewal_keeps_access_and_blocks_repeat_purchase(monkeypatch):
    client, uid, apple, tx, item = subscriber(monkeypatch)
    apple.payloads[item.signedRenewalInfo]['autoRenewStatus'] = 0
    info = client.post('/api/native/subscription/refresh', json={}).json()
    assert info['active'] and not info['renewing']
    response = client.post('/api/native/subscription/prepare', json={'product_id':membership.PREFIX+'basic.monthly'})
    assert response.status_code == 409 and 'already' in response.text


@pytest.mark.parametrize('state,active,label', [(2,False,'expired'),(3,False,'billing_retry'),(4,True,'grace_period'),(5,False,'revoked')])
def test_renewal_failure_grace_and_revocation(monkeypatch,state,active,label):
    client, uid, apple, tx, item = subscriber(monkeypatch)
    item.status = state
    apple.payloads[item.signedRenewalInfo]['gracePeriodExpiresDate'] = (int(time.time())+1200)*1000
    info = client.post('/api/native/subscription/refresh', json={}).json()
    assert info['active'] is active
    assert info.get('billing_state',info['status']) == label


def test_pending_intent_survives_relaunch_and_blocks_duplicate_start(monkeypatch):
    client, uid, *_ = account(); designate(monkeypatch,uid); DecodedApple(monkeypatch)
    body={'product_id':membership.PREFIX+'basic.monthly'}
    prepared=client.post('/api/native/subscription/prepare',json=body)
    assert prepared.status_code == 200
    assert client.get('/api/native/account').json()['billing']['purchase_pending']
    assert client.post('/api/native/subscription/prepare',json=body).status_code == 409
    cancellation={'intent_revision':prepared.json()['intent_revision']}
    assert client.post('/api/native/subscription/cancel-intent',json=cancellation).status_code == 200
    assert client.post('/api/native/subscription/prepare',json=body).status_code == 200
    assert client.post('/api/native/subscription/cancel-intent',json=cancellation).status_code == 409
    assert client.get('/api/native/account').json()['billing']['purchase_pending']


def test_expired_subscription_can_restart_without_duplicate_delivery(monkeypatch):
    client, uid, apple, tx, item = subscriber(monkeypatch)
    item.status=2
    assert client.post('/api/native/subscription/prepare',json={'product_id':membership.PREFIX+'basic.annual'}).status_code == 200
    # A delayed expired delivery must not clear a newer, unresolved purchase intent.
    assert client.post('/api/native/subscription/transaction',json={'transaction':tx}).status_code == 200
    assert client.get('/api/native/account').json()['billing']['purchase_pending']
    item.status=1
    for _ in range(2):
        assert client.post('/api/native/subscription/transaction',json={'transaction':tx}).status_code == 200
    assert not client.get('/api/native/account').json()['billing']['purchase_pending']
    with SessionLocal() as db:
        assert len(list(db.scalars(select(BillingAccount).where(BillingAccount.user_id==uid)))) == 1


def test_web_subscription_and_open_checkout_block_apple(monkeypatch):
    client, uid, *_ = account(); DecodedApple(monkeypatch)
    monkeypatch.setattr(billing,'_sync',lambda db,row:None)
    with SessionLocal() as db:
        db.add(BillingAccount(key=f'{uid}:live',user_id=uid,mode='live',customer_id='cus_synthetic',status='active',period_end=int(time.time())+3600));db.commit()
    body={'product_id':membership.PREFIX+'basic.monthly'}
    assert client.post('/api/native/subscription/prepare',json=body).status_code == 409
    with SessionLocal() as db:
        row=db.get(BillingAccount,f'{uid}:live');row.status='none';row.checkout_session='cs_synthetic';db.commit()
    session = dict(id='cs_synthetic', mode='subscription', customer='cus_synthetic',
                   livemode=True, client_reference_id=str(uid))
    monkeypatch.setattr(billing,'fetch_checkout_session',lambda _: dict(session, status='open'))
    assert client.post('/api/native/subscription/prepare',json=body).status_code == 409
    monkeypatch.setattr(billing,'fetch_checkout_session',lambda _: dict(session, status='expired'))
    assert client.post('/api/native/subscription/prepare',json=body).status_code == 200


def test_pending_apple_purchase_blocks_web_checkout(stripe, monkeypatch):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT','Sandbox')
    client,uid,*_=account();DecodedApple(monkeypatch)
    assert client.post('/api/native/subscription/prepare',json={'product_id':membership.PREFIX+'basic.monthly'}).status_code==200
    with SessionLocal() as db:
        with pytest.raises(ValueError,match='Apple'):
            billing.create_checkout(db,db.get(User,uid),'http://testserver','monthly')
    assert not any(path=='/checkout/sessions' for _,path,*_ in stripe['requests'])


def test_additive_billing_migration_preserves_existing_rows():
    from sqlalchemy import create_engine, text, inspect
    from nova.migrations import run_migrations
    # A disposable old schema; no production data or deployment connection.
    engine=create_engine('sqlite://')
    tables=['nova_drafts','nova_media_assets','zova_deletion_requests','nova_social_connections',
            'nova_creator_preferences','zova_brand_voices','nova_oauth_states','zova_publish_reviews',
            'zova_publications','nova_scheduled_posts','nova_activity','zova_billing_accounts']
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE nova_users (id INTEGER PRIMARY KEY)'))
        for table in tables:connection.execute(text(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY)'))
        connection.execute(text('INSERT INTO zova_billing_accounts (id) VALUES (42)'))
    run_migrations(engine);run_migrations(engine)
    with engine.connect() as connection:
        assert connection.execute(text('SELECT id,purchase_pending,next_price_id FROM zova_billing_accounts')).one()==(42,False,None)


def test_basic_single_posts_work_but_direct_campaign_and_series_are_blocked(monkeypatch):
    client,uid,*_=subscriber(monkeypatch)
    draft=client.post('/api/drafts',json={})
    assert draft.status_code == 200
    from test_campaigns import brief
    from test_strategy_series import spec
    assert client.post('/api/campaigns',json=brief()).status_code == 402
    assert client.post('/api/series',json=spec(draft.json()['id'])).status_code == 402
    assert client.post('/api/series/preview',json=spec(draft.json()['id'])).status_code == 402
    assert 'Campaigns' in client.get('/subscribe').text


def connect_for_campaign(uid, platform, brand=0, status='connected'):
    from nova.db import SocialConnection
    with SessionLocal() as db:
        db.info.update(brand_id=brand, brand_user_id=uid)
        db.add(SocialConnection(user_id=uid, brand_id=brand, platform=platform, account_id=f'test-{brand}-{platform}-{status}',
                                encrypted_access_token='synthetic', metadata_json=json.dumps({'connection_health': status})))
        db.commit()


def test_paid_campaign_requires_each_connected_destination_on_this_brand(monkeypatch):
    from nova.db import Brand, SocialConnection
    from test_campaigns import brief
    client, uid, *_ = subscriber(monkeypatch, 'premium')
    assert client.post('/api/campaigns', json=brief()).status_code == 409
    assert 'Connect a social account for this brand' in client.get('/campaigns').text
    connect_for_campaign(uid, 'instagram')
    with SessionLocal() as db:
        b = Brand(user_id=uid, name='Other brand')
        db.add(b)
        db.commit()
        other_id = b.id
    connect_for_campaign(uid, 'x', brand=other_id)
    connect_for_campaign(uid, 'x', status='reconnect')
    assert client.post('/api/campaigns', json=brief()).status_code == 409
    connect_for_campaign(uid, 'x')
    saved = client.post('/api/campaigns', json=brief())
    assert saved.status_code == 200
    cid = saved.json()['id']
    with SessionLocal() as db:
        for row in db.scalars(select(SocialConnection).where(SocialConnection.user_id==uid)):
            row.active = False
        db.commit()
    assert client.get(f'/api/campaigns/{cid}').status_code == 200
    response = client.post(f'/api/ai/campaigns/{cid}/plan', json={'revision': saved.json()['revision'], 'feedback': ''})
    assert response.status_code == 409 and 'Connect' in response.json()['detail']


def test_downgrade_keeps_history_and_stops_already_scheduled_campaign(monkeypatch):
    client,uid,apple,tx,item=subscriber(monkeypatch,'premium')
    from test_campaigns import brief
    from test_strategy_series import source, spec
    connect_for_campaign(uid, 'instagram')
    connect_for_campaign(uid, 'x')
    campaign=client.post('/api/campaigns',json=brief()).json()
    did=source(client)
    sid=client.post('/api/series',json=spec(did)).json()['id']
    occurrence=client.get('/api/series').json()[0]['occurrences'][0]
    draft=client.post(f'/api/series/occurrences/{occurrence["id"]}/draft',json={}).json()['draft_id']
    with SessionLocal() as db:
        job=ScheduledPost(user_id=uid,draft_id=draft,platform='instagram',scheduled_at=utcnow()-timedelta(seconds=5),content_json='{"posts":["saved campaign"]}',media_asset_ids_json='[]',status='scheduled')
        db.add(job);db.commit();jid=job.id
    apple.payloads[tx]['productId']=membership.PREFIX+'basic.monthly'
    client.post('/api/native/subscription/transaction',json={'transaction':tx})
    assert client.get(f'/api/campaigns/{campaign["id"]}').status_code == 200
    assert client.get('/api/series').json()[0]['id']==sid
    calls=[];monkeypatch.setattr(scheduler,'publish_platform',lambda *a,**k:calls.append(k))
    scheduler.process_due()
    with SessionLocal() as db:
        job=db.get(ScheduledPost,jid)
        assert job.status=='failed' and 'Premium' in job.error
        assert db.get(Draft,draft) is not None
    assert not calls


def test_dispatch_rechecks_campaign_entitlement_before_provider_call(monkeypatch):
    _,uid,*_=subscriber(monkeypatch)
    with SessionLocal() as db:
        draft=Draft(user_id=uid);db.add(draft);db.flush()
        series=ContentSeries(user_id=uid,request_key='paid-launch-dispatch',spec_json='{}');db.add(series);db.flush()
        db.add(SeriesOccurrence(user_id=uid,series_id=series.id,draft_id=draft.id,position=0,due_at=utcnow()))
        from nova.db import SocialConnection
        connection=SocialConnection(user_id=uid,platform='instagram',account_id='synthetic',encrypted_access_token='synthetic')
        db.add(connection);db.flush()
        publication=Publication(user_id=uid,draft_id=draft.id,connection_id=connection.id,platform='instagram',status='queued',review_code='synthetic-review')
        db.add(publication);db.commit()
        calls=[]
        publishing_workflow.dispatch(db,publication,{'targets':{'instagram':{}}},publisher=lambda *a,**k:calls.append(k))
        assert publication.status=='failed' and 'Premium' in publication.result_json
        assert not calls
