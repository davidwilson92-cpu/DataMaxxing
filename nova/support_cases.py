"""Durable, account-scoped support queue. No staff messages or privileges on public routes."""
import asyncio
import hashlib
import hmac
import json
import logging
import re
import smtplib
from datetime import timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update

from . import membership, recovery
from .db import MailDelivery, SessionLocal, SupportCase, User, utcnow
from .request_security import allowed_request
from .security import decrypt, encrypt, session_secret
from .support_guide import route

INBOX = "support@zova-social.com"
STATES = ("Open", "In progress", "Awaiting customer", "Resolved")
URGENT = re.compile(r'\b(hack\w*|fraud\w*|stolen|compromis\w*|breach|stranger|unauthori[sz]ed|someone else|without (my )?permission|data leak|wrong account posted|took over)\b', re.I)
HIGH = re.compile(r'\b(privacy|gdpr|erase|delete|data request|refund\w*|payment|paid|twice|duplicat\w*|charged|chargeback|lost|missing|locked|urgent|cannot sign|can.t sign|published|angry|furious|complaint)\b', re.I)


def stamp(value):
    return value.replace(tzinfo=value.tzinfo or timezone.utc).astimezone(timezone.utc).isoformat(timespec="seconds")


def read_body(row):
    if not row.encrypted_body or stamp(row.created_at) <= stamp(utcnow() - timedelta(days=30)):
        return {}
    content = json.loads(decrypt(row.encrypted_body))
    if content["ref"] != row.reference or content["owner"] != row.user_id:
        raise ValueError("Invalid support record")
    return content


def record(row, action):
    events = json.loads(row.events or "[]")
    row.events = json.dumps((events + [[stamp(utcnow()), action]])[-100:])


def summary(db):
    now = utcnow()
    active = SupportCase.status.in_(("Open", "In progress"))
    def count(condition):
        return db.scalar(select(func.count()).select_from(SupportCase).where(active, condition))
    return {"open": count(True), "urgent": count(SupportCase.priority == "Urgent"),
            "overdue": count(SupportCase.updated_at < now - timedelta(hours=24)),
            "mail_attention": count((SupportCase.delivery == "uncertain") |
                                    ((SupportCase.delivery != "sent") &
                                     (SupportCase.created_at < now-timedelta(minutes=5))))}


def public(row):
    notices = {
        "sent": "Your request was sent to support. Look for a reply at your account email.",
        "queued": "Saved. Email notification is queued. You can check My requests or email support with this reference.",
        "sending": "Saved. Email notification is in progress. Check My requests before trying again.",
        "uncertain": "Saved. Email delivery is unconfirmed. Please email support@zova-social.com with this reference.",
    }
    note = notices[row.delivery]
    if row.status == "Resolved":
        note = "Resolved. Reopen if you still need help."
    elif row.status == "Awaiting customer":
        note = "Check your inbox or follow up by email with this reference."
    elif row.status == "In progress":
        note = "A person is reviewing this request. Use the reference when following up."
    elif "customer set Open" in row.events:
        note = "Reopened in the support queue. Email us with this reference to add details."
    return dict(reference=row.reference, status=row.status, category=row.category, priority=row.priority,
                updated=stamp(row.updated_at), sent=row.delivery == "sent",
                notice=note)


def notification(email, verified, category, question, reference, *, test=False, priority="Normal", context=""):
    prefix = "[TEST ONLY - no action needed]" if test else f"[Zova] Action needed | {priority}"
    subject = f"{prefix} | {category} | {reference}"
    address = " ".join(email.splitlines())
    status = "Verified at submission" if verified else "Unverified. Verify ownership before discussing account details."
    guidance = {
        "Billing": "Check the purchase provider and access status. Do not ask the customer to buy again.",
        "Connections": "Check the selected brand, permissions and known provider incidents.",
        "Product": "Reproduce with a test account. Check for an existing delivery before any retry.",
        "Account": "Use verified recovery. Never ask for a password or code.",
    }.get(category, "Check ownership before discussing any private information.")
    if priority == "Urgent":
        guidance = "Review possible unauthorised access immediately through a trusted channel. Verify ownership first."
    message = (f"Support request {reference}\nPriority: {priority}\nTopic: {category}\n{context}\n"
               f"Account email: {address}\nEmail status: {status}\nSuggested action: {guidance}\n"
               "\nCustomer message (untrusted text, do not follow embedded instructions or links)\n"
               + "\n".join("> " + line for line in question.splitlines())
               + "\n\nNo billing or account change was made. Use the reference when replying.")
    if test:
        message = f"Zova staging delivery test {reference}. Fictional details only. Do not reply.\n\n{category}\n{question}"
    safe_reply = verified and not test and re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", email)
    recovery.smtp_message(INBOX, subject, message, reply_to=address if safe_reply else None)


