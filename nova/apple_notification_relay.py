"""Route verified, nonlocal sandbox notifications to the isolated review accounts.

The caller verifies Apple's notification and nested transaction before calling.
The receiving production endpoint independently verifies both and the review owner.
No payload-controlled URL, credentials, redirects or receipt logging are used.
"""
import os

import httpx
from fastapi import HTTPException

REVIEW_ENDPOINT = 'https://zova-social.com/apple/subscription-notifications'


def relay_review_notification(signed_payload):
    if (os.environ.get('APPLE_BILLING_ENVIRONMENT') != 'Sandbox'
            or os.environ.get('APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED', '').lower() != 'true'):
        return False
    try:
        response = httpx.post(REVIEW_ENDPOINT, json={'signedPayload': signed_payload},
                              timeout=httpx.Timeout(10, connect=5), follow_redirects=False)
    except httpx.HTTPError:
        raise HTTPException(503, 'Apple review notification delivery is temporarily unavailable.') from None
    if not 200 <= response.status_code < 300:
        raise HTTPException(503, 'Apple review notification delivery is temporarily unavailable.')
    return True
