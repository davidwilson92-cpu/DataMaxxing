"""Brand creation must be recoverable even after it consumes the last available slot."""
from uuid import uuid4
from sqlalchemy import select, func
from test_account_integrity import account
from nova.db import SessionLocal, Brand


def test_lost_creation_reply_replays_original_brand_after_allowance_is_full():
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    first = client.post(path, json={'name': 'Recovered studio'})
    assert first.status_code == 200, first.text
    # Ignore the first response as if it was lost after commit.
    second = client.post(path, json={'name': 'Recovered studio'})
    assert second.status_code == 200, second.text
    assert second.json() == first.json()
    result = second.json()
    assert result['status'] == 'created' and result['result_available']
    assert result['name'] == 'Recovered studio'
    assert client.get(path).json() == result
    assert client.post(f'/api/brand-creations/{uuid4()}', json={'name': 'Another'}).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 1


def test_cancel_before_delayed_creation_prevents_allocation():
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    cancelled = client.post(path + '/cancel')
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()['status'] == 'cancelled'
    assert client.post(path, json={'name': 'Delayed studio'}).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 0


def test_legacy_lost_reply_cannot_be_replayed_after_last_slot_is_consumed():
    client, uid, *_ = account()
    assert client.post('/brands', data={'name': 'Legacy studio'}, follow_redirects=False).status_code == 303
    assert client.post('/brands', data={'name': 'Legacy studio'}, follow_redirects=False).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 1


import pytest
from nova.db import BrandCreationOperation, User


def test_different_operations_compete_for_one_slot(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from nova import brand_creation
    client, uid, *_ = account(); barrier = Barrier(2); original = brand_creation.lock_account
    def synchronized(*args):
        barrier.wait(10); return original(*args)
    monkeypatch.setattr(brand_creation, 'lock_account', synchronized)
    paths = [f'/api/brand-creations/{uuid4()}' for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda path: client.post(path, json={'name': 'Last slot'}), paths))
    assert sorted(r.status_code for r in results) == [200, 409]
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 1
        assert db.scalar(select(func.count(BrandCreationOperation.id)).where(BrandCreationOperation.user_id == uid)) == 1


def test_signed_out_requests_and_malformed_operation_are_rejected():
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    assert client.post('/api/brand-creations/not-a-uuid', json={'name': 'Invalid'}).status_code == 422
    client.cookies.clear()
    assert client.get(path).status_code == 401
    assert client.post(path, json={'name': 'Unauthenticated'}).status_code == 401
    assert client.post(path + '/cancel').status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 0
        assert db.scalar(select(func.count(BrandCreationOperation.id)).where(BrandCreationOperation.user_id == uid)) == 0


