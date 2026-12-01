"""Renaming must not target a replacement or a newer reviewed record."""
from datetime import timedelta
import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session
from sqlalchemy.sql.dml import Update
from nova.db import Draft,SessionLocal
from test_account_integrity import account


def prepared():
    client,uid,*_=account();created=client.post('/api/drafts',json={}).json()
    return client,uid,client.get(f"/api/drafts/{created['id']}").json()


@pytest.mark.parametrize('checked_route',[False,True])
@pytest.mark.parametrize('change',['replacement','revision'])
def test_rename_cannot_write_changed_record_after_lookup(monkeypatch,checked_route,change):
    client,uid,draft=prepared();execute=Session.execute;fired=False
    def race(self,statement,*args,**kwargs):
        nonlocal fired
        if not fired and isinstance(statement,Update) and statement.table.name in {'nova_drafts','nova_users'}:
            fired=True
            with SessionLocal() as other:
                current=other.get(Draft,draft['id'])
                fields=dict(id=current.id,user_id=uid,brand_id=current.brand_id,revision=current.revision,created_at=current.created_at+timedelta(seconds=1))
                if change=='replacement':
                    execute(other,delete(Draft).where(Draft.id==current.id));other.add(Draft(**fields,title='Replacement title'))
                else:current.revision+=1;current.title='Replacement title'
                other.commit()
        return execute(self,statement,*args,**kwargs)
    monkeypatch.setattr(Session,'execute',race)
    result=checked(client,draft) if checked_route else client.post(f"/drafts/{draft['id']}/title",data={'title':'Stale title','revision':draft['revision']})
    assert fired
    assert result.status_code==409,result.text
    assert client.get(f"/api/drafts/{draft['id']}").json()['title']=='Replacement title'


def checked(client,draft,**overrides):
    return client.post(f"/api/drafts/{draft['id']}/title/checked",json={'title':'Reviewed title','revision':draft['revision'],'expected_created_at':draft['created_at'],**overrides})


def test_checked_rename_returns_same_identity_and_next_revision():
    client,_,draft=prepared();result=checked(client,draft)
    assert result.status_code==200,result.text
    assert result.json()=={'saved':True,'title':'Reviewed title','revision':draft['revision']+1,'created_at':draft['created_at']}


def test_checked_rename_rejects_replaced_id_before_request():
    client,uid,draft=prepared()
    with SessionLocal() as db:
        current=db.get(Draft,draft['id']);fields=dict(id=current.id,user_id=uid,brand_id=current.brand_id,revision=current.revision,created_at=current.created_at+timedelta(seconds=1))
        db.execute(delete(Draft).where(Draft.id==current.id));db.add(Draft(**fields,title='Replacement title'));db.commit()
    assert checked(client,draft).status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").json()['title']=='Replacement title'


@pytest.mark.parametrize('field,value',[('revision',None),('revision','0'),('revision',True),('revision',-1),('revision',2**63-1),('expected_created_at',None),('expected_created_at',''),('expected_created_at',123),('expected_created_at','x'*65),('title',None),('title',True),('title',''),('title','x'*1001)])
def test_invalid_checked_rename_preserves_record(field,value):
    client,_,draft=prepared();assert checked(client,draft,**{field:value}).status_code==422
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft


@pytest.mark.parametrize('title',[' '*3,'x'*121])
def test_normalized_title_constraints(title):
    client,_,draft=prepared();assert checked(client,draft,title=title).status_code==400
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft


def test_checked_rename_isolated_by_account_brand_and_session():
    from fastapi.testclient import TestClient
    from nova.app import app
    client,_,draft=prepared();stranger,*_=account()
    assert checked(stranger,draft).status_code==404
    assert checked(TestClient(app),draft).status_code==401
    assert client.post('/brands',data={'name':'Separate rename brand'},follow_redirects=False).status_code==303
    assert checked(client,draft).status_code==404
    assert client.get(f"/api/drafts/{draft['id']}",headers={'X-Zova-Brand':'0'}).json()==draft


@pytest.mark.parametrize('checked_route',[False,True])
def test_revoked_account_cannot_finish_rename(monkeypatch,checked_route):
    from nova import generation_recovery
    from nova.db import User
    client,uid,draft=prepared();lock=generation_recovery.lock_account
    def revoke(*args):
        with SessionLocal() as other:
            user=other.get(User,uid);user.auth_version+=1;other.commit()
        return lock(*args)
    monkeypatch.setattr(generation_recovery,'lock_account',revoke)
    result=checked(client,draft) if checked_route else client.post(f"/drafts/{draft['id']}/title",data={'title':'Revoked write','revision':draft['revision']})
    assert result.status_code==401
    with SessionLocal() as db:
        row=db.get(Draft,draft['id']);assert row.title==draft['title'];assert row.revision==draft['revision']


@pytest.mark.parametrize('status',['draft','scheduled','published','partial'])
def test_title_metadata_renames_preserve_content_and_delivery_state(status):
    client,_,draft=prepared()
    with SessionLocal() as db:
        row=db.get(Draft,draft['id']);row.status=status;row.brief='Original content';row.variants_json='{"x":{"posts":["Keep caption"]}}';db.commit()
    result=checked(client,draft,title='  Pottery   ☕ launch  ');assert result.status_code==200,result.text
    assert result.json()['title']=='Pottery ☕ launch'
    current=client.get(f"/api/drafts/{draft['id']}").json()
    assert current['status']==status and current['brief']=='Original content'
    assert current['variants']=={'x':{'posts':['Keep caption']}}
    assert checked(client,draft,title='Replay').status_code==409
    assert client.get(f"/api/drafts/{draft['id']}").json()==current


@pytest.mark.parametrize('draft_id',[0,-1,2**63])
@pytest.mark.parametrize('checked_route',[False,True])
def test_invalid_path_id_is_rejected_without_mutation(draft_id,checked_route):
    client,_,draft=prepared()
    if checked_route:result=checked(client,{**draft,'id':draft_id})
    else:result=client.post(f'/drafts/{draft_id}/title',data={'title':'Bad ID','revision':0})
    assert result.status_code==422
    assert client.get(f"/api/drafts/{draft['id']}").json()==draft
