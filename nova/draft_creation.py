"""Atomic empty-draft creation and owned, non-expiring replay receipts."""
from fastapi import HTTPException
from sqlalchemy import select
from .db import Draft, DraftCreationOperation
from .generation_recovery import lock_account


def find(db, uid, operation):
    return db.scalar(select(DraftCreationOperation).where(
        DraftCreationOperation.user_id == uid,
        DraftCreationOperation.brand_id == db.info.get('brand_id', 0),
        DraftCreationOperation.operation_id == str(operation)).execution_options(populate_existing=True))


def outcome(db, uid, operation):
    row = find(db, uid, operation)
    if row is None:
        raise HTTPException(404, 'Draft creation not found')
    available = row.status == 'created' and row.result_draft_id is not None and db.scalar(
        select(Draft.id).where(Draft.id == row.result_draft_id, Draft.user_id == uid,
            Draft.brand_id == db.info.get('brand_id', 0), Draft.created_at == row.result_created_at)) is not None
    return {'operation_id': row.operation_id, 'status': row.status,
            'draft_id': row.result_draft_id if available else None, 'revision': row.result_revision,
            'result_created_at': row.result_created_at.isoformat() if row.result_created_at is not None else None,
            'result_available': available}


def create(db, user, operation, subscription_guard):
    # Serialize with creation/cancellation, revocation and assisted erasure.
    # Nothing is committed before both the draft and its receipt exist.
    lock_account(db, user.id, user.auth_version)
    prior = find(db, user.id, operation)
    if prior is None:
        subscription_guard(user)
        draft = Draft(user_id=user.id, brand_id=db.info.get('brand_id', 0))
        db.add(draft)
        db.flush()
        db.refresh(draft)
        db.add(DraftCreationOperation(user_id=user.id, brand_id=db.info.get('brand_id', 0),
            operation_id=str(operation), status='created', result_draft_id=draft.id,
            result_revision=draft.revision, result_created_at=draft.created_at))
        db.commit()
    result = outcome(db, user.id, operation)
    if result['status'] == 'cancelled':
        raise HTTPException(409, 'This draft creation was cancelled. It will not be repeated.')
    if not result['result_available']:
        raise HTTPException(410, 'The original draft is no longer available. It will not be recreated.')
    return result


def cancel(db, user, operation):
    lock_account(db, user.id, user.auth_version)
    if find(db, user.id, operation) is None:
        db.add(DraftCreationOperation(user_id=user.id, brand_id=db.info.get('brand_id', 0),
            operation_id=str(operation), status='cancelled'))
        db.commit()
    # A completed creation is never undone by cancellation or a delayed retry.
    return outcome(db, user.id, operation)
