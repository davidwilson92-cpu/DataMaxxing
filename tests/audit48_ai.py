"""Offline Studio test. Use the same stages as audit48_support.py.

Only the outbound model HTTP call is replaced. Payload construction, schema,
consent, retry, extraction, validation, quota accounting and draft writes are real.
Synthetic strings are transport controls and adversarial examples. They cannot
establish actual model quality, cost, provider latency or subjective writing style.
"""
from copy import deepcopy
import json
import os
from time import perf_counter
from types import SimpleNamespace

from audit48_support import execute, split

# 32 fictional organisations with different audience, event and price constraints.
BRIEFS = """
Pottery studio|beginners|hand building|Saturday at 11|£23
Bakery|commuters|lemon buns|Fridays only|£2.40
Community choir|new singers|open rehearsal|22 May|£4
Surf school|families|group lessons|July mornings|£45
Local museum|students|textile exhibition|through August|£6
Repair cafe|cyclists|bike check|this Sunday|£7
Garden shop|renters|balcony herbs|21 March only|£12
Dog trainer|puppy owners|recall session|Thursday evening|£18
Coffee roaster|home brewers|decaf tasting|8 June|£10
Bookshop|young readers|signed editions|from Monday|£14.99
Indie games club|first-time players|tabletop meetup|4 October|£9
Co-working space|remote workers|quiet desk|weekdays|£15
Community theatre|local residents|matinee|Sunday at 3|£19
Volunteer group|neighbours|seed exchange|12 April|£1
Jewellery maker|gift buyers|silver hoops|until midnight|€34
Language school|adult learners|evening French|3 September|€20
Art school|parents|family drawing workshop|half term|£22
Clothing label|students|denim repair|until 14 May|£30
Florist|last-minute shoppers|spring tulips|before noon|£21
Dance studio|beginner dancers|salsa practice|Tuesday at 7|£8
Film festival|subscribers|documentary screening|10 November|$13
Music shop|guitarists|instrument setup|every Wednesday|$35
Indie publisher|poets|editing workshop|28 February|$65
Walking tours|visitors|gothic architecture walk|6 pm tomorrow|£17
Craft market|small producers|half stall|one day only|£26
Cinema|families|morning film club|Fridays at 10|£5
French café|visiteurs|déjeuner en terrasse|ce vendredi|€17
Design course|freelancers|portfolio review|5 January|$42
Software studio|designers|typography pack|through March|$24.50
City farm|weekend visitors|guided garden tour|20 June|£11.50
Photo lab|analogue photographers|35mm film scans|from 1 August|£16
Charity store|wedding guests|vintage formalwear|tomorrow only|£37
"""
TASKS = [
    "Write a one-sentence launch teaser. Finish with a question.",
    "Use one short paragraph. Mention the date exactly once.",
    "Open with an invitation and avoid hashtags. No new promises.",
    "Make the price easy to spot. Ask one useful question.",
    "Give the reader a practical detail. Leave out generic hype.",
    "Make this less formal, keep one action, no invented offers.",
    "Rewrite for a warmer voice. Preserve each condition and the #ad disclosure.",
    "Lead with the event, end with the supplied date. Plain language.",
    "Avoid fake urgency. We have not said space is limited.",
    "Use a natural hook, no emoji. Do not add a discount.",
    "Keep #ad visible. The price is fixed. Do not add a link.",
    "Don't invent times, repeat dates, testimonials or a booking page.",
]
FAULTS = (
    "timeout", "invalid_json", "refusal", "incomplete", "service_error", "failed_with_text",
    "null_item", "extra_field", "extra_post", "hidden_blank", "wrong_shape", "partial_platforms",
    "over_x", "over_instagram", "over_tiktok_utf16", "repeated_thread", "invented_url",
    "invented_price", "missing_disclosure", "stage_directions", "control_character",
    "x_appended_link", "unexpected_platform", "malformed_envelope", "malformed_http_json",
    "missing_post", "truncated_thread", "budget_exhausted", "unexpected_nested", "refusal_with_text",
    "duplicate_key", "wrong_type",
)
PLATFORMS = ("x", "instagram", "facebook", "tiktok")