def test_populated_upgrade_and_repeat_preparation_preserve_existing_data(tmp_path, monkeypatch):
    import os
    from sqlalchemy import create_engine, text, inspect
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import Session
    from nova.db import Base, Draft
    from nova.runtime import prepare_schema
    url = os.environ.get('ZOVA_TEST_POSTGRES'); admin = None
    if url:
        parsed = make_url(url)
        assert parsed.host in {'localhost', '127.0.0.1'} and parsed.database.startswith('zova_test_')
        schema = 'brand_recovery_' + uuid4().hex; admin = create_engine(url)
        with admin.begin() as conn: conn.execute(text(f'CREATE SCHEMA {schema}'))
        isolated = create_engine(url, connect_args={'options': f'-csearch_path={schema}'})
    else:
        isolated = create_engine('sqlite:///' + str(tmp_path / 'brand-upgrade.sqlite'))
    try:
        Base.metadata.create_all(isolated, tables=[t for t in Base.metadata.sorted_tables if t is not BrandCreationOperation.__table__])
        with Session(isolated) as db:
            user = User(email='brand-upgrade@example.test', password_hash='synthetic-retained', auth_version=7)
            db.add(user); db.flush(); uid = user.id
            brand = Brand(user_id=uid, name='Existing brand'); db.add(brand); db.flush(); bid = brand.id
            draft = Draft(user_id=uid, brand_id=bid, brief='Preserve existing work', revision=9)
            db.add(draft); db.commit(); did = draft.id
        with isolated.begin() as conn:
            conn.execute(text('ALTER TABLE zova_brands DROP COLUMN creation_identity'))
            conn.execute(text('ALTER TABLE zova_brands DROP COLUMN name_revision'))
            conn.execute(text('ALTER TABLE nova_users DROP COLUMN default_brand_name_revision'))
        monkeypatch.setenv('ZOVA_SCHEMA_MODE', 'verify')
        with pytest.raises(RuntimeError, match='incomplete'): prepare_schema(Base.metadata, isolated)
        assert not inspect(isolated).has_table('zova_brand_creation_operations')
        assert 'creation_identity' not in {c['name'] for c in inspect(isolated).get_columns('zova_brands')}
        monkeypatch.setenv('ZOVA_SCHEMA_MODE', 'initialize')
        prepare_schema(Base.metadata, isolated)
        with Session(isolated) as db: prepared_identity = db.get(Brand, bid).creation_identity
        prepare_schema(Base.metadata, isolated)
        monkeypatch.setenv('ZOVA_SCHEMA_MODE', 'verify'); prepare_schema(Base.metadata, isolated)
        with isolated.begin() as conn: conn.execute(text('UPDATE zova_brands SET creation_identity=NULL WHERE id=:id'), {'id': bid})
        with pytest.raises(RuntimeError, match='Brand identities are incomplete'): prepare_schema(Base.metadata, isolated)
        # Verify does not silently allocate a different identity or alter user data.
        with isolated.begin() as conn:
            assert conn.execute(text('SELECT creation_identity FROM zova_brands WHERE id=:id'), {'id': bid}).scalar() is None
            conn.execute(text('UPDATE zova_brands SET creation_identity=:identity WHERE id=:id'), {'id': bid, 'identity': prepared_identity})
        with Session(isolated) as db:
            assert (db.get(User, uid).auth_version, db.get(User, uid).password_hash) == (7, 'synthetic-retained')
            assert db.get(Brand, bid).name == 'Existing brand'
            # Rename preparation now assigns missing opaque identities to old brands.
            assert db.get(Brand, bid).creation_identity == prepared_identity and prepared_identity
            assert db.get(Brand, bid).name_revision == 0
            assert db.get(User, uid).default_brand_name_revision == 0
            assert (db.get(Draft, did).brief, db.get(Draft, did).revision, db.get(Draft, did).brand_id) == ('Preserve existing work', 9, bid)
            new = Brand(user_id=uid, name='New brand'); db.add(new); db.flush()
            assert new.creation_identity
            db.add(BrandCreationOperation(user_id=uid, operation_id=str(uuid4()), status='created', requested_name=new.name, result_brand_id=new.id, result_identity=new.creation_identity))
            db.commit()
            assert db.scalar(select(func.count(BrandCreationOperation.id))) == 1
    finally:
        isolated.dispose()
        if admin:
            with admin.begin() as conn: conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
            admin.dispose()


def created():
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    result = client.post(path, json={'name': 'Original brand'})
    assert result.status_code == 200, result.text
    return client, uid, path, result.json()


def test_account_scoping_changed_input_and_current_brand_do_not_change_receipt():
    client, uid, path, result = created(); stranger, other, *_ = account()
    assert stranger.get(path).status_code == 404
    foreign = stranger.post(path, json={'name': 'Other account'}).json()
    assert foreign['brand_id'] != result['brand_id']
    assert client.post(path, json={'name': 'Changed request'}).status_code == 409
    assert client.post(path, json={'name': '  Original brand  '}, headers={'X-Zova-Brand': str(result['brand_id'])}).json() == result
    assert client.post(path, json={'name': 'Original brand'}, headers={'X-Zova-Brand': str(foreign['brand_id'])}).status_code == 404
    assert client.post(f"/brands/{result['brand_id']}/name", data={'name': 'Renamed later'}, follow_redirects=False).status_code == 303
    assert client.get(path).json() == result
    assert client.post(path + '/cancel').json() == result
    with SessionLocal() as db:
        assert db.get(Brand, result['brand_id']).name == 'Renamed later'


@pytest.mark.parametrize('reuse', [False, True])
def test_missing_or_replaced_brand_is_never_recreated(reuse):
    from sqlalchemy import delete
    client, uid, path, result = created()
    with SessionLocal() as db:
        db.execute(delete(Brand).where(Brand.id == result['brand_id'])); db.commit()
        if reuse:
            db.add(Brand(id=result['brand_id'], user_id=uid, name='Replacement')); db.commit()
    outcome = client.get(path).json()
    assert outcome['brand_id'] is None and not outcome['result_available']
    assert outcome['creation_identity'] == result['creation_identity']
    assert client.post(path, json={'name': 'Original brand'}).status_code == 410
    assert client.post(path + '/cancel').json() == outcome
    if reuse:
        with SessionLocal() as db: assert db.get(Brand, result['brand_id']).name == 'Replacement'


