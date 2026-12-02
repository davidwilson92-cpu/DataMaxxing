"""Reconcile existing receipts only. This module never creates a post."""
import json
import re
from datetime import datetime, timedelta
from sqlalchemy import update
from .db import Publication, Activity, ScheduledPost, PublishReview, utcnow
from .social import selected_connection, resolve_tiktok_post


def reconcile(db, item):
    if item.platform != 'tiktok' or item.status not in {'pending', 'published', 'unknown'}:
        return
    stored = json.loads(item.result_json or '{}')
    if not stored.get('post_id') or stored.get('url'):
        return
    if item.status == 'published' and stored.get('privacy_level') != 'PUBLIC_TO_EVERYONE':
        return
    checked = stored.get('status_checked_at')
    if checked and datetime.fromisoformat(checked) > utcnow() - timedelta(seconds=15):
        return
    previous = item.result_json
    stored['status_checked_at'] = utcnow().isoformat()
    claimed_status = item.status
    claimed_review = item.review_code
    claimed_json = json.dumps(stored)
    owner,brand,draft_id,connection_id=item.user_id,item.brand_id,item.draft_id,item.connection_id
    claimed = db.execute(update(Publication).where(
        Publication.id == item.id, Publication.status == claimed_status,
        Publication.user_id==owner,Publication.brand_id==brand,Publication.draft_id==draft_id,
        Publication.platform=='tiktok',Publication.connection_id==connection_id,
        Publication.review_code == claimed_review,
        Publication.result_json == previous,
    ).values(result_json=claimed_json).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        db.rollback()
        db.refresh(item)
        return
    db.commit()
    db.refresh(item)
    if (item.user_id,item.brand_id,item.draft_id,item.connection_id,item.platform,item.review_code,item.status,item.result_json) != (
            owner,brand,draft_id,connection_id,'tiktok',claimed_review,claimed_status,claimed_json):return
    try:
        conn = selected_connection(db, owner, 'tiktok', connection_id)
        state = resolve_tiktok_post(db, conn, stored['post_id'])
        remote = str(state.get('status', '')).upper()
        next_status = claimed_status
        release_allowance = False
        if remote == 'PUBLISH_COMPLETE':
            next_status = 'published'
            stored.pop('error', None)
            stored.update(pending=False, requires_tiktok_completion=False)
            ids = state.get('public_ids') or []
            # A receipt is not a public post ID. Never manufacture a receipt URL.
            if ids and re.fullmatch(r'[0-9]+', str(ids[0])) and re.fullmatch(r'[\w.]+', conn.username or '', re.ASCII):
                review = db.get(PublishReview, item.review_code)
                payload = json.loads(review.payload_json) if review else {}
                media = payload.get('media') or []
                kind = 'photo' if media and media[0].get('kind') == 'image' else 'video'
                stored['url'] = f'https://www.tiktok.com/@{conn.username}/{kind}/{ids[0]}'
        elif remote == 'SEND_TO_USER_INBOX' and claimed_status != 'published':
            next_status = 'pending'
            stored.pop('error', None)
            stored.update(requires_tiktok_completion=True, delivered_to_inbox=True)
        elif remote in {'PROCESSING_UPLOAD', 'PROCESSING_DOWNLOAD'} and claimed_status == 'unknown':
            next_status = 'pending'
            stored.pop('error', None)
            stored.update(pending=True)
        elif remote in {'FAILED', 'PUBLISH_FAILED'} and claimed_status in {'pending', 'unknown'}:
            from .tiktok_outcomes import failed_result
            next_status = 'failed'
            stored.update(failed_result(state.get('fail_reason')))
            release_allowance = True
        # A slow response may outlive another check or an explicitly reviewed retry.
        # Commit only against the exact receipt snapshot claimed by this request.
        saved = db.execute(update(Publication).where(
            Publication.id == item.id, Publication.status == claimed_status,
            Publication.user_id==owner,Publication.brand_id==brand,Publication.draft_id==draft_id,
            Publication.platform=='tiktok',Publication.connection_id==connection_id,
            Publication.review_code == claimed_review,
            Publication.result_json == claimed_json,
        ).values(status=next_status, result_json=json.dumps(stored)).execution_options(synchronize_session=False))
        if saved.rowcount != 1:
            db.rollback(); db.refresh(item); return
        if release_allowance:
            from .allowances import finish
            finish(db, f'publication:{item.id}', False)
        db.execute(update(Activity).where(Activity.user_id==owner,Activity.brand_id==brand,
            Activity.draft_id == draft_id, Activity.platform == 'tiktok', Activity.platform_post_id == stored['post_id']).values(status=next_status, url=stored.get('url'), error=stored.get('error')))
        for job in db.query(ScheduledPost).filter(
            ScheduledPost.user_id == owner, ScheduledPost.brand_id==brand, ScheduledPost.draft_id == draft_id,
            ScheduledPost.platform == 'tiktok', ScheduledPost.connection_id == connection_id,
            ScheduledPost.status.in_(['pending', 'published', 'unknown']),
        ).all():
            try:content = json.loads(job.content_json or '{}')
            except (ValueError,TypeError):continue
            if (isinstance(content,dict) and type(content.get('publication_id')) is int
                    and content['publication_id'] == item.id and content.get('review_code') == claimed_review):
                db.execute(update(ScheduledPost).where(ScheduledPost.id==job.id,ScheduledPost.user_id==owner,
                    ScheduledPost.brand_id==brand,ScheduledPost.draft_id==draft_id,ScheduledPost.platform=='tiktok',
                    ScheduledPost.connection_id==connection_id,ScheduledPost.status==job.status,
                    ScheduledPost.content_json==job.content_json).values(status=next_status,post_url=stored.get('url'),
                    error=stored.get('error')).execution_options(synchronize_session=False))
        db.commit()
        db.refresh(item)
        from .publishing_workflow import update_draft_status
        update_draft_status(db, item.draft_id)
    except Exception:
        db.rollback()  # Keep the last confirmed state; never retry delivery.
        db.refresh(item)