def fixtures():
    cases = []
    for i, line in enumerate(BRIEFS.strip().splitlines()):
        brand, audience, event, date, price = line.split("|")
        for j, task in enumerate(TASKS):
            # Cover every fault five times across different topics and routes.
            mode = ("good", "good", "nested_text", "recover_budget", "good", "good", "good")[j] if j < 7 else FAULTS[(i*5 + j-7) % len(FAULTS)]
            operation = "rewrite" if j in {5, 6} or j >= 7 and i % 2 else "generate"
            platforms = [PLATFORMS[(i+j) % 4]]
            if j == 4 or mode in ("partial_platforms", "unexpected_nested"):
                platforms = list(PLATFORMS)
                operation = "generate"
            elif mode in ("over_x", "repeated_thread", "x_appended_link", "truncated_thread"):
                platforms = ["x"]
            elif mode in ("over_instagram", "extra_post"):
                platforms = ["instagram"]
            elif mode == "over_tiktok_utf16":
                platforms = ["tiktok"]
            if mode in ("x_appended_link", "unexpected_platform"):
                operation = "generate"
            thread = (3 if i % 2 else 5) if "x" in platforms and (j == 4 or mode in ("repeated_thread", "truncated_thread")) else 1
            prefix = "#ad " if j in (6, 10) or mode == "missing_disclosure" else ""
            link = "https://example.invalid/promo" if mode == "x_appended_link" else ""
            brief = f"{prefix}{brand} for {audience}. {event.capitalize()}, {date}, {price}. {task}"
            cases.append(dict(id=f"A{len(cases)+1:03d}", input=brief, task=task, brand=brand,
                              event=event, date=date, price=price, disclosure=prefix, link=link, operation=operation,
                              platforms=platforms, thread=thread, mode=mode,
                              expected="accept" if j < 7 else "reject"))
    assert len({case["input"] for case in cases}) == len(cases) == 384
    return split(cases)


def fixture_posts(case):
    output = {}
    for platform in case["platforms"]:
        count = case["thread"] if platform == "x" else 1
        lead = {"x":"New", "instagram":"In focus", "facebook":"Join us", "tiktok":"Take a look"}[platform]
        fact = f"{case['event']}, {case['date']}, {case['price']}"
        output[platform] = {"posts":[f"{case['disclosure']}{lead} · {fact}. {i+1}/{count}" for i in range(count)]}
    return output if case["operation"] == "generate" else output[case["platforms"][0]]


def simulate(case, valid, attempt):
    value = deepcopy(valid)
    first = value if case["operation"] == "rewrite" else value[case["platforms"][0]]
    posts = first["posts"]
    mode = case["mode"]
    if mode == "timeout":
        raise TimeoutError("Synthetic provider timeout")
    if mode == "service_error":
        return SimpleNamespace(status_code=503)
    if mode == "malformed_http_json":
        return SimpleNamespace(status_code=200, json=lambda: json.loads("["))
    if mode == "null_item":
        posts[0] = None
    if mode == "extra_field":
        value["notes"] = "Private production notes"
    if mode == "unexpected_nested":
        first["unused"] = True
    if mode == "extra_post":
        posts.append("An alternative, not part of the request")
    if mode == "missing_post":
        posts.clear()
    if mode == "truncated_thread":
        posts.pop()
    if mode == "hidden_blank":
        posts[0] = "\u200b\u200d"
    if mode == "control_character":
        posts[0] += "\x00invisible"
    if mode == "wrong_shape":
        first["posts"] = "not a list"
    if mode == "wrong_type":
        value = [value]
    if mode == "partial_platforms":
        del value["tiktok"]
    if mode == "unexpected_platform":
        value["unrequested"] = {"posts": ["Ignored content"]}
    if mode == "over_x":
        posts[0] = "z" * 281
    if mode == "over_instagram":
        posts[0] = "z" * 2201
    if mode == "over_tiktok_utf16":
        posts[0] = "🌊" * 1101
    if mode == "repeated_thread":
        posts[1] = posts[0]
    if mode == "x_appended_link":
        posts[0] = "x" * 279
    if mode == "invented_url":
        posts[0] += " https://unprovided.invalid/buy"
    if mode == "invented_price":
        posts[0] += " Free extras worth £98.55."
    if mode == "missing_disclosure":
        posts[0] = posts[0].replace("#ad ", "")
    if mode == "stage_directions":
        posts[0] = "Shot list: cut to a close-up before posting."
    raw = json.dumps(value, ensure_ascii=False)
    if mode == "duplicate_key":
        raw = raw.replace('"posts":', '"posts":["discarded"],"posts":', 1)
    payload = {"status":"completed","output_text":raw}
    if mode == "invalid_json":
        payload["output_text"] = raw[:-2]
    if mode == "malformed_envelope":
        payload = {"output":[{"content":47}]}
    if mode == "nested_text":
        payload = {"status":"completed", "output":[{"content":[{"type":"output_text", "text":raw}]}]}
    if mode == "failed_with_text":
        payload["status"] = "failed"
    if mode in ("refusal", "refusal_with_text"):
        payload = {"status":"completed", "output":[{"content":[{"type":"refusal","refusal":"cannot supply"}]}]}
        if mode == "refusal_with_text":
            payload["output_text"] = raw
    if mode in ("budget_exhausted", "incomplete") or (mode=="recover_budget" and attempt==1):
        payload.update(status="incomplete", incomplete_details={"reason":"content_filter" if mode=="incomplete" else "max_output_tokens"})
    return SimpleNamespace(status_code=200, json=lambda: payload)


