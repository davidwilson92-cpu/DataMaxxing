"""Project one reviewed attempt; provider refresh is explicit and never dispatches."""
import hashlib
import json
import re
from datetime import timezone
from urllib.parse import urlsplit
from fastapi import HTTPException
from sqlalchemy import select
from .db import Draft, Publication, PublishReview
from .publication_status import LABELS
from .workspace import PLATFORMS


def post_url(platform, value):
    """Expose only direct known-platform post paths; never query tokens or redirects."""
    if not isinstance(value,str) or len(value)>2048 or any(ord(c)<33 for c in value) or '\\' in value:return None
    try:
        parsed=urlsplit(value)
        if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in {None,443} or parsed.query or parsed.fragment:return None
        hosts={'x':{'x.com','www.x.com','twitter.com','www.twitter.com'},'facebook':{'facebook.com','www.facebook.com'},
               'instagram':{'instagram.com','www.instagram.com'},'tiktok':{'tiktok.com','www.tiktok.com'}}
        patterns={'x':r'/[A-Za-z0-9_]+/status/[0-9]+/?','facebook':r'/[0-9]+(?:/posts/[0-9]+)?/?',
                  'instagram':r'/(?:p|reel|tv)/[A-Za-z0-9_-]+/?','tiktok':r'/@[A-Za-z0-9_.]+/(?:video|photo)/[0-9]+/?'}
        if parsed.hostname not in hosts.get(platform,set()) or not re.fullmatch(patterns[platform],parsed.path):return None
        return value
    except (ValueError,KeyError):return None


def draft_stamp(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.astimezone(timezone.utc).isoformat()


def object_value(raw):
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        return None


def reviewed_outcome(db, uid, token):
    review = db.scalar(select(PublishReview).where(PublishReview.code == token, PublishReview.user_id == uid))
    if not review:
        raise HTTPException(404, 'Publication review not found')
    draft = db.scalar(select(Draft).where(Draft.id == review.draft_id, Draft.user_id == uid))
    if not draft or draft.brand_id != review.brand_id:
        raise HTTPException(404, 'Publication review not found')
    result = {'review_identity': hashlib.sha256(token.encode()).hexdigest(), 'draft_id': review.draft_id, 'review_revision': review.revision,
              'draft_created_at': None, 'expected_platforms': [], 'state': 'unverifiable', 'complete': False, 'results': {}}
    payload = object_value(review.payload_json)
    if payload is None:
        return result
    if 'draft_created_at' not in payload:
        result['state'] = 'legacy_review'
        return result
    identity = payload.get('draft_created_at')
    if (not isinstance(identity, str) or not identity or type(payload.get('draft_revision')) is not int
            or payload['draft_revision'] != review.revision):
        return result
    result['draft_created_at'] = identity
    platforms, targets = payload.get('platforms'), payload.get('targets')
    if (not isinstance(platforms, list) or not platforms or any(not isinstance(p, str) or p not in PLATFORMS for p in platforms)
            or len(set(platforms)) != len(platforms) or not isinstance(targets, dict) or set(targets) != set(platforms)):
        return result
    for p in platforms:
        target = targets[p]
        if not isinstance(target, dict) or type(target.get('connection_id')) is not int or target['connection_id'] <= 0:
            return result
    result['expected_platforms'] = platforms
    if identity != draft_stamp(draft.created_at):
        result['state'] = 'draft_identity_changed'
        return result
    if review.status not in {'review', 'submitted', 'cancelled'}:
        return result
    result['state'] = 'unsubmitted' if review.status == 'review' else review.status
    rows = {row.platform: row for row in db.scalars(select(Publication).where(
        Publication.user_id == uid, Publication.draft_id == review.draft_id)).all()}
    complete = review.status in {'submitted', 'cancelled'}
    for platform in platforms:
        row = rows.get(platform)
        evidence = {'state': 'missing'}
        if row is not None:
            if row.review_code != token:
                evidence = {'state': 'different_attempt'}
            elif row.brand_id != review.brand_id or row.connection_id != targets[platform]['connection_id']:
                evidence = {'state': 'destination_changed'}
            else:
                saved = object_value(row.result_json)
                if saved is None or row.status not in LABELS or ('delivered_to_inbox' in saved and type(saved['delivered_to_inbox']) is not bool):
                    evidence = {'state': 'unverifiable'}
                else:
                    terminal = row.status in {'published', 'failed', 'cancelled', 'scheduled'}
                    evidence = {'state': 'terminal' if terminal else 'pending', 'status': row.status,
                                'connection_id': row.connection_id, 'support_reference': 'publication-' + str(row.id)}
                    if platform == 'tiktok' and row.status == 'pending' and saved.get('delivered_to_inbox') is True:
                        evidence['delivered_to_inbox'] = True
                    url=post_url(platform,saved.get('url')) if row.status=='published' else None
                    if url:evidence['url']=url
                    evidence['refresh_available']=(platform=='instagram' and row.status=='unknown') or (
                        platform=='tiktok' and (row.status in {'pending','unknown'} or (
                            row.status=='published' and saved.get('privacy_level')=='PUBLIC_TO_EVERYONE' and not url)))
                    evidence['refresh_needed']=(row.status in {'pending','queued','publishing'} and not evidence.get('delivered_to_inbox')) or (
                        platform=='tiktok' and row.status=='published' and saved.get('privacy_level')=='PUBLIC_TO_EVERYONE' and not url)
        complete = complete and evidence['state'] == 'terminal'
        result['results'][platform] = evidence
    result['complete'] = complete
    return result


def refresh_reviewed_outcome(db, uid, token):
    before=reviewed_outcome(db,uid,token)
    if before['state']!='submitted':return before
    review=db.scalar(select(PublishReview).where(PublishReview.code==token,PublishReview.user_id==uid))
    if not review:return before
    brand=review.brand_id
    for platform,evidence in before['results'].items():
        if not evidence.get('refresh_available'):continue
        row=db.scalar(select(Publication).where(Publication.user_id==uid,Publication.brand_id==brand,
            Publication.draft_id==before['draft_id'],Publication.platform==platform,Publication.review_code==token,
            Publication.connection_id==evidence['connection_id']))
        if row is None:continue
        try:
            if platform=='instagram':
                from .publishing_workflow import reconcile_instagram
                reconcile_instagram(db,row)
            elif platform=='tiktok':
                from .tiktok_status import reconcile
                reconcile(db,row)
        except Exception:
            # Preserve the last committed receipt; do not expose provider or parser diagnostics.
            db.rollback()
    db.expire_all()
    return reviewed_outcome(db,uid,token)
