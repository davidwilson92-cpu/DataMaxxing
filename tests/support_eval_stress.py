"""Extra offline service recovery checks. Run python tests/support_eval_stress.py.

Fresh users and a disposable SQLite database. The isolated process intercepts SMTP
and AI. No configured remote database, emails, model or user credentials are used.
"""
from datetime import timedelta
from threading import Event
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import smtplib
import sys
from uuid import uuid4

from support_eval import ASK, REQUESTS, ROOT


def main():
    os.environ.pop("ZOVA_TEST_POSTGRES", None)
    sys.path.insert(0, str(ROOT))
    import conftest
    assert os.environ["DATABASE_URL"].startswith("sqlite:///")
    import httpx
    logging.disable(logging.CRITICAL)

    def blocked(*a, **kw):
        raise AssertionError("No external requests in offline tests")

    for name in ("get", "post", "put", "patch", "delete"):
        setattr(httpx, name, blocked)
    smtplib.SMTP = smtplib.SMTP_SSL = blocked

    from test_account_integrity import account
    from nova import ai, ai_consent, recovery, support_cases
    from nova.db import SessionLocal, SupportCase, utcnow
    calls, messages, checks = [], [], {}
    mode = "normal"
    started, finish = Event(), Event()

    def check(label, result):
        checks[label] = bool(result)
        print("PASS" if result else "FAIL", label)

    def smtp(address, subject, message, **kw):
        assert address == "support@zova-social.com"
        messages.append((subject, message, kw.get("reply_to")))
        if mode == "timeout":
            raise TimeoutError("unknown after SMTP acceptance")
        if mode == "refusal":
            raise ConnectionRefusedError("synthetic SMTP outage")
        if mode == "busy":
            started.set()
            if not finish.wait(10):
                raise TimeoutError("synthetic request interrupted")

    def unavailable(*args, **kw):
        calls.append(True)
        raise TimeoutError("synthetic AI outage")

    ai._responses = unavailable
    recovery.recovery_ready = lambda: mode != "offline"
    recovery.smtp_message = smtp
    client, uid, _, email = account()
    other, other_id, *_ = account()

    def ask(question, **extra):
        return client.post(ASK, json=dict(category="Product", question=question, **extra))

    def ticket(question, **extra):
        return dict(dict(category="Product", question=question, request_id=str(uuid4()),
                         confirmed=True, ticket_version=1), **extra)

    def post(body, sender=client):
        return sender.post(REQUESTS, json=body)

    def entries(sender=client):
        return {r["reference"]: r for r in sender.get(REQUESTS).json()["requests"]}

    def age(reference, days=0):
        with SessionLocal() as db:
            row = db.get(SupportCase, reference)
            row.created_at = utcnow() - timedelta(days=days)
            row.next_attempt = utcnow() - timedelta(minutes=1)
            db.commit()

    check("short request", ask("Hi").status_code == 422)
    check("oversize rejection", ask("x" * 1201).status_code == 422)
    text = ("I have attempted the same steps. " * 38)[:1160] + " My payment failed."
    check("long explanation routes to human", ask(text).json().get("handoff"))
    question = "Which plan includes campaigns?"
    first = ask(question, use_ai=True).json()
    check("no AI without account consent", not calls and "Premium" in first.get("answer", ""))
    check("same question safe to repeat", ask(question).json().get("answer") == first.get("answer"))
    follow = ask("I already tried that and it did not help", previous_topic=first.get("topic", "plans"))
    check("failed troubleshooting escalates", follow.json().get("handoff"))
    check("no automatic mail from questions", not messages)
    client.post("/api/privacy/ai", json={"version": ai_consent.VERSION, "allowed": True}).raise_for_status()
    obscure = ask("Can I request a bespoke report on last year's results?", use_ai=True)
    check("AI outage safe fallback", len(calls) == 1 and obscure.json().get("handoff"))
    secret = "My password is not-a-real-credential"
    private = ask(secret, use_ai=True)
    private_mail = post(ticket(secret), other)
    check("sensitive question intercepted", private.status_code == private_mail.status_code == 400
          and len(calls) == 1 and not messages)
    check("no AI on manual contact", post(ticket("Do not submit", confirmed=False)).status_code == 400
          and not messages and len(calls) == 1)

    mode = "busy"
    body = ticket("A stranger took over my account.", category="Account")
    with ThreadPoolExecutor(max_workers=1) as pool:
        inflight = pool.submit(post, body)
        try:
            if not started.wait(10):
                raise AssertionError("Synthetic email was never attempted")
            repeat = post(body)
            check("in-flight submission never confirms early", repeat.status_code in (200, 409)
                  and not repeat.json().get("sent"))
        finally:
            finish.set()
        result = inflight.result().json()
    ref = result["reference"]
    check("one SMTP call across concurrent taps", result.get("sent") and len(messages) == 1)
    check("urgent email with no unverified reply address", "Urgent" in messages[0][0] and not messages[0][2])
    mode = "normal"
    replay = post(dict(body, request_id=str(uuid4())))
    check("second submission after app restart", replay.json().get("reference") == ref and len(messages) == 1)
    check("no private message in history", ref in entries() and body["question"] not in str(entries()))
    check("other account has no history", ref not in entries(other))
    check("stale history owner rejected", other.get(REQUESTS, params={"account_id": uid}).status_code in (403, 409))
    with SessionLocal() as db:
        row = db.get(SupportCase, ref)
        check("encrypted message storage", body["question"] not in row.encrypted_body and
              email not in row.encrypted_body and support_cases.read_body(row)["question"] == body["question"])
    status_url = f"{REQUESTS}/{ref}/status"
    check("foreign resolution refused", other.post(status_url, json={"status": "Resolved",
          "account_id": other_id}).status_code in (403, 404) and entries()[ref]["status"] == "Open")
    for status in ["Resolved", "Open"]:
        result = client.post(status_url, json={"status": status, "account_id": uid})
        check("owner status " + status, result.is_success and entries()[ref]["status"] == status and len(messages) == 1)

    mode = "timeout"
    timeout = ticket("Investigate interrupted purchase please.", category="Billing")
    result = post(timeout).json()
    ambiguous = result["reference"]
    check("ambiguous delivery visible and saved", not result.get("sent") and result.get("notice")
          and ambiguous in entries() and "High" in messages[-1][0])
    post(timeout)
    age(ambiguous)
    support_cases.maintain()
    check("ambiguous SMTP never automatically duplicated", len(messages) == 2)
    mode = "offline"
    offline = ticket("Please review the schedule crash.")
    pending = post(offline).json()
    check("queued while mail unavailable", not pending.get("sent") and pending["reference"] in entries()
          and len(messages) == 2)
    mode = "refusal"
    support_cases.maintain()
    check("definitive refusal remains unsent", len(messages) == 3 and not entries()[pending["reference"]]["sent"])
    age(pending["reference"])
    mode = "normal"
    support_cases.maintain()
    support_cases.maintain()
    check("one successful recovery after refusal", len(messages) == 4 and entries()[pending["reference"]]["sent"])
    check("restored delivery returns same reference", post(offline).json()["reference"] == pending["reference"]
          and len(messages) == 4)

    age(ref, 31)
    support_cases.maintain()
    with SessionLocal() as db:
        check("body purge after 30 days", not db.get(SupportCase, ref).encrypted_body)
    age(ref, 91)
    support_cases.maintain()
    check("metadata expiry after 90 days", ref not in entries())
    # One unreadable row must not repeatedly starve unrelated requests.
    mode = "offline"
    refs = [post(ticket("Please help with support issue " + label), other).json()["reference"]
            for label in ("unreadable", "healthy", "expired")]
    bad, healthy, expired = refs
    age(expired, 31)
    with SessionLocal() as db:
        row = db.get(SupportCase, bad)
        row.encrypted_body = "unreadable"
        row.next_attempt = utcnow() - timedelta(minutes=2)
        db.commit()
    mode = "normal"
    before = len(messages)
    maintenance_errors = []
    for _ in range(2):
        try:
            support_cases.maintain()
        except Exception as error:
            maintenance_errors.append(type(error).__name__)
    states = entries(other)
    check("queued recovery isolates unreadable rows", not maintenance_errors and
          states[healthy]["sent"] and len(messages) == before + 1 and healthy in messages[-1][0])
    with SessionLocal() as db:
        check("unreadable request flagged", db.get(SupportCase, bad).delivery == "uncertain")
        check("expired unsent request flagged", db.get(SupportCase, expired).delivery == "uncertain")
    check("isolated AI activity", len(calls) == 1)
    print(f"{sum(checks.values())}/{len(checks)} passed with simulated providers")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
