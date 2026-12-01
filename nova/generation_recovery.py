"""Owned generation receipts and cancellation fencing. Never expire into a replay.

Only metadata is retained here. Draft content remains in its authoritative row.
A cancellation tombstone also covers a request that has not reached the server.
No helper commits a draft: the generation handler commits the result and receipt
in one transaction, after acquiring the operation fence.
"""
import hashlib
import json
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from .db import Draft, GenerationOperation, User, utcnow
from . import allowances
from .workspace import EDITABLE


def owned(db, uid, operation):
    return (GenerationOperation.user_id == uid,
            GenerationOperation.brand_id == db.info.get('brand_id', 0),
            GenerationOperation.operation_id == str(operation))


def find(db, uid, operation):
    return db.scalar(select(GenerationOperation).where(*owned(db, uid, operation))
                     .execution_options(populate_existing=True))


def outcome(db, uid, operation):
    row = find(db, uid, operation)
    if row is None:
        raise HTTPException(404, 'Generation operation not found')
    # Also check identity for SQLite/legacy maintenance paths without enforced
    # foreign keys. A reused integer id must not masquerade as this result.
    available = row.status == 'completed' and row.result_draft_id is not None and db.scalar(
        select(Draft.id).where(Draft.id == row.result_draft_id, Draft.user_id == uid,
            Draft.brand_id == db.info.get('brand_id', 0), Draft.created_at == row.result_created_at)) is not None
    return {'operation_id': row.operation_id, 'status': row.status,
            'draft_id': row.result_draft_id if available else None, 'revision': row.result_revision,
            'result_available': available,
            'result_created_at': row.result_created_at.isoformat() if row.result_created_at is not None else None}


def lock_account(db, uid, auth_version):
    # Same lock order as deletion: account, operation, draft. Revocation cannot
    # commit between this check and the saved result/receipt transaction.
    allowances.lock(db, uid)
    current = db.scalar(select(User.auth_version).where(User.id == uid, User.active.is_(True)))
    if current is None or current != auth_version:
        db.rollback()
        raise HTTPException(401, 'Your account access changed. Sign in again before continuing.')


def claim(db, uid, operation, body, auth_version):
    fingerprint = hashlib.sha256(json.dumps(body.model_dump(exclude={'include_saved_draft'}),
        sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    prior = find(db, uid, operation)
    if prior is not None:
        if prior.request_hash and prior.request_hash != fingerprint:
            raise HTTPException(409, 'This generation identifier belongs to a different request.')
        return prior, False
    lock_account(db, uid, auth_version)
    # Another request may have inserted the same operation while this request
    # waited for the account lock. Reconcile before checking the input revision.
    prior = find(db, uid, operation)
    if prior is not None:
        if prior.request_hash and prior.request_hash != fingerprint:
            raise HTTPException(409, 'This generation identifier belongs to a different request.')
        return prior, False
    input_id = body.draft_id if body.draft_id is not None else body.source_draft_id
    revision = body.expected_revision if body.draft_id is not None else body.source_revision
    source = db.get(Draft, input_id)
    if source is None or source.user_id != uid or source.brand_id != db.info.get('brand_id', 0):
        raise HTTPException(404, 'Draft not found')
    if source.status not in EDITABLE or source.revision != revision:
        raise HTTPException(409, 'This draft changed. Open the latest saved version before generating.')
    row = GenerationOperation(user_id=uid, brand_id=db.info.get('brand_id', 0),
        operation_id=str(operation), request_hash=fingerprint, input_draft_id=input_id, auth_version=auth_version)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        prior = find(db, uid, operation)
        if prior is None:
            raise
        if prior.request_hash and prior.request_hash != fingerprint:
            raise HTTPException(409, 'This generation identifier belongs to a different request.')
        return prior, False
    return row, True


def acquire_commit(db, uid, operation, input_id):
    row = find(db, uid, operation)
    if row is None:
        db.rollback()
        raise HTTPException(409, 'This generation is no longer available.')
    lock_account(db, uid, row.auth_version)
    # Lock the receipt before the draft, matching the deletion path's lock order.
    # 'committing' is never committed independently from 'completed'.
    result = db.execute(update(GenerationOperation).where(*owned(db, uid, operation),
        GenerationOperation.status == 'pending', GenerationOperation.input_draft_id == input_id)
        .values(status='committing', updated_at=utcnow()))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, 'This generation was cancelled or its draft is no longer available.')


def complete(db, uid, operation, draft):
    db.flush()
    db.refresh(draft)
    result = db.execute(update(GenerationOperation).where(*owned(db, uid, operation),
        GenerationOperation.status == 'committing').values(status='completed',
        result_draft_id=draft.id, result_revision=draft.revision, result_created_at=draft.created_at, updated_at=utcnow()))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, 'The generation outcome could not be committed.')


def fail(db, uid, operation):
    db.rollback()
    db.execute(update(GenerationOperation).where(*owned(db, uid, operation),
        GenerationOperation.status == 'pending').values(status='failed', updated_at=utcnow()))
    db.commit()


def cancel(db, uid, operation, auth_version):
    lock_account(db, uid, auth_version)
    row = find(db, uid, operation)
    if row is None:
        db.add(GenerationOperation(user_id=uid, brand_id=db.info.get('brand_id', 0),
            operation_id=str(operation), status='cancelled', auth_version=auth_version))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if find(db, uid, operation) is None:
                raise
    db.execute(update(GenerationOperation).where(*owned(db, uid, operation),
        GenerationOperation.status == 'pending').values(status='cancelled', updated_at=utcnow()))
    db.commit()
    return outcome(db, uid, operation)
