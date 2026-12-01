"""Checked renames must preserve the exact workspace and name version reviewed."""
import pytest
from sqlalchemy import select
from test_account_integrity import account
from nova.db import SessionLocal, Brand, User


def workspace(extra):
    client, uid, *_ = account()
    if extra:
        with SessionLocal() as db:
            row = Brand(user_id=uid, name='Original brand'); db.add(row); db.commit(); bid = row.id
    else:
        bid = 0
    return client, uid, bid


@pytest.mark.parametrize('extra', [False, True])
def test_checked_rename_rejects_a_stale_review_after_a_legacy_client_changes_name(extra):
    client, uid, bid = workspace(extra)
    path = f'/api/brands/{bid}/name'
    reviewed = client.get(path)
    assert reviewed.status_code == 200, reviewed.text
    snapshot = reviewed.json()
    assert client.post(f'/brands/{bid}/name', data={'name': 'Newer name'}, follow_redirects=False).status_code == 303
    response = client.post(path + '/checked', json={'name': 'Stale overwrite', 'revision': snapshot['revision'], 'creation_identity': snapshot['creation_identity']})
    assert response.status_code == 409, response.text
    assert client.get(path).json()['name'] == 'Newer name'


def test_legacy_name_only_client_retains_last_writer_wins_limitation():
    client, uid, bid = workspace(False)
    assert client.post('/brands/0/name', data={'name': 'Newer name'}, follow_redirects=False).status_code == 303
    assert client.post('/brands/0/name', data={'name': 'Old screen overwrite'}, follow_redirects=False).status_code == 303
    with SessionLocal() as db: assert db.get(User, uid).default_brand_name == 'Old screen overwrite'


def payload(snapshot, name='Reviewed name'):
    return {'name': name, 'revision': snapshot['revision'], 'creation_identity': snapshot['creation_identity']}


@pytest.mark.parametrize('extra', [False, True])
def test_checked_name_receipt_and_native_projection_preserve_other_workspace_data(extra):
    from nova.db import Draft
    client, uid, bid = workspace(extra); path = f'/api/brands/{bid}/name'
    headers = {'X-Zova-Brand': str(bid)}
    draft = client.post('/api/drafts', headers=headers, json={}).json()
    before = client.get(path).json()
    assert before['revision'] == 0
    name = '\U0001f600' * 100
    result = client.post(path + '/checked', json=payload(before, '  ' + name + '  '))
    assert result.status_code == 200, result.text
    assert result.json() == {**before, 'name': name, 'revision': 1, 'saved': True}
    current = client.get(path).json()
    assert current == {**before, 'name': name, 'revision': 1}
    native = client.get('/api/native/account', headers=headers).json()
    assert native['capabilities']['brand_identity_rename'] == 1
    assert all(native['brand'][key] == value for key, value in current.items())
    assert any(choice['id'] == bid and choice['name'] == name for choice in native['brand']['choices'])
    # A lost acknowledgement cannot silently become another update with the old review.
    assert client.post(path + '/checked', json=payload(before, name)).status_code == 409
    with SessionLocal() as db:
        assert db.get(User, uid).display_name == 'Original'
        assert db.get(Draft, draft['id']).brand_id == bid
        assert db.get(Draft, draft['id']).revision == draft['revision']


@pytest.mark.parametrize('extra', [False, True])
def test_name_returning_to_original_does_not_make_an_old_review_current(extra):
    client, uid, bid = workspace(extra); path = f'/api/brands/{bid}/name'; before = client.get(path).json()
    for name in ['Intermediate name', before['name']]:
        assert client.post(f'/brands/{bid}/name', data={'name': name}, follow_redirects=False).status_code == 303
    assert client.get(path).json()['revision'] == 2
    assert client.post(path + '/checked', json=payload(before)).status_code == 409


@pytest.mark.parametrize('extra', [False, True])
def test_concurrent_reviewed_renames_allow_only_one_writer(monkeypatch, extra):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from nova import brand_names
    client, uid, bid = workspace(extra); path = f'/api/brands/{bid}/name'; before = client.get(path).json()
    barrier = Barrier(2); original = brand_names.lock_account
    def synchronized(*args):
        barrier.wait(10); return original(*args)
    monkeypatch.setattr(brand_names, 'lock_account', synchronized)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda name: client.post(path + '/checked', json=payload(before, name)), ['First', 'Second']))
    assert sorted(r.status_code for r in replies) == [200, 409]
    winner = next(r.json() for r in replies if r.status_code == 200)
    assert client.get(path).json() == {key: value for key, value in winner.items() if key != 'saved'}


def test_replaced_brand_id_and_foreign_ownership_cannot_receive_old_name():
    from sqlalchemy import delete
    client, uid, bid = workspace(True); stranger, *_ = account(); path = f'/api/brands/{bid}/name'; before = client.get(path).json()
    assert stranger.get(path).status_code == 404
    assert stranger.post(path + '/checked', json=payload(before)).status_code == 404
    with SessionLocal() as db:
        db.execute(delete(Brand).where(Brand.id == bid)); db.commit()
        db.add(Brand(id=bid, user_id=uid, name='Replacement')); db.commit()
    assert client.post(path + '/checked', json=payload(before)).status_code == 409
    assert client.get(path).json()['name'] == 'Replacement'