@pytest.mark.parametrize('cancel', [False, True])
def test_concurrent_creation_and_cancellation_are_atomic(monkeypatch, cancel):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from nova import brand_creation
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    barrier = Barrier(2); original = brand_creation.lock_account
    def synchronized(*args):
        barrier.wait(10); return original(*args)
    monkeypatch.setattr(brand_creation, 'lock_account', synchronized)
    def send(i):
        return client.post(path + ('/cancel' if cancel and i else ''), json={'name': 'Concurrent brand'})
    with ThreadPoolExecutor(max_workers=2) as pool: results = list(pool.map(send, range(2)))
    assert all(r.status_code in (200, 409) for r in results)
    receipt = client.get(path).json()
    with SessionLocal() as db:
        assert db.scalar(select(func.count(BrandCreationOperation.id)).where(BrandCreationOperation.user_id == uid)) == 1
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == (1 if receipt['status'] == 'created' else 0)
    if not cancel: assert results[0].json() == results[1].json()


def test_receipt_failure_rolls_back_allocation_and_postcommit_loss_can_recover(monkeypatch):
    from sqlalchemy import event
    from nova import brand_creation
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    def failed(*args): raise RuntimeError('Synthetic receipt failure')
    event.listen(BrandCreationOperation, 'before_insert', failed)
    try: assert client.post(path, json={'name': 'Recovery brand'}).status_code == 500
    finally: event.remove(BrandCreationOperation, 'before_insert', failed)
    assert client.get(path).status_code == 404
    with SessionLocal() as db: assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 0
    original = brand_creation.outcome; monkeypatch.setattr(brand_creation, 'outcome', failed)
    assert client.post(path, json={'name': 'Recovery brand'}).status_code == 500
    monkeypatch.setattr(brand_creation, 'outcome', original)
    receipt = client.get(path).json()
    assert client.post(path, json={'name': 'Recovery brand'}).json() == receipt
    with SessionLocal() as db: assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 1


@pytest.mark.parametrize('cancel', [False, True])
def test_revoked_authority_cannot_allocate_or_cancel(monkeypatch, cancel):
    from sqlalchemy import update
    from nova import brand_creation
    client, uid, *_ = account(); original = brand_creation.lock_account
    def revoke(db, user_id, version):
        with SessionLocal() as other:
            other.execute(update(User).where(User.id == uid).values(auth_version=User.auth_version + 1)); other.commit()
        return original(db, user_id, version)
    monkeypatch.setattr(brand_creation, 'lock_account', revoke)
    response = client.post(f'/api/brand-creations/{uuid4()}' + ('/cancel' if cancel else ''), json={'name': 'Revoked'})
    assert response.status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 0
        assert db.scalar(select(func.count(BrandCreationOperation.id)).where(BrandCreationOperation.user_id == uid)) == 0


@pytest.mark.parametrize('body', [{}, {'name': 3}, {'name': True}, {'name': 'ok', 'user_id': 2}, {'name': ''}, {'name': ' '}, {'name': 'x' * 101}])
def test_invalid_input_cannot_consume_a_brand_slot(body):
    client, uid, *_ = account(); path = f'/api/brand-creations/{uuid4()}'
    assert client.post(path, json=body).status_code in (400, 422)
    assert client.get(path).status_code == 404
    with SessionLocal() as db: assert db.scalar(select(func.count(Brand.id)).where(Brand.user_id == uid)) == 0


def test_export_erasure_and_delayed_creation_preserve_account_lifecycle():
    from nova import data_lifecycle, brand_creation
    from fastapi import HTTPException
    client, uid, path, result = created()
    with SessionLocal() as db:
        user = db.get(User, uid); db.expunge(user)
        rows = data_lifecycle.export_account(db, uid)['zova_brand_creation_operations']
        assert len(rows) == 1 and rows[0]['operation_id'] == result['operation_id']
        data_lifecycle.erase_local_account(db, uid, 'SYNTHETIC-BRAND-CREATION-ERASURE', writes_paused=True)
    for call in [brand_creation.cancel, lambda db, user, op: brand_creation.create(db, user, op, 'Delayed')]:
        with SessionLocal() as db:
            with pytest.raises(HTTPException) as error: call(db, user, uuid4())
            assert error.value.status_code == 401
            assert not db.scalars(select(BrandCreationOperation).where(BrandCreationOperation.user_id == uid)).all()
