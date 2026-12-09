import httpx
import pytest
from fastapi import HTTPException

from nova.apple_notification_relay import REVIEW_ENDPOINT, relay_review_notification


def test_relay_is_disabled_by_default_and_cannot_run_in_production(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('No network expected')
    monkeypatch.setattr(httpx, 'post', forbidden)
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.delenv('APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED', raising=False)
    assert relay_review_notification('signed') is False
    monkeypatch.setenv('APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED', 'true')
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Production')
    assert relay_review_notification('signed') is False


def test_verified_payload_uses_fixed_target_without_redirects(monkeypatch):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.setenv('APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED', 'true')
    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200)
    monkeypatch.setattr(httpx, 'post', post)
    assert relay_review_notification('synthetic-signed-payload') is True
    assert len(calls) == 1
    url, options = calls[0]
    assert url == REVIEW_ENDPOINT == 'https://zova-social.com/apple/subscription-notifications'
    assert options['json'] == {'signedPayload': 'synthetic-signed-payload'}
    assert options['follow_redirects'] is False
    assert options['timeout'].connect == 5
    assert options['timeout'].read == 10


@pytest.mark.parametrize('status', [301, 302, 400, 409, 429, 500, 503])
def test_unsuccessful_relay_requests_retry_without_acknowledging_delivery(monkeypatch, status):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.setenv('APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED', 'true')
    monkeypatch.setattr(httpx, 'post', lambda *args, **kwargs: httpx.Response(status))
    with pytest.raises(HTTPException) as caught:
        relay_review_notification('synthetic-signed-payload')
    assert caught.value.status_code == 503
    assert 'synthetic' not in caught.value.detail


def test_transport_error_does_not_expose_signed_payload(monkeypatch):
    monkeypatch.setenv('APPLE_BILLING_ENVIRONMENT', 'Sandbox')
    monkeypatch.setenv('APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED', 'true')
    def post(*args, **kwargs):
        raise httpx.ConnectError('sensitive-details')
    monkeypatch.setattr(httpx, 'post', post)
    with pytest.raises(HTTPException) as caught:
        relay_review_notification('synthetic-signed-payload')
    assert caught.value.status_code == 503
    assert 'sensitive' not in caught.value.detail
