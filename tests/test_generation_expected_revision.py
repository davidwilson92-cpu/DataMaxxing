"""Generation must not replace content based on an older client snapshot."""
import pytest
from test_account_integrity import account


def prepared():
    client, *_ = account()
    created = client.post('/api/drafts', json={}).json()
    result = client.patch(f"/api/drafts/{created['id']}", json={
        'revision': created['revision'], 'brief': 'Original synthetic idea',
        'platforms': ['instagram'], 'variants': {'instagram': {'posts': ['Original copy']}},
        'workspace': {'pending_message': 'Synthetic pending idea',
            'conversation': [{'role': 'user', 'content': 'Synthetic pending idea'}]}})
    assert result.status_code == 200, result.text
    draft = client.get(f"/api/drafts/{created['id']}").json()
    return client, draft, {'draft_id': draft['id'], 'expected_revision': draft['revision'],
        'brief': 'Stale proposed idea', 'platforms': ['instagram']}


def test_stale_generation_is_rejected_before_provider_and_preserves_newer_content(monkeypatch):
    import nova.app as module
    client, draft, payload = prepared()
    changed = client.patch(f"/api/drafts/{draft['id']}", json={
        'revision': draft['revision'], 'brief': 'Newer idea on another device',
        'variants': {'instagram': {'posts': ['Keep this newer copy']}}})
    assert changed.status_code == 200, changed.text
    before = client.get(f"/api/drafts/{draft['id']}").json()
    calls = []
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        calls.append(kw) or {'instagram': {'posts': ['Would overwrite newer copy']}})
    response = client.post('/api/ai/generate-checked', json=payload)
    assert response.status_code == 409, response.text
    assert calls == []
    assert client.get(f"/api/drafts/{draft['id']}").json() == before


def test_matching_generation_advances_revision_and_rejects_replay(monkeypatch):
    import nova.app as module
    client, draft, payload = prepared()
    calls = []
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        calls.append(kw) or {'instagram': {'posts': ['New synthetic copy']}})
    response = client.post('/api/ai/generate-checked', json=payload)
    assert response.status_code == 200, response.text
    assert response.json()['revision'] == draft['revision'] + 1
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 409
    assert len(calls) == 1


@pytest.mark.parametrize('revision', [-1, True, 1.5, '1', 2**63])
def test_invalid_expected_revision_is_rejected(revision):
    client, _, payload = prepared()
    payload['expected_revision'] = revision
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 422


def test_expected_revision_requires_existing_target():
    client, _, payload = prepared()
    payload.pop('draft_id')
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 422


def test_expected_revision_does_not_disclose_foreign_draft(monkeypatch):
    import nova.app as module
    _, _, payload = prepared()
    other, *_ = account()
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw: pytest.fail('Foreign request reached AI'))
    assert other.post('/api/ai/generate-checked', json=payload).status_code == 404


@pytest.mark.parametrize('change', ['revision', 'status'])
def test_change_during_generation_is_still_rejected(monkeypatch, change):
    import nova.app as module
    from nova.db import Draft, SessionLocal
    client, draft, payload = prepared()
    def generation(**kwargs):
        with SessionLocal() as db:
            row = db.get(Draft, draft['id'])
            if change == 'revision': row.revision += 1
            else: row.status = 'published'
            row.brief = 'Concurrent newer idea'
            db.commit()
        return {'instagram': {'posts': ['Stale provider result']}}
    monkeypatch.setattr(module.ai, 'generate_variants', generation)
    response = client.post('/api/ai/generate-checked', json=payload)
    assert response.status_code == 409, response.text
    saved = client.get(f"/api/drafts/{draft['id']}").json()
    assert saved['brief'] == 'Concurrent newer idea'
    assert saved['variants'] == draft['variants']
    assert saved['workspace'] == draft['workspace']


def test_legacy_generation_remains_compatible_without_revision(monkeypatch):
    import nova.app as module
    client, _, payload = prepared()
    payload.pop('expected_revision')
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        {'instagram': {'posts': ['Legacy synthetic generation']}})
    assert client.post('/api/ai/generate', json=payload).status_code == 200


@pytest.mark.parametrize('missing', ['expected_revision', 'draft_id'])
def test_checked_endpoint_never_accepts_unprotected_generation(monkeypatch, missing):
    import nova.app as module
    client, _, payload = prepared()
    payload.pop(missing)
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw: pytest.fail('Unprotected generation'))
    assert client.post('/api/ai/generate-checked', json=payload).status_code == 422
