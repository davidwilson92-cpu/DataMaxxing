"""Measured launch follow-up: disposable users/data; no external provider calls."""
import json
import os
import statistics
import time
from pathlib import Path

from sqlalchemy import event
from nova.db import Draft, SessionLocal, engine
from nova.work_summary import work_summary
from test_account_integrity import account


def test_schedule_summary_query_budget_and_measurement():
    _, uid, *_ = account()
    with SessionLocal() as db:
        db.add_all(Draft(user_id=uid, title=f'Synthetic post {i}') for i in range(500))
        db.commit()
    queries = []
    def observe(conn, cursor, statement, *args):
        queries.append(statement)
        # Controlled per-query latency, not a claim about a live database.
        time.sleep(.005)
    samples = []
    event.listen(engine, 'before_cursor_execute', observe)
    try:
        with SessionLocal() as db:
            for _ in range(20):
                start = time.perf_counter()
                result = work_summary(db, uid)
                samples.append((time.perf_counter()-start)*1000)
                assert result['drafts'] == 500 and result['scheduled'] == 0
    finally:
        event.remove(engine, 'before_cursor_execute', observe)
    report = {'samples': samples, 'n': len(samples), 'median_ms': statistics.median(samples),
              'p95_ms': sorted(samples)[18], 'queries_per_read': len(queries)/20,
              'conditions': 'SQLite, 500 owned drafts, 5ms injected per SQL round trip; synthetic'}
    print('PERFORMANCE_SUMMARY ' + json.dumps(report))
    if os.environ.get('ZOVA_PERFORMANCE_REPORT'):
        Path(os.environ['ZOVA_PERFORMANCE_REPORT']).write_text(json.dumps(report, indent=2))
    assert result == {'drafts':500,'scheduled':0,'overdue':0,'unconfirmed':0,'needs_review':0}
    assert len(queries) == 20


def test_provider_reads_overlap_with_same_results_and_live_grant_checks(monkeypatch):
    import httpx
    from nova import social, read_cache
    from nova.db import SocialConnection, utcnow
    from nova.security import encrypt
    _, uid, *_ = account()
    with SessionLocal() as db:
        db.add(SocialConnection(user_id=uid, platform='instagram', account_id='synthetic',
               username='synthetic', encrypted_access_token=encrypt('not-a-real-token'),
               metadata_json='{"auth_provider":"instagram_login"}'))
        db.commit()
    def provider(url, **kwargs):
        time.sleep(.12)
        payload = {'data':[{'id':'sample','caption':'Synthetic sample','timestamp':utcnow().isoformat(),'like_count':7}]} if url.endswith('/media') else {'followers_count':31}
        return httpx.Response(200, json=payload)
    monkeypatch.setattr(social.httpx, 'get', provider)
    before, after = [], []
    with SessionLocal() as db:
        for _ in range(10):
            read_cache.clear(); start = time.perf_counter()
            accounts = social.analytics_for_user(db, uid, True, True)
            feed = social.recent_posts_for_user(db, uid, limit=30, refresh=True)
            before.append((time.perf_counter()-start)*1000)
            read_cache.clear(); start = time.perf_counter()
            next_accounts, next_feed = social.performance_for_user(db, uid, refresh=True)
            after.append((time.perf_counter()-start)*1000)
            assert next_accounts['instagram'] == accounts['instagram']
            assert next_feed['posts'][0]['likes'] == feed['posts'][0]['likes'] == 7
        # A cached result cannot survive a disconnected grant.
        row = db.query(SocialConnection).filter_by(user_id=uid).one()
        row.active = False; db.commit()
        result = social.performance_for_user(db, uid)
        assert result[0]['instagram']['connected'] is False and result[1]['posts'] == []
    report = {'conditions':'Synthetic Instagram responses delayed120ms, SQLite; no live provider',
              'n':10,'before_ms':before,'after_ms':after,
              'before_median_ms':statistics.median(before),'after_median_ms':statistics.median(after)}
    print('PERFORMANCE_PROVIDERS ' + json.dumps(report))
    if os.environ.get('ZOVA_PERFORMANCE_REPORT'):
        Path(os.environ['ZOVA_PERFORMANCE_REPORT']).with_name('providers-after.json').write_text(json.dumps(report,indent=2))
    assert statistics.median(after) < statistics.median(before)*.75


def test_campaign_history_is_paginated_without_losing_or_leaking_saved_work():
    from nova.db import Campaign, Brand
    client, uid, *_ = account()
    other, foreign, *_ = account()
    payload = json.dumps({'name':'Synthetic campaign','posts':[{'caption':'Synthetic caption '*50} for _ in range(10)]})
    with SessionLocal() as db:
        db.add_all(Campaign(user_id=uid, payload_json=payload) for _ in range(125))
        brand = Brand(user_id=uid, name='Other brand'); db.add(brand); db.flush(); bid=brand.id
        db.add(Campaign(user_id=uid, brand_id=bid, payload_json=payload))
        db.add(Campaign(user_id=foreign, payload_json=payload)); db.commit()
    full = client.get('/api/campaigns')
    first = client.get('/api/campaigns?limit=20')
    assert full.status_code == first.status_code == 200
    assert len(full.json()) == 125 and len(first.json()) == 20
    assert len(first.content) < len(full.content)*.2
    seen = [row['id'] for row in first.json()]
    with SessionLocal() as db:
        new = Campaign(user_id=uid, payload_json=payload); db.add(new); db.commit(); new_id=new.id
    while True:
        page = client.get(f'/api/campaigns?limit=20&before={seen[-1]}').json()
        if not page: break
        seen.extend(row['id'] for row in page)
    assert seen == [row['id'] for row in full.json()] and new_id not in seen
    assert len(client.get('/api/campaigns?limit=20',headers={'X-Zova-Brand':str(bid)}).json()) == 1
    assert len(other.get('/api/campaigns?limit=20').json()) == 1
    assert client.get('/api/campaigns?limit=101').status_code == 422
    report = {'campaigns':125,'first_page':20,'full_bytes':len(full.content),'page_bytes':len(first.content)}
    print('PERFORMANCE_CAMPAIGNS '+json.dumps(report))
    if os.environ.get('ZOVA_PERFORMANCE_REPORT'):
        Path(os.environ['ZOVA_PERFORMANCE_REPORT']).with_name('campaign-payload.json').write_text(json.dumps(report,indent=2))