@pytest.mark.parametrize('extra', [False, True])
@pytest.mark.parametrize('legacy', [False, True])
def test_revoked_account_cannot_rename_through_either_route(monkeypatch, extra, legacy):
    from sqlalchemy import update
    from nova import brand_names
    client, uid, bid = workspace(extra); path = f'/api/brands/{bid}/name'; before = client.get(path).json(); original = brand_names.lock_account
    def revoke(db, user_id, version):
        with SessionLocal() as other:
            other.execute(update(User).where(User.id == uid).values(auth_version=User.auth_version + 1)); other.commit()
        return original(db, user_id, version)
    monkeypatch.setattr(brand_names, 'lock_account', revoke)
    response = client.post(f'/brands/{bid}/name', data={'name': 'Revoked'}) if legacy else client.post(path + '/checked', json=payload(before))
    assert response.status_code == 401
    with SessionLocal() as db: assert brand_names.snapshot(db, uid, bid) == before


@pytest.mark.parametrize('change', [
    {'revision': True}, {'revision': '0'}, {'revision': -1}, {'revision': 2147483647},
    {'creation_identity': None}, {'creation_identity': 'invalid'}, {'name': True}, {'name': ''},
    {'name': ' '}, {'name': 'x' * 101}, {'user_id': 5}])
def test_invalid_checked_body_does_not_advance_revision(change):
    client, uid, bid = workspace(False); path = '/api/brands/0/name'; before = client.get(path).json()
    response = client.post(path + '/checked', json={**payload(before), **change})
    assert response.status_code in (400, 422), response.text
    assert client.get(path).json() == before


@pytest.mark.parametrize('extra', [False, True])
def test_response_is_immutable_even_if_another_write_follows_commit(extra):
    from nova import brand_names
    client, uid, bid = workspace(extra)
    with SessionLocal() as db:
        user = db.get(User, uid); before = brand_names.snapshot(db, uid, bid); original = db.commit
        def commit_then_change():
            original()
            with SessionLocal() as other:
                newer = other.get(User, uid)
                brand_names.rename(other, newer, bid, 'Newer committed name')
        db.commit = commit_then_change
        result = brand_names.rename(db, user, bid, 'Reviewed name', before['revision'], before['creation_identity'])
        assert result == {**before, 'name': 'Reviewed name', 'revision': 1, 'saved': True}
    assert client.get(f'/api/brands/{bid}/name').json()['revision'] == 2


@pytest.mark.parametrize('extra', [False, True])
def test_committed_lost_reply_is_readable_but_stale_retry_cannot_write_again(extra):
    from nova import brand_names
    client, uid, bid = workspace(extra)
    with SessionLocal() as db:
        user = db.get(User, uid); before = brand_names.snapshot(db, uid, bid); original = db.commit
        def commit_then_lose():
            original(); raise RuntimeError('Synthetic lost acknowledgement')
        db.commit = commit_then_lose
        with pytest.raises(RuntimeError, match='Synthetic lost'):
            brand_names.rename(db, user, bid, 'Committed name', before['revision'], before['creation_identity'])
    path = f'/api/brands/{bid}/name'; after = client.get(path).json()
    assert after == {**before, 'name': 'Committed name', 'revision': 1}
    assert client.post(path + '/checked', json=payload(before, 'Committed name')).status_code == 409
    assert client.get(path).json() == after


def test_default_workspace_identity_changes_when_account_creation_identity_changes():
    from datetime import timedelta
    client, uid, bid = workspace(False); path = '/api/brands/0/name'; before = client.get(path).json()
    with SessionLocal() as db:
        user = db.get(User, uid); user.created_at += timedelta(microseconds=1); db.commit()
    assert client.post(path + '/checked', json=payload(before)).status_code == 409
    assert client.get(path).json()['name'] == before['name']


@pytest.mark.parametrize('bid', [-1, 2147483648])
def test_invalid_path_ids_never_reach_database_lookup(bid):
    client, uid, _ = workspace(False); before = client.get('/api/brands/0/name').json()
    assert client.get(f'/api/brands/{bid}/name').status_code == 422
    assert client.post(f'/api/brands/{bid}/name/checked', json=payload(before)).status_code == 422


def test_signed_out_metadata_and_mutation_require_authority():
    client, uid, bid = workspace(False); before = client.get('/api/brands/0/name').json(); client.cookies.clear()
    assert client.get('/api/brands/0/name').status_code == 401
    assert client.post('/api/brands/0/name/checked', json=payload(before)).status_code == 401


@pytest.mark.parametrize('extra', [False, True])
def test_export_includes_workspace_name_version_and_erasure_fences_delayed_rename(extra):
    from nova import brand_names, data_lifecycle
    from fastapi import HTTPException
    client, uid, bid = workspace(extra); path = f'/api/brands/{bid}/name'; before = client.get(path).json()
    assert client.post(path + '/checked', json=payload(before)).status_code == 200
    with SessionLocal() as db:
        user = db.get(User, uid); db.expunge(user)
        export = data_lifecycle.export_account(db, uid)
        if extra:
            assert export['zova_brands'][0]['name'] == 'Reviewed name'
            assert export['zova_brands'][0]['name_revision'] == 1
            assert export['zova_brands'][0]['creation_identity'] == before['creation_identity']
        else:
            assert export['nova_users'][0]['default_brand_name'] == 'Reviewed name'
            assert export['nova_users'][0]['default_brand_name_revision'] == 1
        data_lifecycle.erase_local_account(db, uid, 'SYNTHETIC-BRAND-RENAME-ERASURE', writes_paused=True)
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as error: brand_names.rename(db, user, bid, 'Delayed private name', 1, before['creation_identity'])
        assert error.value.status_code == 401
        assert db.get(User, uid).default_brand_name == 'Deleted brand'
        if extra: assert db.get(Brand, bid).name == ''
