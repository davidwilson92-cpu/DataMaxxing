"""Send one advance notice per verified trial end, using the existing mail transport."""
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import os
import time
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from . import billing, membership, recovery
from .db import BillingAccount, BillingEvent, SessionLocal, User

log = logging.getLogger(__name__)
next_check = 0.0
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="trial-notice")
_guard = Lock()
_pending = None


def poll_in_background():
    """Never put provider verification or outbound mail ahead of due posts."""
    global _pending
    if not billing.require_subscription() or not recovery.recovery_ready():
        return
    with _guard:
        if _pending is not None and not _pending.done():
            return
        if time.monotonic() >= next_check:
            _pending = _pool.submit(_run_poll)


def _run_poll():
    try:
        poll()
    except Exception:
        log.error("Trial reminder verification unavailable. Check billing and email health.")



def poll():
    global next_check
    if not billing.require_subscription() or not recovery.recovery_ready() or time.monotonic() < next_check:
        return
    next_check = time.monotonic() + 300
    now = int(time.time())
    scopes = []
    if billing.mode() == 'live':
        scopes.append('live')
    if membership.apple_mode() == 'apple-prod':
        scopes.append('apple-prod')
    with SessionLocal() as db:
        keys = db.scalars(select(BillingAccount.key).where(
            BillingAccount.mode.in_(scopes), BillingAccount.status == 'trialing',
            BillingAccount.period_end > now, BillingAccount.period_end <= now + 48 * 3600)).all()
    for key in keys:
        try:
            send_if_due(key)
        except Exception:
            log.warning('Trial reminder requires another verification attempt')


def send_if_due(key):
    with SessionLocal() as db:
        row = db.get(BillingAccount, key)
        if not row or row.mode not in {'live', 'apple-prod'}:
            return
        user = db.get(User, row.user_id)
        if not user or not user.email_verified_at or not user.active or membership.is_apple_review_user(db, user):
            return
        event_id = f'trial-reminder:{row.key}:{row.period_end}'
        if db.get(BillingEvent, event_id):
            return
        if row.mode == 'live':
            row = billing._locked(db, user.id)
            billing._sync(db, row)
            manage = os.environ['PUBLIC_BASE_URL'].rstrip('/') + '/subscribe'
            plan = billing.plan_for_price(row.price_id)
            price = billing._request('GET', '/prices/' + billing._id(row.price_id, 'price_'))
            currency = price.get('currency', '').upper()
            amount = Decimal(price['unit_amount']) / 100 if currency in ('GBP','USD') else None
        else:
            row = membership.apple_account(db, user, 'apple-prod')
            verifier, client = membership.apple_services()
            renewal = membership.sync_apple(db, row, row.subscription_id, verifier, client)
            manage = 'https://apps.apple.com/account/subscriptions'
            plan = (getattr(renewal, 'autoRenewProductId', None) or row.price_id).removeprefix(membership.PREFIX)
            currency = getattr(renewal, 'currency', None)
            milliunits = getattr(renewal, 'renewalPrice', None)
            amount = Decimal(milliunits) / 1000 if milliunits else None
        now = int(time.time())
        if row.status != 'trialing' or not row.period_end or not now < row.period_end <= now + 48 * 3600:
            db.commit()
            return
        event_id = f'trial-reminder:{row.key}:{row.period_end}'
        if db.get(BillingEvent, event_id):
            return
        end = datetime.fromtimestamp(row.period_end, timezone.utc).strftime('%d %B at %H:%M UTC')
        label = (plan or 'Zova').replace('_', ' ').replace('.', ' ').title()
        action = ('Your access ends then. Renewal is off.' if row.cancel_at_period_end else
                  'Your subscription will renew automatically at the price shown in your billing account.')
        if not row.cancel_at_period_end and amount and currency:
            interval = 'year' if (plan or '').endswith('annual') else 'month'
            action = f'Your subscription will renew automatically at {currency} {amount:.2f} per {interval}.'
        email = user.email
        message = f'Your {label} trial ends on {end}. {action}\n\nManage your subscription: {manage}'
        # A crash after SMTP acceptance has an ambiguous outcome. Persist the claim
        # first so another worker cannot send the customer a duplicate reminder.
        event = BillingEvent(event_id=event_id, mode=row.mode, event_type='trial.reminder.claimed')
        db.add(event)
        db.commit()
        try:
            recovery.smtp_message(email, 'Your Zova trial ends soon', message)
        except Exception:
            event.event_type = 'trial.reminder.delivery_uncertain'
            db.commit()
            raise
        event.event_type = 'trial.reminder.sent'
        db.commit()
