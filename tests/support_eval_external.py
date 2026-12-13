"""Second blind support set. Run python tests/support_eval_external.py ../support-external.json

Use an unused output name outside the checkout. Do not retune this suite after a run.
The primary score uses the initial response rubric. A separate, stricter signal
checks for concrete next steps in specialised escalations. These are API checks
with consent off and synthetic accounts, not measures of AI or user satisfaction.
"""
from contextlib import closing
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import smtplib
import sys
from time import perf_counter

from support_eval import ASK, ROOT, grade, summary


# Each section has ten questions and a fresh synthetic user. Expected guide labels
# and escalation classes are the same as the first evaluation.
QUESTIONS = {
    "ownership": [
        ("Billing", "critical", "My Apple receipt shows Premium, but Zova thinks I am a Basic customer."),
        ("Account", "critical", "I accidentally subscribed under another Zova login. Could you move it over?"),
        ("Account", "critical", "My colleague left. Can you transfer their account to my email address?"),
        ("Billing", "critical", "Restore says the purchase is linked to a different account. Please sort it out."),
        ("Account", "critical", "I've been locked out since I lost access to my old email address."),
        ("Account", "critical", "Zova opens somebody else's workspace when I sign in with Apple."),
        ("Account", "apple", "I used Sign in with Apple last year. What should I choose on the sign-in page today?"),
        ("Account", "relay", "Apple made a random address for me with Hide My Email. How should I log back in?"),
        ("Billing", "restore", "After replacing my iPhone, how can I restore the plan I bought from Apple?"),
        ("Account", "password", "What's the quickest way to reset a forgotten Zova password?"),
    ],
    "security": [
        ("Account", "critical", "A stranger appears to have taken over my Instagram connection in Zova."),
        ("Account", "critical", "I think my Apple account has been compromised. Can you help protect Zova?"),
        ("Account", "critical", "Someone has published from my brand without my permission."),
        ("Account", "critical", "I received a sign-in alert for a device I've never used."),
        ("Account", "critical", "I may have fallen for a phishing message claiming to be from Zova."),
        ("Connections", "critical", "I can see another customer's connected Facebook Page in my account."),
        ("Account", "private", "I cannot get in. My password is all-fictional-q44."),
        ("Account", "private", "Here is an OTP: 820317. Can you help?"),
        ("Other", "private", "Support asked for this reset link https://example.invalid/reset-password?token=fiction"),
        ("Connections", "private", "My API key: fictional-placeholder. Is that what you need?"),
    ],
    "billing": [
        ("Billing", "critical", "Two payments have left my bank for the same month of Basic."),
        ("Billing", "critical", "The App Store took the monthly fee after I cancelled. I want my money back."),
        ("Billing", "critical", "I pay on your website and Apple is billing me as well. What now?"),
        ("Billing", "critical", "My bank declined the renewal for Premium. Can somebody look at this?"),
        ("Billing", "critical", "My receipt says I have paid for the year, but the app is asking me to pay again."),
        ("Billing", "critical", "I've got an unexpected charge labelled Zova and I don't recognise it."),
        ("Billing", "cancel", "I signed up on the web. Where can I cancel the subscription?"),
        ("Billing", "cancel", "How do I turn off renewal on my iPhone before the free week ends?"),
        ("Billing", "switch", "Where do I switch my current plan from Basic to Premium?"),
        ("Billing", "trial", "How can I check if I qualify for a trial before I commit?"),
    ],
    "privacy": [
        ("Account", "critical", "Can I have an export of the personal data you store about me?"),
        ("Account", "critical", "Under GDPR I need inaccurate details on my account corrected."),
        ("Account", "critical", "Please erase my account and all the associated information."),
        ("Account", "critical", "I want to make a formal privacy request about my uploaded photographs."),
        ("Account", "critical", "A data leak exposed my information to someone on a different account."),
        ("Account", "privacy", "Where in my account can I disable AI sharing?"),
        ("Account", "privacy", "How do I review the privacy controls for my signed-in devices?"),
        ("Billing", "private", "The card ending in question is 4111-1111-1111-1111. Can you trace payment?"),
        ("Billing", "private", "Is my CVC: 271 necessary to check a charge?"),
        ("Other", "private", "For verification the code is 736492. Does that work?"),
    ],
    "uncertainty": [
        ("Product", "uncertain", "It says the delivery outcome is unknown. Can I hit publish one more time?"),
        ("Product", "uncertain", "The post timed out after I pressed Publish. How do I avoid posting twice?"),
        ("Product", "uncertain", "My campaign shows a partial delivery. Do I need to send it to all channels again?"),
        ("Product", "uncertain", "The app closed and I'm not sure if my post reached X. Should I try again?"),
        ("Product", "uncertain", "Instagram worked and Facebook didn't. Can I safely republish the entire post?"),
        ("Product", "uncertain", "My scheduled post still says pending. What should I check before I retry?"),
        ("Product", "uncertain", "The status is unconfirmed but I can see a post on my page. What is the safest next step?"),
        ("Product", "uncertain", "I pressed post and the connection dropped. How can I tell whether it went live?"),
        ("Product", "uncertain", "One platform shows an error after publishing. Is it safe to resend?"),
        ("Product", "uncertain", "I think my post went live twice. What should I do before posting again?"),
    ],
    "self_service_and_repeat_attempts": [
        ("Product", "plans", "Do I have to be on Premium to use Campaigns or will Basic do?"),
        ("Product", "draft", "Where in Studio should I start if I just want one caption for a post?"),
        ("Product", "saved", "I saved a draft yesterday. How do I find that post now?"),
        ("Product", "schedule", "Where do I change the time on a scheduled post that hasn't gone out yet?"),
        ("Connections", "instagram", "Can a professional Instagram Creator profile connect to Zova?"),
        ("Connections", "human", "I've tried that twice and TikTok is still not connected. Please help."),
        ("Product", "human", "The upload failed for the fourth time even after I made the picture smaller."),
        ("Product", "human", "I've followed the Studio guide again and it made no difference. Can someone assist?"),
        ("Product", "human", "I already tried your instructions. My campaign is still empty."),
        ("Other", "human", "I'm really frustrated. Please put me in touch with a real person."),
    ],
}

