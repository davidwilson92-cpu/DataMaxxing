"""Explainable inbox triage. Ranking never calls a model or authorises a reply."""
import json
import re
import time
from collections import Counter

from sqlalchemy import select

from .db import Strategy

# Keep these independent from captions, which are public copy rather than strategy.
STOP = set("""which what when would those could these them have with from this there does your that
more brand grow reach increase build awareness help about people audience content please sales
want need make like should where here their products through social media comments customers
post posts engagement only also local good most many much into just some offer""".split())
CARE = re.compile(r"\b(angry|complaint|refund\w*|broken|unhappy|missing|damaged|disappointed|charged twice|"
                  r"wrong (?:item|size|order)|(?:never|hasn.t|haven.t|not) (?:arrived|received|working|delivered)|"
                  r"(?:order|parcel|delivery) (?:is |was )?late|still waiting|unsafe|scam|fraud|"
                  r"can.t log in|allerg\w*|stolen|unauthori[sz]ed|charg(?:ed|ing) (?:me |us )?twice|"
                  r"privately|private (?:message|chat|details)|(?:can|could|please|may) (?:i |we |you )?dm|"
                  r"my (?:order|payment|refund|booking|parcel|delivery)|contact support|still no reply)\b")
SPAM = re.compile(r"\b(follow (?:me|back)|follow for follow|f4f|promote (?:it|on|this)|send (?:it|this|pic|post) (?:to|on)|"
                  r"(?:buy|get|free) (?:more )?(?:followers|likes)|giveaway winner|crypto profits?|dm (?:it|us|me) for promo)\b")
PRIVATE = re.compile(r"\b\S+@\S+\.\w+|\+?\d[\d ()-]{6,}\d|\b(?:my )?(?:order|reference|ticket)\s*(?:number|no\.?|#)?\s*[\da-z-]*\d{3}")
SALE = re.compile(r"\b(price\w*|costs?|how much|book(?:ing)?s?|buy|ordering|available|availability|"
                  r"in stock|restock|discount|shipping|do you ship|delivery|quote|sign up|reserve|"
                  r"where (?:can|do) i (?:get|find)|place an order|can i order|pre.?order|can i join|"
                  r"(?:any|still|have|more|there) (?:free )?(?:spaces?|places?|seats?|slots?|tickets?)|"
                  r"(?:spaces?|places?|seats?|slots?|tickets?) (?:left|remaining)|waiting list|"
                  r"(?:accept|taking) (?:new )?(?:clients|bookings)|pricing|signing up)\b")
DISCUSSION = re.compile(r"\b(how (?:do|did|can|would|to)|why|what.s the difference|which|recommend\w*|"
                        r"any tips|advice|explain|compare|versus|tutorial|beginners?|accessible|accessibility)\b")
ADVOCACY = re.compile(r"\b(i.ve|i have|i|we|our team|my team) (?:just )?(?:shared|recommended|tried|used|visited|attended|made|learned|learnt)\b")
GROWTH = re.compile(r"\b(reach|community|engagement|awareness|educat\w*|followers|visibility|conversation\w*|shares?)\b")
CONVERT = re.compile(r"\b(revenue|sell|sales|leads?|bookings?|enquir\w*|inquir\w*|convert\w*|conversion\w*|signups?|orders?)\b")
QUESTION = re.compile(r"\b(?:how|what|where|which|when|who|can|could|would|does|do|is|are)\b")
BARE = re.compile(r"(?:(?:great|wow|nice|love|amazing|awesome|beautiful|thanks|thank|you|it|this|cool|so|very|much|i|that|one|post|perfect|fab|yes|ok)\s*)+")


def strategy_for(db, uid, brand):
    raw = db.scalar(select(Strategy.confirmed_json).where(Strategy.user_id == uid, Strategy.brand_id == brand))
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: data[k].strip() for k in ("goal", "themes", "offer", "audience", "content_direction", "avoid")
            if isinstance(data.get(k), str) and data[k].strip()}


def terms(text):
    return {w.removesuffix("s") if len(w) > 4 else w for w in re.findall(r"[^\W\d_]{4,}", text.casefold())
            if w not in STOP}


def category(text):
    text = text.casefold().replace("’", "'")
    if CARE.search(text) or PRIVATE.search(text):
        return "Needs care"
    if SPAM.search(text):
        return "Promotion"
    if SALE.search(text):
        return "Enquiry"
    if "?" in text or DISCUSSION.search(text):
        return "Question"
    return "Comment"


