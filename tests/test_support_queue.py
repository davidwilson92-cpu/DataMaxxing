"""Account boundaries, message lifecycle and operational review with synthetic providers only."""
from datetime import timedelta
import json
import smtplib
from uuid import uuid4

import pytest

from nova import ai, ai_consent, recovery, support_cases
from nova.data_lifecycle import ERASE_ROWS, export_account
from nova.db import SessionLocal, SupportCase, utcnow
from nova.support_queue import run
from test_account_integrity import account

PATH = "/api/support/requests"


@pytest.fixture(autouse=True)
def smtp(monkeypatch):
    messages = []
    monkeypatch.setattr(recovery, "recovery_ready", lambda: True)
    monkeypatch.setattr(recovery, "smtp_message", lambda *a, **kw: messages.append((a, kw)))
    return messages


def request(uid, **extras):
    return dict(dict(account_id=uid, category="Account", question="Someone else is posting in my name",
                     request_id=str(uuid4()), ticket_version=1, confirmed=True, app_version="1.0.1 (47)",
                     os_version="27.2.1", previous_topic="password"), **extras)


def test_owner_bound_reference_and_operator_review(smtp):
    client, uid, _, email = account()
    other, oid, *_ = account()
    body = request(uid)
    result = client.post(PATH, json=body).json()
    ref = result["reference"]
    assert result["sent"] is True and result["priority"] == "Urgent"
    assert client.post(PATH, json=request(uid)).json()["reference"] == ref
    assert len(smtp) == 1
    ((dest, subject, text), opts), = smtp
    assert dest == "support@zova-social.com" and ref in subject and "Urgent" in subject
    assert "1.0.1 (47)" in text and "27.2.1" in text and "password" in text and opts["reply_to"] is None
    assert body["question"] not in client.get(PATH).text and ref not in other.get(PATH).text
    assert other.get(PATH, params={"account_id":uid}).status_code == 409
    path = f"{PATH}/{ref}/status"
    assert other.post(path, json={"account_id":oid, "status":"Resolved"}).status_code == 404
    assert other.post(path, json={"account_id":uid, "status":"Resolved"}).status_code == 409
    assert client.post(path, json={"account_id":uid, "status":"In progress"}).status_code == 422
    assert client.get("/api/support/queue").status_code == 404
    assert SupportCase in ERASE_ROWS
    with SessionLocal() as db:
        row = db.get(SupportCase, ref)
        assert body["question"] not in row.encrypted_body and email not in row.encrypted_body
        assert export_account(db, uid)["zova_support_cases"][0]["message"] == body["question"]
        assert export_account(db, oid)["zova_support_cases"] == []
    queue = json.dumps(run(["list", "--category", "Account"]))
    assert ref in queue and email not in queue and body["question"] not in queue
    assert run(["summary"])["urgent"] >= 1
    event = run(["read",ref,"--operator","qa","--reason","investigation"])
    assert event["untrusted_customer_data"]["question"] == body["question"]
    assert "qa read for investigation" in event["events"][-1][1]
    for state in ("In progress","Awaiting customer","Resolved"):
        run(["set",ref,state,"--operator","qa"])
        assert client.get(PATH).json()["requests"][0]["status"] == state
    reply = client.post(path,json={"account_id":uid, "status":"Open"}).json()
    assert "Reopened" in reply["notice"] and len(smtp) == 1


def test_delivery_failures_recovery_and_expiry(monkeypatch, smtp):
    client, uid, *_ = account()
    def reject(*a, **kw):
        raise smtplib.SMTPConnectError(421, "temporary")
    with monkeypatch.context() as mp:
        mp.setattr(recovery, "smtp_message", reject)
        receipt = client.post(PATH, json=request(uid)).json()
        assert not receipt["sent"] and "queued" in receipt["notice"]
    ref = receipt["reference"]
    with SessionLocal() as db:
        row = db.get(SupportCase, ref)
        row.next_attempt = utcnow()-timedelta(minutes=1)
        db.commit()
    support_cases.maintain()
    support_cases.maintain()
    assert sum(ref in m[0][1] for m in smtp) == 1
    with SessionLocal() as db:
        row = db.get(SupportCase, ref)
        assert row.delivery == "sent" and row.attempts == 2
        row.created_at = utcnow()-timedelta(days=31)
        db.commit()
        assert not support_cases.read_body(row)
    support_cases.maintain()
    with SessionLocal() as db:
        row = db.get(SupportCase, ref)
        assert not row.encrypted_body
        row.created_at = utcnow()-timedelta(days=91)
        db.commit()
    support_cases.maintain()
    assert ref not in client.get(PATH).text


def test_no_blind_resend_after_lost_acknowledgement(monkeypatch, smtp):
    client, uid, *_ = account()
    data = request(uid)
    with monkeypatch.context() as mp:
        mp.setattr(recovery, "smtp_message", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError()))
        result = client.post(PATH, json=data).json()
    assert not result["sent"] and "unconfirmed" in result["notice"]
    assert client.post(PATH, json=data).json()["reference"] == result["reference"]
    support_cases.maintain()
    assert not any(result["reference"] in m[0][1] for m in smtp)


def test_handoff_precedes_ai_and_cancel_intents_are_distinct(monkeypatch,smtp):
    client, uid, *_ = account()
    monkeypatch.setattr(ai_consent, "permitted", lambda uid: True)
    calls = []
    monkeypatch.setattr(ai, "_responses", lambda *a, **kw: calls.append(1))
    for question, topic in [
        ("How can I cancel a scheduled post?", "schedule"),
        ("How can I cancel my subscription?", "cancel"),
        ("Don't send my question to AI", "privacy"),
        ("Which plan includes Campaigns?", "plans"),
        ("I already tried that", "human"),
        ("I am unsure whether that went live", "publish"),
        ("My Studio changes did not save.", "save"),
        ("How do I connect social accounts to my brand?", "connect"),
        ("How do I start one?", "campaign"),
    ]:
        answer = client.post("/api/support/ask", json=dict(question=question, category="Product",
                             previous_topic="plans", use_ai=True)).json()
        assert answer["topic"] == topic, question
    for question in ("My password is not-a-real-credential", "OTP 0912", "passcode: synthetic"):
        assert client.post("/api/support/ask",json=dict(category="Account",question=question,use_ai=True)).status_code == 400
        assert client.post(PATH,json=request(uid, question=question)).status_code == 400
    assert not smtp and not calls
