"""Draft saves must retain the identity read before validating workspace data."""
from datetime import timedelta
import pytest
from sqlalchemy import delete
from nova.db import Draft, SessionLocal
from test_generation_expected_revision import prepared


@pytest.mark.parametrize('checked',[False,True])
def test_replacement_during_workspace_validation_is_not_overwritten(monkeypatch,checked):
    import nova.workspace as module
    client, original, _ = prepared()
    clean = module.clean_workspace
    replaced = []

    def replace_during_validation(value, db, user_id, **kwargs):
        result = clean(value, db, user_id, **kwargs)
        row = db.get(Draft, original['id'])
        identity = dict(id=row.id, user_id=row.user_id, brand_id=row.brand_id,
                        revision=row.revision, created_at=row.created_at + timedelta(seconds=1))
        with SessionLocal() as other:
            other.execute(delete(Draft).where(Draft.id == row.id))
            other.add(Draft(**identity, brief='Replacement must survive'))
            other.commit()
        replaced.append(identity)
        return result

    monkeypatch.setattr(module, 'clean_workspace', replace_during_validation)
    response = client.patch(f"/api/drafts/{original['id']}" + ("/checked" if checked else ""), json={
        **({'expected_created_at': original['created_at']} if checked else {}),
        'revision': original['revision'], 'brief': 'Stale draft edit',
        'platforms': ['instagram'], 'variants': {'instagram': {'posts': ['Stale copy']}},
        'workspace': original['workspace']})
    assert len(replaced) == 1
    assert response.status_code == 409, response.text
    current = client.get(f"/api/drafts/{original['id']}").json()
    assert current['brief'] == 'Replacement must survive'
    assert current['revision'] == original['revision']
    assert current['created_at'] != original['created_at']


def checked_payload(draft):
    return {'revision': draft['revision'], 'expected_created_at': draft['created_at'],
            'brief': 'Checked edit', 'platforms': ['instagram'],
            'variants': {'instagram': {'posts': ['Checked copy']}}, 'workspace': draft['workspace']}


def test_checked_save_rejects_replacement_already_present_before_request():
    client, original, _ = prepared()
    with SessionLocal() as db:
        row = db.get(Draft, original['id'])
        identity = dict(id=row.id, user_id=row.user_id, brand_id=row.brand_id,
                        revision=row.revision, created_at=row.created_at + timedelta(seconds=1))
        db.execute(delete(Draft).where(Draft.id == row.id))
        db.add(Draft(**identity, brief='Replacement must survive')); db.commit()
    response = client.patch(f"/api/drafts/{original['id']}/checked", json=checked_payload(original))
    assert response.status_code == 409, response.text
    current = client.get(f"/api/drafts/{original['id']}").json()
    assert current['brief'] == 'Replacement must survive'
    assert current['revision'] == original['revision']


def test_checked_save_accepts_matching_identity_and_rejects_stale_replay():
    client, original, _ = prepared(); body = checked_payload(original)
    path = f"/api/drafts/{original['id']}/checked"
    result = client.patch(path, json=body)
    assert result.status_code == 200, result.text
    assert result.json()['revision'] == original['revision'] + 1
    assert client.patch(path, json=body).status_code == 409
    current = client.get(f"/api/drafts/{original['id']}").json()
    assert current['brief'] == 'Checked edit'
    assert current['created_at'] == original['created_at']


@pytest.mark.parametrize('field,value', [('expected_created_at',None),('expected_created_at',''),
    ('expected_created_at',123),('expected_created_at','x'*65),('revision',None),('revision',True),('revision',2**63)])
def test_checked_save_requires_bounded_identity_and_revision(field,value):
    client, original, _ = prepared(); body = checked_payload(original); body[field] = value
    response = client.patch(f"/api/drafts/{original['id']}/checked", json=body)
    assert response.status_code == 422, response.text
    assert client.get(f"/api/drafts/{original['id']}").json() == original


def test_creation_receipt_supplies_identity_without_an_unbound_followup_read():
    from test_account_integrity import account
    client, *_ = account(); result = client.post('/api/drafts',json={})
    assert result.status_code == 200
    created = result.json(); assert created.get('created_at')
    assert created['created_at'] == client.get(f"/api/drafts/{created['id']}").json()['created_at']


def test_checked_save_cannot_write_another_account_draft():
    from test_account_integrity import account
    client, original, _ = prepared(); other, *_ = account()
    response = other.patch(f"/api/drafts/{original['id']}/checked", json=checked_payload(original))
    assert response.status_code == 404
    assert client.get(f"/api/drafts/{original['id']}").json() == original


def test_checked_save_cannot_cross_brand_boundary():
    client, original, _ = prepared()
    assert client.post('/brands',data={'name':'Synthetic second brand'},follow_redirects=False).status_code == 303
    path = f"/api/drafts/{original['id']}/checked"
    assert client.patch(path,json=checked_payload(original)).status_code == 404
    assert client.get(f"/api/drafts/{original['id']}",headers={'X-Zova-Brand':'0'}).json() == original
    assert client.patch(path,headers={'X-Zova-Brand':'0'},json=checked_payload(original)).status_code == 200