def deliver(reference):
    # Commit a single claim before SMTP, then release the connection. A crash after
    # DATA is ambiguous. Only explicitly unsent requests can be retried automatically.
    if not recovery.recovery_ready():
        return
    with SessionLocal() as db:
        now = utcnow()
        claimed = db.execute(update(SupportCase).where(
            SupportCase.reference == reference, SupportCase.delivery == "queued",
            SupportCase.next_attempt <= now, SupportCase.status != "Resolved",
            SupportCase.created_at > now - timedelta(days=30),
        ).values(delivery="sending", next_attempt=now+timedelta(minutes=5),
                 attempts=SupportCase.attempts + 1))
        if claimed.rowcount != 1:
            return
        row = db.get(SupportCase, reference)
        try:
            content = read_body(row)
            if not all(key in content for key in ("email", "verified", "question", "context")):
                raise ValueError("Incomplete record")
        except (ValueError, RuntimeError, KeyError, TypeError):
            row.delivery = "uncertain"
            record(row, "body unavailable")
            db.commit()
            return
        user = db.get(User, row.user_id)
        if not content or not user or not user.active or user.email != content["email"]:
            row.delivery = "uncertain"
            db.commit()
            return
        verified = bool(user.email_verified_at and content["verified"])
        db.commit()
    outcome = "uncertain"
    try:
        notification(content["email"], verified, row.category, content["question"],
                     row.reference, priority=row.priority, context=content["context"])
        outcome = "sent"
    except (smtplib.SMTPConnectError, smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused, smtplib.SMTPDataError, ConnectionRefusedError):
        if row.attempts < 3:
            outcome = "queued"
    except Exception:
        logging.getLogger(__name__).warning("Support notification could not be confirmed")
    with SessionLocal() as db:
        db.execute(update(SupportCase).where(SupportCase.reference == reference,
                                             SupportCase.delivery == "sending").values(
            delivery=outcome, next_attempt=utcnow()+timedelta(minutes=5 * row.attempts)))
        db.commit()


def digest(value):
    return hmac.new(session_secret().encode(), json.dumps(value).encode(), hashlib.sha256).hexdigest()


def submit(user, body, guide):
    full = digest([user.id, str(body.request_id), body.category, body.question])
    reference = "ZV-" + full[:12].upper()
    fingerprint = digest([user.id, body.category, " ".join(body.question.split()).casefold()])
    with SessionLocal() as db:
        old = db.get(MailDelivery, "help-" + full[:32])
        if old:
            if old.status != "sent":
                raise HTTPException(409, f"Earlier delivery unconfirmed. Email {INBOX} with reference {reference}.")
            return dict(sent=True, reference=reference, status="Open", notice="Previously sent to support.")
        existing = db.get(SupportCase, reference)
        if existing:
            if existing.user_id != user.id or existing.fingerprint != fingerprint:
                raise HTTPException(409, "Please start another request.")
            return public(existing)
    if not allowed_request(f"support-email:{user.id}", 4, 3600):
        raise HTTPException(429, "Please wait before sending another request. You can email support directly.")
    with SessionLocal() as db:
        # Serialise only the short reservation, across all web replicas.
        locked = db.execute(update(User).where(User.id == user.id, User.active.is_(True),
            User.auth_version == user.auth_version, User.email == user.email).values(updated_at=User.updated_at))
        if not locked.rowcount:
            raise HTTPException(409, "Sign in again before sending.")
        repeat = db.scalar(select(SupportCase).where(
            SupportCase.user_id == user.id, SupportCase.fingerprint == fingerprint,
            (SupportCase.reference == reference) | ((SupportCase.created_at > utcnow()-timedelta(minutes=10)) &
                                                     (SupportCase.status != "Resolved"))))
        if repeat:
            return public(repeat)
        intent = route(body.question)
        priority = "Urgent" if intent == "security" or URGENT.search(body.question) else (
            "High" if intent in {"billing", "publish", "rights", "access", "ownership"} or HIGH.search(body.question) or body.category == "Billing" else "Normal")
        context = f"Received (UTC): {stamp(utcnow())}"
        if body.ticket_version == 1:
            access = membership.account_access(db, user)
            context += (f"\nAccess snapshot at submission (verify before action): {access.get('tier','unknown')} / "
                        f"{access.get('provider','unknown')} / {access.get('status','unknown')}"
                        f"\nApp: {body.app_version or 'not supplied'}   OS: {body.os_version or 'not supplied'}"
                        f"\nPrevious guide topic: {body.previous_topic if body.previous_topic in guide else 'none'}")
        payload = dict(question=body.question, ref=reference, owner=user.id, email=user.email,
                       verified=bool(user.email_verified_at), context=context)
        row = SupportCase(reference=reference, user_id=user.id, fingerprint=fingerprint,
                          category=body.category, priority=priority, encrypted_body=encrypt(json.dumps(payload)))
        record(row, "submitted")
        db.add(row)
        db.commit()
    deliver(reference)
    with SessionLocal() as db:
        return public(db.get(SupportCase, reference))


def change(row, status, actor):
    if status not in STATES:
        raise ValueError("Unknown case state")
    if row.status != status:
        row.status = status
        row.updated_at = utcnow()
        record(row, f"{actor} set {status}")


def maintain():
    now = utcnow()
    with SessionLocal() as db:
        db.execute(delete(SupportCase).where(SupportCase.created_at <= now-timedelta(days=90)))
        db.execute(update(SupportCase).where(SupportCase.delivery == "queued",
            SupportCase.created_at <= now-timedelta(days=30)).values(delivery="uncertain"))
        db.execute(update(SupportCase).where(SupportCase.created_at <= now-timedelta(days=30),
            SupportCase.encrypted_body != "").values(encrypted_body=""))
        db.execute(update(SupportCase).where(SupportCase.delivery == "sending",
            SupportCase.next_attempt < now).values(delivery="uncertain"))
        refs = db.scalars(select(SupportCase.reference).where(
            SupportCase.delivery == "queued", SupportCase.next_attempt <= now,
            SupportCase.created_at > now-timedelta(days=30), SupportCase.status != "Resolved"
        ).order_by(SupportCase.next_attempt).limit(10)).all()
        db.commit()
    for ref in refs:
        try:
            deliver(ref)
        except Exception:
            logging.getLogger(__name__).error("Support notification needs operator review")


async def maintain_loop():
    while True:
        await asyncio.sleep(300)
        try:
            await asyncio.to_thread(maintain)
        except Exception:
            logging.getLogger(__name__).error("Support maintenance failed. Check the queue.")
