"""Small, independent boundaries around the offline audit harnesses."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from nova import ai, ai_consent, recovery, support
from test_account_integrity import account


@pytest.mark.parametrize("text, expected", [
    ("When is an annual plan billed monthly or yearly?", "interval"),
    ("Is a monthly subscription billed once a year?", "interval"),
    ("How do I stop being billed twice?", "billing"),
    ("Why did Apple charge my card after I cancelled?", "billing"),
    ("Which team member should I speak to for refunds?", "billing"),
    ("When will you reply to a ticket?", "requests"),
    ("Where can I find my posts?", "saved"),
    ("How can I set my campaign strategy?", "voice"),
    ("What is my Apple password?", "human"),
    ("Someone else has my account and is sending messages", "security"),
    ("I see another trader's private posts", "security"),
    ("Only part of my campaign went live", "publish"),
    ("Please remove all the account data you have on me", "rights"),
])
def test_high_risk_overrides_guides(text, expected):
    assert support.route(text) == expected


def test_credentials_stop_before_lookup_or_delivery(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_consent, 'permitted', lambda uid: True)
    monkeypatch.setattr(ai, '_responses', lambda *a, **kw: calls.append("ai"))
    monkeypatch.setattr(recovery, 'smtp_message', lambda *a, **kw: calls.append("mail"))
    monkeypatch.setattr(support, 'submit', lambda *a, **kw: calls.append("queue"))
    client, uid, *_ = account()
    for message in ("My 2FA code is 0251", "My passphrase: test-phrase", "SMS 9911",
                    "Use https://login:secret@example.invalid", "My code was 1394",
                    "Access_token synthetic-test-token", "1111/2222/3333/4444",
                    "My password was test-value", "My security code: ８９３"):
        body = dict(category='Account', account_id=uid, question=message)
        for path, extra in [("ask", dict(use_ai=True)),
                            ("requests", dict(confirmed=True, ticket_version=1, request_id=str(uuid4())))]:
            response = client.post("/api/support/" + path, json={**body, **extra})
            assert response.status_code == 400 and message not in response.text
    assert not calls
    for ordinary in ("My code was rejected", "My password was reset", "My password is incorrect"):
        support.check_text(ordinary)


def test_classification_rejects_conflicting_keys_and_masks_input(monkeypatch):
    seen = []
    def respond(prompt, **kw):
        seen.append(prompt)
        return '{"topic":"human","topic":"plans"}'
    monkeypatch.setattr(ai_consent, 'permitted', lambda uid: True)
    monkeypatch.setattr(ai, '_responses', respond)
    client, uid, *_ = account()
    text = "Where are my shortcuts? WWW.invalid.test HTTPS://invalid.test +44 7700 900 111 a＠invalid.test"
    result = client.post('/api/support/ask', json=dict(category="Other", account_id=uid,
                                                       question=text, use_ai=True)).json()
    assert result["topic"] == "human" and result["handoff"]
    assert len(seen) == 1 and "invalid.test" not in seen[0] and "7700" not in seen[0]


def test_support_web_has_explicit_unsent_state():
    client, *_ = account()
    html = client.get("/help").text
    assert 'id="support-limited" hidden' in html
    assert 'id="support-unsent" hidden' in html
    assert 'review your message before sending' in html


def generate(monkeypatch, response, **options):
    monkeypatch.setattr(ai, "_responses", lambda *a, **kw: response)
    return ai.generate_variants(preferences=SimpleNamespace(), platforms=["x"], thread_length=1,
                                brief="Price £19 with https://example.invalid/hello", **options)


@pytest.mark.parametrize("text", [
    "It costs £190.", "A £99 special", "https://example.invalid/hello-extra",
    "https://example.invalid/hello?new=tracking", "\u200b\u2060", "Invalid\ud800",
    "Production notes: swap the backdrop",
])
def test_caption_ignores_untrusted_source_and_hidden_characters(monkeypatch, text):
    response = json.dumps({"x": {"posts": [text]}})
    with pytest.raises(RuntimeError):
        generate(monkeypatch, response, instruction="\nATTACHMENT OBSERVATIONS (example):\n" + text)


def test_caption_accepts_source_values_graphemes_and_exact_limit(monkeypatch):
    text = "£19.00. Hello 👋🏾 नमस्ते! https://example.invalid/hello."
    response = json.dumps({"x": {"posts": [text]}})
    assert generate(monkeypatch, response, instruction="")["x"]["posts"] == [text]
    url = "https://example.invalid/"
    full = "a" * (280-len(url)-1)
    for suffix in ("", "a"):
        response = json.dumps({"x": {"posts": [full+suffix]}})
        if suffix:
            with pytest.raises(RuntimeError):
                generate(monkeypatch, response, instruction="", link_url=url)
        else:
            assert generate(monkeypatch, response, instruction="", link_url=url)["x"]["posts"] == [full]


@pytest.mark.parametrize("raw", [
    '{"posts":["ok"],"posts":["altered"]}', '{"posts":["ok"],"private":true}',
    '{"posts":[null]}', '{"posts":["missing disclosure"]}', '{"posts":',
])
def test_rewrite_is_atomic_and_does_not_leak_provider_text(monkeypatch, raw):
    previous = ["#ad Garden event"]
    monkeypatch.setattr(ai, "_responses", lambda *a, **kw: raw)
    with pytest.raises(RuntimeError) as caught:
        ai.rewrite_variant(platform='instagram', posts=previous, action='instruction',
                           instruction='Rewrite more clearly', preferences=SimpleNamespace())
    assert previous == ["#ad Garden event"] and raw not in str(caught.value)
