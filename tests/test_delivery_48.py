"""Synthetic schedule integrity, active account and legacy delivery receipts."""
import json
from datetime import timedelta
import pytest
from sqlalchemy import select
from nova import scheduler
from nova import app as service
from nova.db import (Creator, PostLog, SessionLocal, Publication, PublishReview,
                     ScheduledPost, User, SocialConnection, utcnow)
from nova.security import encrypt, hash_api_key
from test_schedule_editing import scheduled
from test_account_integrity import account


def test_reminder_mail_cannot_hold_the_schedule_queue(monkeypatch):
    from threading import Event
    from nova import trial_reminders as reminders
    entered, release = Event(), Event()
    calls = []
    def wait_for_mail():
        calls.append(True)
        entered.set()
        release.wait(5)
    monkeypatch.setattr(reminders, "_pending", None)
    monkeypatch.setattr(reminders, "next_check", 0)
    monkeypatch.setattr(reminders.billing, "require_subscription", lambda: True)
    monkeypatch.setattr(reminders.recovery, "recovery_ready", lambda: True)
    monkeypatch.setattr(reminders, "poll", wait_for_mail)
    try:
        reminders.poll_in_background()
        assert entered.wait(2)
        first = reminders._pending
        reminders.poll_in_background()
        assert first is reminders._pending and not first.done()
        assert len(calls) == 1
    finally:
        release.set()
        reminders._pending.result(3)


@pytest.mark.parametrize("change", ["attempt", "brand", "cancelled", "target", "different_posts",
                                   "media", "inactive", "connection_brand", "missing_review"])
def test_changed_job_is_not_authority_to_dispatch(monkeypatch, change):
    client, body, review, rows = scheduled()
    with SessionLocal() as db:
        job = db.get(ScheduledPost, rows[0]["id"])
        code = review["review_token"]
        snapshot = db.get(PublishReview, code)
        data = json.loads(job.content_json)
        ledger = db.get(Publication, data["publication_id"])
        if change == "attempt":
            ledger.review_code = "different-approved-attempt"
        if change == "brand":
            job.brand_id += 1
        if change == "cancelled":
            snapshot.status = "cancelled"
        if change == "target":
            payload = json.loads(snapshot.payload_json)
            payload["targets"]["x"]["connection_id"] += 1
            snapshot.payload_json = json.dumps(payload)
        if change == "different_posts":
            data["posts"] = ["Late changes"]
        if change == "media":
            job.media_asset_ids_json = "[1]"
        if change == "inactive":
            db.get(User,job.user_id).active = False
        if change == "connection_brand":
            db.get(SocialConnection,job.connection_id).brand_id += 1
        if change == "missing_review":
            data = {"posts":data["posts"]}
        job.content_json = json.dumps(data)
        job.scheduled_at = utcnow()-timedelta(seconds=10)
        pid = ledger.id
        db.commit()
    calls = []
    monkeypatch.setattr(scheduler,"publish_platform",lambda *a,**kw: calls.append(True) or {"post_id":"mock"})
    scheduler.process_due()
    assert not calls
    with SessionLocal() as db:
        job = db.get(ScheduledPost,rows[0]["id"])
        assert job.status == "failed" and job.error
        if change in {"attempt","brand","missing_review"}:
            assert db.get(Publication,pid).status == "scheduled"
        from nova.publishing_workflow import results_for
        result = results_for(db,job.user_id,job.draft_id,stored_only=True)
        assert result["results"]["x"]["status"] in ("unknown", "failed")
        assert result["draft_status"] != "scheduled"


@pytest.mark.parametrize("state", ["publishing", "published"])
@pytest.mark.parametrize("evidence", ["[", "[]", '{"post_id":{}}'])
def test_damaged_receipt_isolated_and_healthy_job_processed(monkeypatch, state, evidence):
    _, _, _, rows = scheduled()
    _, _, _, other = scheduled()
    with SessionLocal() as db:
        job = db.get(ScheduledPost, rows[0]["id"])
        good = db.get(ScheduledPost, other[0]["id"])
        good.scheduled_at = utcnow()-timedelta(minutes=1)
        item = db.get(Publication,json.loads(job.content_json)["publication_id"])
        item.result_json = evidence
        item.status = state
        job.status = "publishing"
        item.updated_at = job.updated_at = utcnow()-timedelta(minutes=30)
        db.commit()
        owner = good.user_id
    calls = []
    monkeypatch.setattr(scheduler,"publish_platform",lambda *a,**kw:calls.append(kw["user_id"]) or {"post_id":"123"})
    scheduler.process_due()
    scheduler.process_due()
    assert calls == [owner]
    with SessionLocal() as db:
        assert db.get(ScheduledPost,rows[0]["id"]).status == "unknown"
        assert db.get(ScheduledPost,other[0]["id"]).status == "published"
        from nova.publishing_workflow import results_for
        result = results_for(db,job.user_id,job.draft_id,refresh=True)
        assert result["results"]["x"]["status"] == "unknown"


@pytest.mark.parametrize("lost", [True,False])
def test_legacy_lost_response_never_sends_twice(monkeypatch,lost):
    client, *_ = account()
    name = "synthetic-delivery-" + str(lost)
    with SessionLocal() as db:
        row = Creator(name="Synthetic", x_username=name, api_key_hash=hash_api_key(name),
            encrypted_x_api_key=encrypt("mock"),encrypted_x_api_secret=encrypt("mock"),
            encrypted_x_access_token=encrypt("mock"),encrypted_x_access_token_secret=encrypt("mock"))
        db.add(row)
        db.commit()
        uid = row.id
    calls = []
    class Response:
        status_code=200
        def json(self):
            return {"data":{"id":"123"}}
    def send(*args,**kwargs):
        calls.append(True)
        if lost:
            raise TimeoutError()
        return Response()
    monkeypatch.setattr(service.httpx, "post",send)
    def publish():
        return client.post("/x/post",headers={"Authorization":"Bearer "+name},
                           json={"text":"Controlled synthetic result","approved":True})
    assert publish().status_code == (502 if lost else 200)
    assert publish().status_code == 409
    assert calls == [True]
    with SessionLocal() as db:
        record = db.scalar(select(PostLog).where(PostLog.creator_id==uid))
        assert record.status == ("unknown" if lost else "published")
