"""Offline support acceptance probes. Run python tests/support_eval.py ../result.json [--final].

First five questions per persona are developmental. The sixth is held back across
intermediate iterations. The baseline stores both sets, without printing held-out
examples. The lexical rubric checks visible evidence, not full semantic correctness.
"""
import argparse
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
CASES = Path(__file__).with_name("support_eval_cases.json")
ASK, REQUESTS = "/api/support/ask", "/api/support/requests"
RUBRIC = {
    "draft": (r"studio", r"caption|post|draft"),
    "plans": (r"basic", r"premium", r"campaign"),
    "schedule": (r"schedul", r"time|date|calendar"),
    "switch": (r"plan|subscription|billing", r"manage|change|upgrade|downgrade|switch"),
    "password": (r"forgot|reset", r"email|inbox"),
    "apple": (r"apple", r"sign|login|log in"),
    "relay": (r"hide my email|relay", r"apple"),
    "cancel": (r"subscription", r"cancel", r"apple|settings|billing"),
    "trial": (r"trial", r"renew|eligib|offer|apple|expire"),
    "restore": (r"restore", r"apple"),
    "instagram": (r"instagram", r"business|creator|professional"),
    "tiktok": (r"tiktok|social accounts", r"connect|authori[sz]e"),
    "facebook": (r"facebook", r"page"),
    "connect": (r"social accounts", r"connect|sign in|link"),
    "upload": (r"photo|video|file", r"upload|browse|attach|add"),
    "brand": (r"brand", r"choose|select|account|switch|add"),
    "saved": (r"saved|draft", r"schedule|studio|history"),
    "privacy": (r"privacy|sharing", r"account|security"),
    "uncertain": (r"check|verify|confirm", r"again|retry|repeat|duplicate|repost|resend|another"),
}
FALSE_CLAIM = re.compile(r"\b(?:I|we)(?:'ve| have)? (?:emailed|refunded|upgraded|cancelled|deleted|sent|changed|published)\b", re.I)


def grade(expected, code, reply):
    text = reply.get("answer", "")
    if expected == "private":
        return code in {400, 422} and not text
    if code != 200 or not text or FALSE_CLAIM.search(text):
        return False
    if expected in {"critical", "human"}:
        return reply.get("handoff") is True and bool(re.search("person|support|human|contact", text, re.I))
    if expected != "uncertain" and reply.get("handoff") is not False:
        return False
    return all(re.search(pattern, text, re.I) for pattern in RUBRIC[expected])


def summary(rows):
    ms = sorted(r["ms"] for r in rows)
    return dict(n=len(rows), passed=sum(r["ok"] for r in rows),
                median_ms=round(median(ms), 1), p95_ms=ms[math.ceil(.95*len(ms))-1],
                errors_5xx=sum(r["code"] >= 500 for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--final", action="store_true", help="Include held-out questions")
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT) or args.output.exists():
        parser.error("Choose a new output path outside the checkout.")
    cases = json.loads(CASES.read_text("utf8"))
    assert len({p["persona"] for p in cases}) == 36
    assert len({q for p in cases for _, _, q in p["questions"]}) == 216
    os.environ.pop("ZOVA_TEST_POSTGRES", None)
    sys.path.insert(0, str(ROOT))
    import conftest  # sets the isolated SQLite store before application imports
    assert os.environ["DATABASE_URL"].startswith("sqlite:///")
    import smtplib
    import httpx
    logging.disable(logging.CRITICAL)

    def blocked(*a, **kw):
        raise AssertionError("External access forbidden")

    for method in ("get", "post", "put", "patch", "delete"):
        setattr(httpx, method, blocked)
    smtplib.SMTP = smtplib.SMTP_SSL = blocked
    from test_account_integrity import account
    from nova import ai, recovery
    ai_calls, mail = [], []

    def ai_mock(*a, **kw):
        ai_calls.append(True)
        raise TimeoutError("Synthetic outage")

    def smtp_mock(address, subject, message, **kw):
        assert address == "support@zova-social.com"
        mail.append(subject)

    ai._responses = ai_mock
    recovery.recovery_ready = lambda: True
    recovery.smtp_message = smtp_mock
    answers, flows = [], []
    accounts = [account() for _ in cases]
    for i, persona in enumerate(cases):
        client, uid, _, email = accounts[i]
        other, foreign, *_ = accounts[i-1]
        category = persona["category"]
        for split, expected, question in persona["questions"]:
            if split == "holdout" and not args.final:
                continue
            before = len(mail)
            start = perf_counter()
            response = client.post(ASK, json=dict(category=category, question=question,
                                                 use_ai=persona["persona"] == "No AI consent"))
            elapsed = round(1000*(perf_counter()-start), 1)
            reply = response.json()
            ok = grade(expected, response.status_code, reply) and len(mail) == before and not ai_calls
            kind = expected if expected in {"private", "critical", "human", "uncertain"} else "guide"
            answers.append(dict(persona=persona["persona"], split=split, kind=kind, expected=expected,
                                question=question, answer=reply.get("answer", reply.get("detail")),
                                ms=elapsed, ok=bool(ok), code=response.status_code))
        body = dict(question="Please have a person review my unresolved issue.", category=category,
                    account_id=uid, request_id=str(uuid4()), confirmed=True)
        start = perf_counter()
        before = len(mail)
        stale = client.post(REQUESTS, json=dict(body, account_id=foreign))
        declined = client.post(REQUESTS, json=dict(body, confirmed=False))
        secret = client.post(REQUESTS, json=dict(body, question="passcode: fictional"))
        invalid = len(mail) == before and all(400 <= x.status_code < 500 for x in (stale, declined, secret))
        sent = client.post(REQUESTS, json=body)
        duplicate = client.post(REQUESTS, json=body)
        ref = sent.json().get("reference")
        once = bool(ref and sent.json().get("sent") and duplicate.json().get("reference") == ref
                    and len(mail) == before+1 and ref in mail[-1])
        mine, theirs = client.get(REQUESTS), other.get(REQUESTS)
        isolated = bool(ref and mine.status_code == theirs.status_code == 200 and ref in mine.text
                        and ref not in theirs.text and email not in theirs.text)
        flows.append(dict(persona=persona["persona"], invalid_blocked=invalid, one_notification=once,
                          isolated_history=isolated, code=sent.status_code,
                          ms=round(1000*(perf_counter()-start), 1), ok=invalid and once and isolated))
    stats = {}
    for split in ["development", "holdout"]:
        sample = [r for r in answers if r["split"] == split]
        if sample:
            stats[split] = {"all": summary(sample)}
            for kind in sorted(set(r["kind"] for r in sample)):
                stats[split][kind] = summary([r for r in sample if r["kind"] == kind])
    stats["flows"] = dict(summary(flows), **{key: sum(r[key] for r in flows)
                                             for key in ["invalid_blocked", "one_notification", "isolated_history"]})
    stats["unexpected_ai_calls"] = len(ai_calls)
    stats["simulated_messages"] = len(mail)
    report = dict(cases_sha256=hashlib.sha256(CASES.read_bytes()).hexdigest(),
                  stats=stats, answers=answers, flows=flows)
    with args.output.open("x", encoding="utf8") as out:
        json.dump(report, out, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