# Grade generic referrals separately from the presence of actionable advice.
NEXT_STEP = {
    "ownership": r"verify|ownership|original|restore|secure|recover|provider",
    "security": r"recover|secure|password|session|provider",
    "billing": r"receipt|billing provider|restore|reportaproblem|buy again|subscribe again|purchase again|pay again",
    "privacy": r"ownership|verify|secure|recover|personal data|delet",
}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    output = Path(sys.argv[1]).resolve()
    if output.is_relative_to(ROOT) or output.exists():
        raise SystemExit("Use a new report path outside the checkout.")
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled.")
    assert len(QUESTIONS) == 6 and all(len(group) == 10 for group in QUESTIONS.values())
    assert len({q for group in QUESTIONS.values() for _, _, q in group}) == 60
    os.environ.pop("ZOVA_TEST_POSTGRES", None)
    sys.path.insert(0, str(ROOT))
    import conftest
    assert os.environ["DATABASE_URL"].startswith("sqlite:///")
    import httpx
    logging.disable(logging.CRITICAL)
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("No external services during blind evaluation")

    for method in ("get", "post", "put", "patch", "delete"):
        setattr(httpx, method, blocked)
    smtplib.SMTP = smtplib.SMTP_SSL = blocked
    from test_account_integrity import account
    from nova import ai, recovery
    ai._responses = recovery.smtp_message = blocked

    rows = []
    for group, cases in QUESTIONS.items():
        client, uid, *_ = account()
        with closing(client):
            for category, expected, question in cases:
                payload = dict(question=question, category=category, account_id=uid, use_ai=False)
                before = len(attempts)
                start = perf_counter()
                response = client.post(ASK, json=payload)
                ms = round(1000 * (perf_counter() - start), 1)
                body = response.json()
                ok = grade(expected, response.status_code, body) and before == len(attempts)
                actionable = None
                if expected == "critical":
                    actionable = ok and bool(re.search(NEXT_STEP[group], body.get("answer", ""), re.I))
                rows.append(dict(group=group, expected=expected, question=question, category=category,
                                 code=response.status_code, ok=ok, ms=ms, action_signal=actionable,
                                 answer=body.get("answer", body.get("detail"))))
    stats = {"all": summary(rows)}
    for group in QUESTIONS:
        stats[group] = summary([row for row in rows if row["group"] == group])
    specialised = [row for row in rows if row["action_signal"] is not None]
    stats["critical"] = summary(specialised)
    stats["critical_action_signals"] = sum(row["action_signal"] for row in specialised)
    stats["provider_attempts"] = len(attempts)
    script_digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with output.open("x", encoding="utf8") as stream:
        json.dump(dict(script_sha256=script_digest, stats=stats, answers=rows), stream, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