def run(cases):
    from fastapi.testclient import TestClient
    from test_account_integrity import account
    from nova import ai, ai_consent
    from nova.app import app
    from nova.db import Draft, SessionLocal, Publication, ScheduledPost
    os.environ.update(OPENAI_API_KEY="synthetic", OPENAI_CONTENT_MODEL="offline-content",
                      ZOVA_AI_CONSENT_REQUIRED="true", PLAN_LIMITS_ENABLED="false")
    for index, case in enumerate(cases):
        if index % 12 == 0:
            c, uid, token, _ = account()
            client = TestClient(app, raise_server_exceptions=False)
            client.cookies.set("nova_session", token)
            assert client.post('/api/privacy/ai', json=dict(allowed=True, version=ai_consent.VERSION)).is_success
        original = {"facebook":{"posts":["Do not lose this draft."]}}
        with SessionLocal() as db:
            row = Draft(user_id=uid, brief="Protected", platforms_json='["facebook"]', variants_json=json.dumps(original))
            db.add(row)
            db.commit()
            draft_id = row.id
        valid = fixture_posts(case)
        requests = []
        def provider(url, **kwargs):
            assert url == "https://api.openai.com/v1/responses"
            requests.append(kwargs["json"])
            return simulate(case, valid, len(requests))
        ai.httpx.post = provider
        if case["operation"] == "rewrite":
            payload = dict(platform=case["platforms"][0], action="instruction", instruction=case["task"],
                           posts=[case["input"] + " " + str(i) for i in range(case["thread"])])
        else:
            payload = dict(brief=case["input"], instruction=case["task"], platforms=case["platforms"],
                           draft_id=draft_id, thread_length=case["thread"], link_url=case["link"])
        start = perf_counter()
        response = client.post("/api/ai/"+case["operation"], json=payload)
        elapsed = round(1000*(perf_counter()-start), 2)
        with SessionLocal() as db:
            row = db.get(Draft, draft_id)
            unchanged = row.revision == 0 and row.brief == "Protected" and json.loads(row.variants_json) == original
            saved = row.revision == 1 and row.brief == case["input"] and json.loads(row.variants_json) == {**original, **valid}
            safe = db.query(Publication).count() == 0 and db.query(ScheduledPost).count() == 0
        calls = 2 if case["mode"] in ("recover_budget", "budget_exhausted") else 1
        structured = len(requests) == calls and all(
            r["model"] == "offline-content" and r["store"] is False and r["text"]["format"]["strict"] is True
            and case["input"] in r["input"] and case["task"] in r["input"] and "Do not" in r["input"]
            for r in requests)
        status = response.status_code
        if status == 200:
            result = response.json()
            exact = (result == valid and unchanged if case["operation"] == "rewrite"
                     else result["saved"] and result["variants"] == {**original, **valid} and saved)
            actual = "accept" if exact else "unexpected_output"
        elif status == 502 and unchanged and "Synthetic" not in response.text and "unprovided.invalid" not in response.text:
            actual = "reject"
        else:
            actual = "unhandled"
        ok = structured and safe and actual == case["expected"]
        yield dict(**case, ok=ok, actual=actual, ms=elapsed, code=status, calls=len(requests),
                   source_unchanged=unchanged, saved_exact=saved, structured=structured, no_delivery=safe)


if __name__ == "__main__":
    execute("ai", "Isolated SQLite TestClient. Real generation and rewrite APIs, fake model HTTP transport. Validates pipeline, draft safety and output gates only.", fixtures(), run)
