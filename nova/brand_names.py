"""Workspace name metadata and conditional renames; no account or content switching."""
from datetime import timezone
from uuid import NAMESPACE_URL, uuid5
from fastapi import HTTPException
from sqlalchemy import select, update
from .db import Brand, User
from .generation_recovery import lock_account


def row(db, uid, brand_id):
    if brand_id < 0:
        raise HTTPException(404, 'Brand workspace not found')
    query = select(Brand).where(Brand.id == brand_id, Brand.user_id == uid) if brand_id else select(User).where(User.id == uid, User.active.is_(True))
    result = db.scalar(query.execution_options(populate_existing=True))
    if result is None:
        raise HTTPException(404, 'Brand workspace not found')
    return result


def metadata(record, brand_id):
    if brand_id:
        identity, name, revision = record.creation_identity, record.name, record.name_revision
        if not identity:
            raise HTTPException(503, 'Brand information needs preparation. Your existing work is safe; contact support.')
    else:
        created = record.created_at
        if created.tzinfo is not None: created = created.astimezone(timezone.utc).replace(tzinfo=None)
        identity = str(uuid5(NAMESPACE_URL, f'zova:default-brand:{record.id}:{created.isoformat(timespec="microseconds")}'))
        name, revision = record.default_brand_name, record.default_brand_name_revision
    return {'id': brand_id, 'name': name, 'revision': revision, 'creation_identity': identity}


def snapshot(db, uid, brand_id):
    return metadata(row(db, uid, brand_id), brand_id)


def rename(db, user, brand_id, name, revision=None, identity=None):
    name = name.strip()
    if not name or len(name) > 100:
        raise HTTPException(400, 'Use a brand name between 1 and 100 characters.')
    lock_account(db, user.id, user.auth_version)
    record = row(db, user.id, brand_id); reviewed = metadata(record, brand_id)
    if revision is not None and (revision != reviewed['revision'] or identity != reviewed['creation_identity']):
        raise HTTPException(409, 'This brand changed. Check its current name and review your change before saving again.')
    if not 0 <= reviewed['revision'] < 2147483647:
        raise HTTPException(409, 'This brand needs support before another name change. Your existing work is safe.')
    if brand_id:
        statement = update(Brand).where(Brand.id == brand_id, Brand.user_id == user.id,
                                       Brand.creation_identity == reviewed['creation_identity'], Brand.name_revision == reviewed['revision']).values(name=name, name_revision=Brand.name_revision + 1)
    else:
        statement = update(User).where(User.id == user.id, User.active.is_(True), User.auth_version == user.auth_version,
                                      User.created_at == record.created_at, User.default_brand_name_revision == reviewed['revision']).values(default_brand_name=name, default_brand_name_revision=User.default_brand_name_revision + 1)
    result = db.execute(statement.execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback(); raise HTTPException(409, 'This brand changed. Check its current name before saving again.')
    db.commit()
    return {**reviewed, 'name': name, 'revision': reviewed['revision'] + 1, 'saved': True}
