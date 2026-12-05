"""Durable pause controls. A successful send claim is the in-flight boundary."""
import hmac
import os

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update, event
from sqlalchemy.orm import Session

from .db import PublishingControl, PublishingControlEvent, get_db
from .security import current_user

router = APIRouter()


def ensure(db, key):
    # Both supported databases provide atomic, conflict-safe creation.
    if db.bind.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    db.execute(insert(PublishingControl).values(key=key,paused=False,revision=0).on_conflict_do_nothing(index_elements=['key']))


def locked(db, key):
    ensure(db, key)
    return db.scalar(select(PublishingControl).where(PublishingControl.key==key)
                     .with_for_update().execution_options(populate_existing=True))


def may_claim(db, key):
    # All claimers and writers take the global lock first. Commit the resulting
    # job claim before releasing it; never hold a lock across a provider request.
    global_control=locked(db,'global')
    local=locked(db,key)
    return not global_control.paused and not local.paused


def snapshot(db,key):
    global_control=locked(db,'global')
    row=locked(db,key)
    result={'paused':row.paused,'revision':row.revision,'global_paused':global_control.paused,
            'effective_paused':row.paused or global_control.paused}
    db.commit()
    return result


def change(db,key,paused,revision,actor):
    locked(db,'global')
    row=locked(db,key)
    if row.revision!=revision:
        db.rollback()
        raise HTTPException(409,'Publishing controls changed. Refresh before trying again.')
    result=db.execute(update(PublishingControl).where(PublishingControl.key==key,
                      PublishingControl.revision==revision).values(paused=paused,revision=revision+1))
    if result.rowcount!=1:
        db.rollback()
        raise HTTPException(409,'Publishing controls changed. Refresh before trying again.')
    db.add(PublishingControlEvent(control_key=key,actor=actor,paused=paused,revision=revision+1))
    db.commit()
    return snapshot(db,key)


@event.listens_for(Session,'before_flush')
def preserve_events(db,context,instances):
    if any(isinstance(row,PublishingControlEvent) for row in db.dirty.union(db.deleted)):
        raise HTTPException(409,'Publishing control history cannot be changed.')


def workspace_key(db,uid):
    return f'workspace:{uid}:{db.info.get("brand_id",0)}'


class ControlChange(BaseModel):
    paused: bool
    revision: int = Field(ge=0)


@router.get('/api/publishing-control')
def workspace_status(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    return snapshot(db,workspace_key(db,user.id))


@router.post('/api/publishing-control')
def workspace_change(body:ControlChange,request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    return change(db,workspace_key(db,user.id),body.paused,body.revision,f'user:{user.id}')


def operations_authority(authorization):
    secret=os.environ.get('PUBLISHING_CONTROL_SECRET','')
    if not secret or not hmac.compare_digest(authorization or '', 'Bearer '+secret):
        raise HTTPException(401,'Invalid publishing-control credential')


@router.get('/internal/publishing-control')
def global_status(authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    operations_authority(authorization)
    return snapshot(db,'global')


@router.post('/internal/publishing-control')
def global_change(body:ControlChange,authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    operations_authority(authorization)
    return change(db,'global',body.paused,body.revision,'operations:publishing-control')
