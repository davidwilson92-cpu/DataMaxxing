"""Atomic brand creation and cancellation receipts, scoped to the authenticated account."""
from fastapi import HTTPException
from sqlalchemy import select
from .db import Brand, BrandCreationOperation
from .generation_recovery import lock_account
from . import allowances


def find(db, uid, operation):
    return db.scalar(select(BrandCreationOperation).where(
        BrandCreationOperation.user_id == uid,
        BrandCreationOperation.operation_id == str(operation)).execution_options(populate_existing=True))


def outcome(db, uid, operation):
    row = find(db, uid, operation)
    if row is None:
        raise HTTPException(404, 'Brand creation not found')
    available = row.status == 'created' and row.result_brand_id is not None and db.scalar(
        select(Brand.id).where(Brand.id == row.result_brand_id, Brand.user_id == uid,
                              Brand.creation_identity == row.result_identity)) is not None
    return {'operation_id': row.operation_id, 'status': row.status, 'name': row.requested_name,
            'brand_id': row.result_brand_id if available else None,
            'creation_identity': row.result_identity, 'result_available': available}


def create(db, user, operation, name):
    name = name.strip()
    if not name or len(name) > 100:
        raise HTTPException(400, 'Use a brand name between 1 and 100 characters.')
    lock_account(db, user.id, user.auth_version)
    prior = find(db, user.id, operation)
    if prior is None:
        # A replay is not a new allocation: check allowance only for a fresh operation.
        allowances.brand_slot(db, user.id)
        brand = Brand(user_id=user.id, name=name)
        db.add(brand); db.flush(); db.refresh(brand)
        db.add(BrandCreationOperation(user_id=user.id, operation_id=str(operation), status='created',
                                     requested_name=name, result_brand_id=brand.id,
                                     result_identity=brand.creation_identity))
        db.commit()
    elif prior.status == 'created' and prior.requested_name != name:
        raise HTTPException(409, 'This creation was reviewed with a different name. Check its saved outcome.')
    result = outcome(db, user.id, operation)
    if result['status'] == 'cancelled':
        raise HTTPException(409, 'This brand creation was cancelled. It will not be repeated.')
    if not result['result_available']:
        raise HTTPException(410, 'The original brand is no longer available. It will not be recreated.')
    return result


def cancel(db, user, operation):
    lock_account(db, user.id, user.auth_version)
    if find(db, user.id, operation) is None:
        db.add(BrandCreationOperation(user_id=user.id, operation_id=str(operation), status='cancelled'))
        db.commit()
    # Never delete a brand or roll back an already committed creation.
    return outcome(db, user.id, operation)
