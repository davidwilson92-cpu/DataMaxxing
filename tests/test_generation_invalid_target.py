"""A checked operation must never turn an invalid target into a new draft."""
import pytest
from test_generation_expected_revision import prepared


@pytest.mark.parametrize('target', [0, -1, True, 1.5, '1'])
def test_checked_generation_rejects_nonpositive_target_before_ai(monkeypatch, target):
    import nova.app as module
    client, _, payload = prepared()
    payload['draft_id'] = target
    calls = []
    monkeypatch.setattr(module.ai, 'generate_variants', lambda **kw:
        calls.append(kw) or {'instagram': {'posts': ['Unintended new draft']}})
    response = client.post('/api/ai/generate-checked', json=payload)
    assert response.status_code == 422, response.text
    assert calls == []
