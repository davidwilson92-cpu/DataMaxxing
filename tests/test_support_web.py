"""Rendered web support journeys using disposable accounts and no outbound providers."""
from html.parser import HTMLParser
from uuid import uuid4

from fastapi.testclient import TestClient

from nova import ai_consent, recovery
from nova.app import app
from test_account_integrity import account


class SupportPage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids, self.labels = {}, set()
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id', '').startswith('support-'):
            assert attrs['id'] not in self.ids
            self.ids[attrs['id']] = attrs
        if tag == 'label':
            self.labels.add(attrs.get('for'))


def test_public_help_does_not_require_login_or_ai():
    guest = TestClient(app)
    for path in ['/help', '/guide']:
        response = guest.get(path)
        assert response.status_code == 200
        page = response.text
        assert 'id="support-form"' not in page and 'id="support-history"' not in page
        for target in ('mailto:support@zova-social.com', '/forgot-password', '/login', 'https://reportaproblem.apple.com/'):
            assert f'href="{target}"' in page
        assert 'Basic includes individual posts' in page
        assert 'Premium also includes Campaigns' in page
    for path in ['/login', '/signup', '/forgot-password', '/reset-password']:
        assert '/help?topic=Account#support-title' in guest.get(path).text


def test_support_form_is_private_accessible_and_reviewed():
    client, uid, _, email = account()
    response = client.get('/help')
    assert 'no-store' in response.headers['cache-control']
    page = SupportPage(response.text)
    form = page.ids['support-form']
    assert form['method'] == 'post' and form['action'] == '/api/support/ask'
    assert form['data-owner'] == str(uid) and form['data-ai'] == 'no'
    assert {'support-category', 'support-question'} <= page.labels
    assert page.ids['support-question']['aria-describedby'] == 'support-privacy'
    assert page.ids['support-send']['type'] == 'button'
    assert 'hidden' in page.ids['support-review'] and email in response.text
    assert 'billing provider' in response.text and 'subscription status' in response.text
    assert page.ids['support-status']['role'] == page.ids['support-history-state']['role'] == 'status'
    assert 'Search guide' in response.text and 'My requests' in response.text
    assert 'id="support-data"' in client.get('/privacy-policy').text
    assert client.post('/api/privacy/ai', json={'version': ai_consent.VERSION, 'allowed': True}).is_success
    help_page = client.get('/help').text
    assert 'data-ai="yes"' in help_page and 'Contact a person to skip AI' in help_page


def test_help_entry_points_for_existing_and_unpaid_customers():
    client, *_ = account()
    for path, expected in [
        ('/account', '/help#support-title'),
        ('/account/deletion', '/help?topic=Account#support-title'),
        ('/account?connection_failed=instagram', '/help?topic=Connections#support-title'),
        ('/analytics', '/help?topic=Product#support-title'),
        ('/brands', '/help?topic=Account#support-title'),
        ('/subscribe', '/help?topic=Billing#support-title'),
    ]:
        response = client.get(path)
        assert response.status_code == 200 and expected in response.text, path


def test_web_payload_roundtrip_during_mail_outage(monkeypatch):
    """Use exactly the versioned web payload with no live providers."""
    monkeypatch.setattr(recovery, 'recovery_ready', lambda: False)
    client, uid, *_ = account()
    plan = dict(question='Which plan includes Campaigns?', category='Product', account_id=uid)
    answer = client.post('/api/support/ask', json=dict(plan, use_ai=False)).json()
    assert answer['topic'] == 'plans' and not answer['handoff']
    feedback = dict(topic=answer['topic'], helpful=False, account_id=uid)
    assert client.post('/api/support/feedback', json=feedback).is_success
    path = '/api/support/requests'
    assert client.get(path, params={'account_id': uid}).json()['requests'] == []
    ticket = dict(plan, confirmed=True, previous_topic=answer['topic'], request_id=str(uuid4()), ticket_version=1)
    saved = client.post(path, json=ticket).json()
    assert saved['reference'] and not saved['sent'] and saved['notice']
    assert client.post(path, json=ticket).json()['reference'] == saved['reference']
    result = client.get(path, params={'account_id': uid}).json()
    assert result['account_id'] == uid and len(result['requests']) == 1
    visible = result['requests'][0]
    assert visible['status'] == 'Open' and visible['reference'] == saved['reference']
    assert plan['question'] not in str(visible)
    for expected in ('Resolved', 'Open'):
        change = client.post(path + '/' + saved['reference'] + '/status', json=dict(account_id=uid, status=expected))
        assert change.is_success
        assert client.get(path, params={'account_id': uid}).json()['requests'][0]['status'] == expected
