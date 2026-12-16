"""Full API journeys with isolated synthetic customers and no external actions."""
import json
import re
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from nova import inbox, social
from nova.app import app
from nova.db import Brand, InboxState, SessionLocal, SocialConnection
from nova.security import encrypt
from test_account_integrity import account
from test_ios_beta_handoff import native_config, sign_in, handoff


def sample(monkeypatch):
    monkeypatch.setattr(inbox.membership, "_paid_staging", lambda: True)
    monkeypatch.setattr(inbox.allowances, "tier", lambda *_: "premium")
    client, uid, *_ = account()
    result = client.post("/api/inbox?sample=true")
    assert result.status_code == 200, result.text[:100]
    assert len(result.json()["items"]) == 4
    return client, uid, result.json()["items"][0]["ref"]


def send(client, ref, demo=True):
    return client.post("/api/inbox/reply", json=dict(ref=ref, sample=demo, message="Thanks!",
                                                     confirm_public=not demo))


def test_sample_state_and_scope(monkeypatch):
    c, uid, ref = sample(monkeypatch)
    other, *_ = account()
    assert send(other, ref).status_code == 404
    with SessionLocal() as db:
        b = Brand(user_id=uid, name="Other")
        db.add(b)
        db.commit()
        r = c.post("/api/inbox/mark", json=dict(ref=ref, action="read"), headers={"X-Zova-Brand":str(b.id)})
        assert r.status_code == 404
    assert send(c, ref, False).status_code == 400
    for action, resolved in [("read", False), ("resolve", True), ("reopen", False)]:
        r = c.post("/api/inbox/mark", json=dict(ref=ref, action=action))
        assert r.json() == dict(unread=False, resolved=resolved, delivery="ready")
        if resolved:
            assert send(c, ref).status_code == 409
    assert send(c, ref).json()["delivery"] == "simulated"
    assert send(c, ref).status_code == 409
    assert c.post("/api/inbox").json()["items"] == []
    monkeypatch.setattr(inbox.membership, "_paid_staging", lambda: False)
    assert send(c, ref).status_code == c.post("/api/inbox?sample=true").status_code == 404


def test_ai_is_editable_only(monkeypatch):
    c, uid, ref = sample(monkeypatch)
    prompts = []
    monkeypatch.setattr(inbox.ai, "editorial_response", lambda p, **kw: prompts.append(p) or "Thanks for asking!")
    body = dict(ref=ref, tone="Professional")
    assert c.post("/api/ai/inbox", json=body).json() == {"draft":"Thanks for asking!"}
    assert "pottery" in prompts[0] and "Jamie" not in prompts[0]
    with SessionLocal() as db:
        assert not db.scalar(select(InboxState).where(InboxState.user_id == uid))
    monkeypatch.setattr(inbox.allowances, "tier", lambda *_: "basic")
    assert c.post("/api/ai/inbox", json=body).status_code == 403
    monkeypatch.setattr(inbox.allowances, "tier", lambda *_: "premium")
    monkeypatch.setenv("ZOVA_AI_CONSENT_REQUIRED","true")
    assert c.post("/api/ai/inbox", json=body).status_code in (403, 409)
    assert len(prompts) == 1
    assert send(c, ref).json()["delivery"] == "simulated"


@pytest.mark.parametrize("route,scope", [
    ("facebook", "pages_read_engagement,pages_manage_engagement,pages_read_user_content"),
    ("instagram_login", "instagram_business_manage_comments"),
    ("facebook_login", "instagram_manage_comments,pages_read_engagement")])
@pytest.mark.parametrize("outcome", ["ok","timeout","edited","revoked"])
def test_provider(monkeypatch, route, scope, outcome):
    c, uid, *_ = account()
    ig = route != "facebook"
    platform = "instagram" if ig else "facebook"
    with SessionLocal() as db:
        conn = SocialConnection(user_id=uid, account_id="345", platform=platform,
                                encrypted_access_token=encrypt("test-only"), scope="",
                                metadata_json=json.dumps({"tasks":["MODERATE"],"auth_provider":route}))
        db.add(conn)
        db.commit()
        assert next(s for s in c.post("/api/inbox").json()["sources"] if s["platform"]==platform)["status"] == "permission"
        conn.scope = scope
        db.commit()
        cid = "112" if ig else "100_112"
        comment = {"id":cid, ("text" if ig else "message"):"Do you ship?",
                   ("timestamp" if ig else "created_time"):"2026-12-15T00:00:00+0000"}
        host = "graph.instagram.com" if route == "instagram_login" else "graph.facebook.com"
        calls = []
        def get(url, **kw):
            assert urlsplit(url).hostname == host
            assert kw["headers"]["Authorization"] == "Bearer test-only"
            if url.endswith("/"+cid):
                result = dict(comment)
                if outcome == "edited":
                    result["text" if ig else "message"] = "Changed"
            else:
                assert url.endswith("/345/" + ("media" if ig else "posts"))
                result = {"data":[{"id":"100", "comments":{"data":[comment,comment]}}]}
            return httpx.Response(200,json=result,request=httpx.Request("GET",url))
        def post(url, **kw):
            calls.append(url)
            if outcome == "timeout":
                raise httpx.ReadTimeout("interrupted")
            return httpx.Response(200,json={"id":"777"},request=httpx.Request("POST",url))
        monkeypatch.setattr(httpx,"get",get)
        monkeypatch.setattr(httpx,"post",post)
        item, = c.post("/api/inbox").json()["items"]
        ref = item["ref"]
        assert send(c, ref, True).status_code == 400
        if outcome == "revoked":
            conn.active = False
            db.commit()
        result = send(c, ref, False)
        if outcome in ("revoked","edited"):
            assert result.status_code == 409 and not calls
            return
        assert result.json()["delivery"] == ("sent" if outcome == "ok" else "unknown")
        assert send(c, ref, False).status_code == 409
        assert len(calls) == 1 and calls[0].endswith("/"+cid+("/replies" if ig else "/comments"))


@pytest.mark.parametrize("platform,method,extra", [
    ("facebook","comments","pages_manage_engagement"),
    ("instagram","comments","instagram_business_manage_comments"),
    ("instagram","facebook_comments","instagram_manage_comments")])
def test_mobile_permissions(monkeypatch, native_config, platform, method, extra):
    monkeypatch.setattr(inbox.membership, "_paid_staging", lambda: True)
    for key in ("META_APP_ID","META_APP_SECRET","INSTAGRAM_APP_ID","INSTAGRAM_APP_SECRET"):
        monkeypatch.setenv(key, "synthetic")
    native, *_ = sign_in()
    browser = TestClient(app)
    ticket = handoff(native, '/connect/'+platform+'?workspace=0', 'browser')
    path = '/mobile/browser/' + ticket + '?return_to_app=1'
    page = browser.get(path)
    assert 'Connect with comment access' in page.text
    proof = re.search(r'name="proof" value="([a-f0-9]+)"', page.text)[1]
    bridge = browser.post(path, data={"proof":proof,"method":method},follow_redirects=False)
    target = json.loads(re.search(r'location.replace\((.*?)\);',bridge.text)[1])
    location = browser.get(target, follow_redirects=False).headers["location"]
    assert extra in parse_qs(urlsplit(location).query)["scope"][0]
    assert extra not in social.meta_authorize_url("plain")
    assert extra not in social.instagram_authorize_url("plain")