def assess(item, strategy, now):
    """Internal weights express preference, never a forecast of reach."""
    raw = item["text"].casefold().replace("’", "'")
    text = re.sub(r"https?://\S+|@\w+", "", raw)
    words = re.findall(r"\w+", text)
    kind = category(raw)
    if kind == "Needs care":
        return 0, "Review privately. Acknowledge the concern without repeating personal details."
    if item.get("answered"):
        return 0, "Your account already replied in this thread."
    if kind == "Promotion" or "http://" in raw or "https://" in raw:
        return 0, "Check before engaging. This may be promotional."
    if not words or (len(words) < 9 and BARE.fullmatch(" ".join(words))):
        return 0, "A reaction is enough. There’s no clear question."
    if now - item["time"] > 7 * 86400:
        return 0, "Older conversation. Check whether an answer is still useful."
    question = kind == "Question" and (
        ("?" in text and len(words) >= 3 and QUESTION.search(text))
        or re.search(r"\b(how (?:do|did|can|would|to)|why|what.s the difference|which|any tips|can you|could you)\b", text)
        or ("?" in text and DISCUSSION.search(text)))
    enquiry = kind == "Enquiry" and (
        "?" in text or re.search(r"\b(how much|can i|do you|need|want|where|please|interested|any|looking for)\b", text)
        or text.strip() in {"price", "cost", "availability", "pricing"})
    advocates = ADVOCACY.search(text) and len(words) >= 6
    if re.search(r"\b(?:best|greatest|coolest|cutest|most amazing)\b.{0,35}\bever\b", text):
        return 0, "This looks like praise. A reaction may be enough."
    if not (question or enquiry or advocates):
        return 0, "No clear question or next step. Reply only if you can add something useful."
    topic = terms(text)
    match = terms(" ".join(strategy.get(k, "") for k in ("themes", "offer", "goal", "audience", "content_direction")))
    direct = topic & match
    contextual = terms(item["post"]) & match
    goal = strategy.get("goal", "").casefold()
    if topic & terms(strategy.get("avoid", "")):
        return 0, "Touches a topic your strategy flags to avoid. Review before engaging."
    if enquiry:
        base = 58
        why = "Buying question. A clear answer could help others decide."
        if CONVERT.search(goal):
            base += 22
            why = "Fits your sales goal. Answer the buying question and give one clear next step."
    elif advocates and not question:
        base = 46
        why = "First-hand experience. Ask what worked so other readers can learn from it."
    else:
        base = 48 if DISCUSSION.search(text) else 36
        why = "A useful public answer could help others with the same question."
    if not enquiry and GROWTH.search(goal):
        base += 16
        why = "Fits your reach goal. Share a practical answer others can use." if question else (
            "Fits your community goal. Invite them to share what helped.")
    if direct or contextual:
        base += 18 if direct else 9
        why += " Matches a brand topic." if direct else " The post fits your strategy."
    likes = item.get("likes")
    if type(likes) is int and likes > 0:
        base += min(12, likes * 3)
        why += f" {likes} {'like' if likes == 1 else 'likes'} on this comment."
    if now - item["time"] > 48 * 3600:
        base -= 12
    return base, why


def priorities(items, strategy):
    now = time.time()
    # Count repeated questions once per account and post. Never count reactions as questions.
    def group(item):
        return (item["platform"], item["account"], item.get("post_id", item["cid"]),
                " ".join(re.findall(r"\w+", item["text"].casefold())))
    counts = Counter(group(item) for item in items.values())
    decisions = {}
    for key, item in items.items():
        score, why = assess(item, strategy, now)
        if score and counts[group(item)] > 1:
            score += 8
            why += " This question came up more than once."
        decisions[key] = dict(weight=score, reason=why, group=group(item))
    return decisions


def annotate(rows, decisions):
    seen = set()
    handled = {decisions[row["id"]]["group"] for row in rows
               if row["delivery"] != "ready" or row.get("answered")}
    for row in sorted(rows, key=lambda r: (-decisions[r["id"]]["weight"], -r["time"], r["id"])):
        detail = decisions[row["id"]]
        if row["resolved"] or row["delivery"] != "ready":
            continue
        row["reason"] = detail["reason"]
        if detail["weight"] < 45:
            continue
        if detail["group"] in handled:
            row["reason"] = "A matching question on this post was already handled. Check the thread first."
            continue
        if detail["group"] in seen:
            row["reason"] = "Repeated question. One public answer may cover both."
            continue
        seen.add(detail["group"])
        row["rank"] = len(seen)
