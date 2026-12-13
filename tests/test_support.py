"""Isolated support tests. Never deliver real mail or call a provider."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from nova import ai, ai_consent, billing, recovery, support
from nova.app import app
from nova.db import SessionLocal, User, utcnow
from test_account_integrity import account

ASK = '/api/support/ask'
SEND = '/api/support/requests'
QUESTION = dict(question='Which plan includes Campaigns?', category='Product')


@pytest.mark.parametrize("question,topic", [
    ("Where is my ticket?", "requests"),
    ("I need to reopen a support request", "requests"),
    ("I need to reopen a saved draft", "saved"),
    ("I got no confirmation after posting my campaign to Instagram", "publish"),
    ("How do I know if this went live?", "publish"),
    ("I hit send and it spun forever on Instagram", "publish"),
    ("My friend can read my scheduled posts without a login", "security"),
    ("I can see another company's posts", "security"),
    ("There are drafts from a company I don't work for", "security"),
    ("How do I change who owns my brand?", "ownership"),
    ("Can I update my email address?", "ownership"),
    ("I cancelled my membership but the payment still went through", "billing"),
    ("How can I appeal a charge from Apple?", "billing"),
    ("I have two active subscriptions", "billing"),
    ("I want someone to help with Instagram", "human"),
    ("No chatbot please", "human"),
    ("What is my subscription status?", "human"),
    ("How can I change the time of my scheduled post?", "schedule"),
])
def test_support_boundaries_before_remote_classification(question, topic):
    assert support.route(question) == topic


def ticket():
    return dict(question='Please check a duplicate charge', category='Billing',
                request_id=str(uuid4()), confirmed=True)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    messages = []
    monkeypatch.setattr(recovery, 'recovery_ready', lambda: True)
    monkeypatch.setattr(recovery, 'smtp_message', lambda *a, **kw: messages.append((a, kw)))
    return messages


def test_access_without_paid_plan_and_guide(monkeypatch):
    guest = TestClient(app)
    assert guest.post(ASK, json=QUESTION).status_code == 401
    assert guest.post(SEND, json=ticket()).status_code == 401
    page = guest.get('/help').text
    assert 'mailto:support@zova-social.com' in page and 'id="support-form"' not in page
    client, uid, _, _ = account()
    monkeypatch.setattr(billing, 'require_subscription', lambda: True)
    monkeypatch.setattr(billing, 'has_access', lambda user: False)
    page = client.get('/help').text
    assert f'data-owner="{uid}"' in page and 'Search guide' in page
    assert client.post(ASK, json=QUESTION).json()['answer'] == support.GUIDE['plans']
    assert client.post(SEND, json=ticket()).json()['sent']
    assert client.get('/api/privacy/ai').status_code == 402


def test_guide_requires_both_permissions(monkeypatch, outbox):
    client, *_ = account()
    prompts = []

    def classify(prompt, **options):
        prompts.append(prompt)
        assert options['timeout'] == 14
        return '{"topic":"plans"}'

    monkeypatch.setattr(ai, '_responses', classify)
    ask = dict(QUESTION, use_ai=True, question='Which plan includes Campaigns? me@example.test https://invalid.example')
    assert 'Basic' in client.post(ASK, json=ask).json()['answer']
    assert client.post('/api/privacy/ai', json=dict(allowed=True, version=ai_consent.VERSION)).is_success
    assert 'Ask Zova' in client.get('/help').text
    assert 'Basic' in client.post(ASK, json=QUESTION).json()['answer']
    assert not prompts
    assert client.post(ASK, json=ask).json() == dict(answer=support.GUIDE['plans'], handoff=False, topic='plans')
    assert not prompts  # local matches never leave Zova, even after opt-in
    ask['question'] = 'Which tier includes multi-day sequences? me@example.test https://invalid.example'
    assert client.post(ASK, json=ask).json() == dict(answer=support.GUIDE['plans'], handoff=False, topic='plans')
    assert len(prompts) == 1 and 'me@example.test' not in prompts[0] and 'invalid.example' not in prompts[0]
    for message in ['I was charged twice', 'My account is compromised', 'a real person please', 'My upload failed']:
        assert client.post(ASK, json=dict(ask, question=message)).json()['handoff']
    assert len(prompts) == 1 and not outbox
    assert client.post('/api/privacy/ai', json=dict(allowed=False, version=ai_consent.VERSION)).is_success
    assert client.post(ASK, json=ask).is_success
    assert len(prompts) == 1


def test_unknown_unavailable_or_unsafe_answer(monkeypatch, outbox):
    client, *_ = account()
    monkeypatch.setattr(ai_consent, 'permitted', lambda uid: True)
    for raw in ['{"topic":"plans","claim":"refunded"}', '{"topic":"bogus"}', 'invalid', '{"topic":[]}', None]:
        def classify(*args, **kw):
            if raw is None:
                raise TimeoutError()
            return raw
        monkeypatch.setattr(ai, '_responses', classify)
        result = client.post(ASK, json=dict(QUESTION, use_ai=True, question='Which tier covers multi-day sequences?')).json()
        assert result == dict(answer=support.HANDOFF, handoff=True, topic='human')
    assert not outbox


def test_review_ownership_and_sensitive_text(outbox):
    client, uid, *_ = account()
    data = ticket()
    assert client.post(SEND, json=dict(data, confirmed=False)).status_code == 400
    assert client.post(SEND, json=dict(data, account_id=uid+1)).status_code == 409
    assert client.post(ASK, json=dict(QUESTION, account_id=uid+1)).status_code == 409
    for extra in [dict(confirmed='true'), dict(recipient='other@example.test'), dict(category='Other\nCc: x')]:
        result = client.post(SEND, json=dict(data, **extra))
        assert result.status_code == 422 and 'other@example.test' not in result.text
    for q in ['my password is secret123!', 'code 012345', '4111 1111 1111 1111', 'https://host/?token=abcd']:
        for path, body in [(ASK, QUESTION), (SEND, data)]:
            result = client.post(path, json=dict(body, question=q))
            assert result.status_code == 400 and q not in result.text
    assert 'Forgot password' in client.post(ASK, json=dict(QUESTION, question='How do I reset my password?')).text
    assert not outbox


def test_confirmed_once_per_customer_and_verified_reply(outbox):
    client, uid, _, email = account()
    with SessionLocal() as db:
        db.get(User, uid).email_verified_at = utcnow()
        db.commit()
    data = ticket()
    sent = client.post(SEND, json=data).json()
    assert sent['sent'] and sent['reference'].startswith('ZV-')
    assert client.post(SEND, json=data).json() == sent and len(outbox) == 1
    (dest, subject, message), kw = outbox[0]
    assert dest == 'support@zova-social.com' and 'Action needed' in subject and 'Billing' in subject
    assert sent['reference'] in subject and data['question'] in message and email in message
    assert kw['reply_to'] == email
    other, *_ = account()
    assert other.post(SEND, json=data).json()['reference'] != sent['reference']
    assert len(outbox) == 2 and outbox[1][1]['reply_to'] is None
    for n in range(3):
        assert client.post(SEND, json=dict(ticket(), question=f"Another issue {n}")).is_success
    assert client.post(SEND, json=ticket()).status_code == 429
    assert client.post(SEND, json=data).json() == sent and len(outbox) == 5


def test_mail_unavailable_or_uncertain(monkeypatch):
    client, *_ = account()
    calls = []
    data = ticket()

    def uncertain(*args, **kwargs):
        calls.append(1)
        raise TimeoutError('private failure')

    monkeypatch.setattr(recovery, 'smtp_message', uncertain)
    monkeypatch.setattr(recovery, 'recovery_ready', lambda: False)
    assert client.post(SEND, json=ticket()).status_code == 503 and not calls
    data['question'] = 'Different synthetic problem'
    monkeypatch.setattr(recovery, 'recovery_ready', lambda: True)
    for code in [503, 503]:
        result = client.post(SEND, json=data)
        assert result.status_code == code and 'ZV-' in result.text and 'private' not in result.text
    assert calls == [1]


def test_concurrent_retry(monkeypatch):
    client, *_ = account()
    start, done, calls = Event(), Event(), []
    data = ticket()

    def pause(*args, **kw):
        calls.append(1)
        start.set()
        assert done.wait(10)

    monkeypatch.setattr(recovery, 'smtp_message', pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, SEND, json=data)
        try:
            assert start.wait(10)
            assert client.post(SEND, json=data).status_code == 503
        finally:
            done.set()
        assert first.result().json()['sent']
    assert calls == [1]
