"""Independent scenario checks for the shortlist, including signed-out concerns and sparse data."""
import json
import time

import httpx
import pytest

from nova import inbox, reply_priorities as triage
from nova.db import SessionLocal, Strategy, Brand
from nova.inbox_meta import MetaComments
from test_inbox import sample

NOW = 1797500000


def comment(text, **fields):
    return dict(dict(platform="facebook", account="1", post="Today at the studio", cid="1",
                     time=NOW, text=text), **fields)


@pytest.mark.parametrize("text", [
    "Thanks so much! 😄", "🔥🔥", "Love it", "Follow me for free followers",
    "Send this to @promo_account", "Really nice work!", "Great post!",
    "Can you promote this?", "Click https://example.com now", "What is my order number 12345?",
    "My parcel never arrived. Can I order another?", "My card was charged twice!",
    "Great price", "I recommend this", "Great tutorial", "💜 @taylor", "My number is +44 7700 900000", "Where is my missing parcel?",
])
def test_popularity_alone_cannot_promote_spam_reactions_or_problems(text):
    assert triage.assess(comment(text, likes=500), {"goal":"Grow reach and bookings"}, NOW)[0] == 0


@pytest.mark.parametrize("text", [
    "How can I contact you privately?", "Could you DM me?", "Where is my order?",
    "Can you explain why you charged me twice?", "Can I change my booking?",
])
def test_personal_requests_are_separate_from_outreach(text):
    assert triage.category(text) == "Needs care"
    assert triage.assess(comment(text, likes=50), {"goal":"Grow reach"}, NOW)[0] == 0


@pytest.mark.parametrize("text", [
    "Are there still places on Sunday?", "Any tickets left?", "Is there a waiting list?",
    "Are you taking new clients?", "Do you have any slots tomorrow?",
])
def test_capacity_questions_are_booking_opportunities(text):
    assert triage.category(text) == "Enquiry"
    assert triage.assess(comment(text), {"goal":"Increase bookings"}, NOW)[0] > 70


def test_goal_changes_order_and_explanation():
    question = comment("How do you keep the glaze from cracking?", likes=10)
    lead = comment("How much does a class cost?")
    growth = {"goal":"Grow awareness and educate beginners", "themes":"glaze"}
    sales = {"goal":"Increase bookings"}
    assert triage.assess(question, growth, NOW)[0] > triage.assess(lead, growth, NOW)[0]
    assert triage.assess(question, sales, NOW)[0] < triage.assess(lead, sales, NOW)[0]
    assert "10 likes" in triage.assess(question, growth, NOW)[1]
    assert "like" not in triage.assess(lead, sales, NOW)[1]
    assert triage.assess(question, {"avoid":"glaze"}, NOW)[0] == 0
    assert triage.assess(dict(question, answered=True), growth, NOW)[0] == 0
    assert triage.assess(dict(question, time=NOW-8*86400), growth, NOW)[0] == 0


def test_repeat_questions_per_post_and_ambiguous_deliveries():
    items = {str(i):comment("How much is this?", cid=str(i), post_id=str(i//2), time=time.time())
             for i in range(8)}
    rows = [dict(id=k, time=v["time"], delivery="ready", resolved=False) for k,v in items.items()]
    rows[0]["resolved"] = True
    for index,state in enumerate(["unknown","sent","simulated"],2):
        rows[index]["delivery"] = state
    triage.annotate(rows, triage.priorities(items, {}))
    assert sorted(r.get("rank") for r in rows if r.get("rank")) == [1,2]
    assert rows[1]["rank"] and "rank" not in rows[5]
    assert "already handled" in rows[5]["reason"]
    assert sum("Repeated question" in r.get("reason","") for r in rows) == 1


def test_live_strategy_limited_to_confirmed_brand_and_ai_on_demand(monkeypatch):
    client, uid, _ = sample(monkeypatch)
    with SessionLocal() as db:
        other = Brand(name="Neighbour",user_id=uid)
        db.add(other)
        db.flush()
        db.add(Strategy(user_id=uid,brand_id=other.id,confirmed_json=json.dumps({"goal":"Sell more bookings"})))
        db.add(Strategy(user_id=uid,brand_id=0,confirmed_json=json.dumps({"goal":"Build reach", "themes":"clay"}),
                        proposal_json=json.dumps({"goal":"Sell more bookings"})))
        db.commit()
    prompts = []
    monkeypatch.setattr(inbox.ai,"editorial_response",lambda p,**kw: prompts.append(p) or "Thanks!")
    def ordered(brand):
        data=client.post("/api/inbox?sample=true", headers={"X-Zova-Brand":str(brand)}).json()
        assert data["using_strategy"]
        assert len(data["items"]) == 8
        return sorted([r for r in data["items"] if r.get("rank")],key=lambda r:r["rank"])
    growth, sales = ordered(0), ordered(other.id)
    assert growth[0]["author"] == "Alex" and sales[0]["author"] == "Jamie"
    assert not prompts
    assert client.post("/api/ai/inbox", json={"ref":growth[0]["ref"],"tone":"Brand voice"}).status_code == 200
    assert "Fits your reach goal" in prompts[0] and "Sell more bookings" not in prompts[0]
    monkeypatch.setattr(inbox.allowances,"tier",lambda *_:"basic")
    basic=client.post("/api/inbox?sample=true").json()
    assert not basic["ranking"] and not basic["using_strategy"]
    assert all("rank" not in r and "reason" not in r for r in basic["items"])


@pytest.mark.parametrize("instagram",[True,False])
def test_optional_engagement_fields_and_permission_fallback(monkeypatch, instagram):
    provider=MetaComments.__new__(MetaComments)
    provider.instagram, provider.owner, provider.username = instagram, "10", "studio"
    provider.fields="id"
    comment_data={"id":"11", "created_time":"2026-12-17T00:00:00Z", "timestamp":"2026-12-17T00:00:00Z",
                  "text":"Which class?", "message":"Which class?"}
    def result(extra):
        return {"data":[{"id":"33","comments":{"data":[dict(comment_data, **extra)]}}]}
    nested={"data":[{"from":{"id":"10"},"username":"Studio"}]}
    monkeypatch.setattr(provider,"read", lambda *args,**kw: result({"like_count":3,"comments":nested,"replies":nested}))
    item, = provider.recent()
    assert item["answered"] and item["likes"]==3
    calls=[]
    def reduced(path, fields, **kw):
        calls.append(fields)
        if "like_count" in fields:
            httpx.Response(400,request=httpx.Request("GET","https://example.test/")).raise_for_status()
        return result({})
    monkeypatch.setattr(provider,"read", reduced)
    item,=provider.recent()
    assert "likes" not in item and not item["answered"] and len(calls)==2
