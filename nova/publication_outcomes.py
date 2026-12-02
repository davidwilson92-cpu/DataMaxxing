"""Read stored evidence for one reviewed attempt; never dispatch, retry or reconcile providers."""
import hashlib
import json
from datetime import timezone
from fastapi import HTTPException
from sqlalchemy import select
from .db import Draft, Publication, PublishReview
from .publication_status import LABELS
from .workspace import PLATFORMS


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
        complete = complete and evidence['state'] == 'terminal'
        result['results'][platform] = evidence
    result['complete'] = complete
    return result
