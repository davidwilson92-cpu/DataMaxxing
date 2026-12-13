from pathlib import Path
import os
import pytest
from scripts.rehearse_render_restore import media_path, local_environment, target_connection, file_digest, backup_media, media_inventory


def test_recovery_children_do_not_inherit_live_credentials(monkeypatch):
    for key in ('DATABASE_URL','OPENAI_API_KEY','SMTP_PASSWORD','SESSION_SECRET','ADMIN_API_KEY','CREDENTIAL_ENCRYPTION_KEY'):
        monkeypatch.setenv(key,'synthetic-secret')
    clean=local_environment()
    assert set(clean)=={'PATH','LANG','LC_ALL','TZ'}
    assert 'synthetic-secret' not in str(clean)


def test_restore_destination_cannot_be_production_or_an_arbitrary_directory(tmp_path):
    with pytest.raises(ValueError):target_connection(tmp_path)
    with pytest.raises((ValueError,FileNotFoundError,OSError)):target_connection('/app/uploads')


def test_media_copy_rejects_escape_and_missing_files(tmp_path):
    root=tmp_path/'uploads';root.mkdir()
    media=root/'valid.png';media.write_bytes(b'synthetic-upload')
    assert media_path(root,media)==media.resolve()
    assert len(file_digest(media))==64
    other=tmp_path/'secret';other.write_bytes(b'not-upload')
    with pytest.raises(ValueError):media_path(root,other)
    with pytest.raises(FileNotFoundError):media_path(root,root/'missing')
    with pytest.raises(ValueError):media_path(root,root)


def test_rehearsal_refuses_unapproved_host_before_opening_database(monkeypatch):
    import psycopg
    from scripts.rehearse_render_restore import run
    opened=[]
    monkeypatch.setenv('RENDER_SERVICE_ID','a-different-service')
    monkeypatch.setenv('DATABASE_URL','postgresql://production.invalid/db')
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:opened.append(a))
    with pytest.raises(ValueError,match='named Render'):
        run('/unused')
    assert opened==[]


def test_media_rehearsal_counts_missing_without_discarding_other_evidence(tmp_path):
    source=tmp_path/'uploads';source.mkdir()
    destination=tmp_path/'backup';destination.mkdir()
    valid=source/'valid';valid.write_bytes(b'synthetic')
    receipts,total,missing=backup_media(source,[(source/'missing',99),(valid,9)],destination)
    assert missing==1 and total==9 and len(receipts)==1
    assert receipts[0][0].read_bytes()==b'synthetic'
    with pytest.raises(ValueError):backup_media(source,[(tmp_path/'outside-missing',99)],destination)
    with pytest.raises(ValueError):backup_media(source,[(valid,100)],destination)


def test_postgres_failure_receipt_has_only_allowlisted_diagnostics():
    from scripts.rehearse_render_restore import PostgreSQLCommandError
    error=PostgreSQLCommandError('pg_restore',b'ERROR: schema "public" already exists. Private customer content')
    assert error.kind=='existing_default_schema' and error.tool=='pg_restore'
    assert 'Private' not in str(error) and 'Private' not in str(vars(error))


def test_real_erasure_preserves_database_row_without_requiring_its_file(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from nova.data_lifecycle import erase_local_account
    from nova.db import Base, MediaAsset, User
    monkeypatch.setattr('nova.data_lifecycle.UPLOAD_DIR', tmp_path)

    # Exercise the actual deletion code against a disposable in-memory database.
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(email='drill@example.test', password_hash='synthetic')
        db.add(user)
        db.flush()
        path = tmp_path / 'restore-drill-erasure-fixture'
        with path.open('xb') as stream:
            stream.write(b'file')
        asset = MediaAsset(user_id=user.id, filename='fixture', mime_type='image/png',
                           storage_key=str(path), size_bytes=4)
        db.add(asset)
        db.commit()
        asset_id = asset.id
        erase_local_account(db, user.id, 'synthetic-restore-case', writes_paused=True)
        assert not path.exists()
        assert db.get(MediaAsset, asset_id).storage_key == ''
        assert media_inventory(db.connection().connection.driver_connection) == ([], 1)


def test_media_inventory_requires_verified_erasure_and_keeps_missing_files_visible():
    import hashlib
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript("""
            CREATE TABLE nova_users (id, active, display_name, email);
            CREATE TABLE nova_media_assets
                (id, user_id, storage_key, size_bytes, filename, public_url, mime_type, analysis_json);
            CREATE TABLE zova_deletion_requests (subject_hash, status, completed_at);
            INSERT INTO nova_users VALUES (1, 0, 'Deleted account', 'erased-1@deleted.invalid');
            INSERT INTO nova_users VALUES (2, 1, 'Test', 'test@example.test');
            INSERT INTO nova_media_assets VALUES (1, 1, '', 0, 'erased', NULL, 'application/octet-stream', '{}');
            INSERT INTO nova_media_assets VALUES (2, 2, 'missing', 12, 'file', NULL, 'image/png', '{}');
        """)
        with pytest.raises(ValueError, match='incomplete erasure'):
            media_inventory(db)
        digest = hashlib.sha256(b'account:1').hexdigest()
        db.execute("INSERT INTO zova_deletion_requests VALUES (?, 'active_store_erased', 'complete')", (digest,))
        db.commit()
        assert media_inventory(db) == ([('missing', 12)], 1)
        for change in (
            "UPDATE nova_users SET active = 1 WHERE id = 1",
            "UPDATE nova_users SET email = 'test@example.test' WHERE id = 1",
            "DELETE FROM nova_users WHERE id = 1",
            "UPDATE zova_deletion_requests SET subject_hash = 'another-owner'",
            "UPDATE zova_deletion_requests SET status = 'erasing'",
            "UPDATE zova_deletion_requests SET completed_at = NULL",
            "UPDATE nova_media_assets SET size_bytes = 12 WHERE id = 1",
            "UPDATE nova_media_assets SET storage_key = 'still-present' WHERE id = 1",
            "UPDATE nova_media_assets SET filename = 'file' WHERE id = 1",
            "UPDATE nova_media_assets SET public_url = 'old-url' WHERE id = 1",
            "UPDATE nova_media_assets SET mime_type = 'image/png' WHERE id = 1",
            "UPDATE nova_media_assets SET analysis_json = 'retained' WHERE id = 1",
        ):
            db.execute(change)
            with pytest.raises(ValueError, match='incomplete erasure|owner missing'):
                media_inventory(db)
            db.rollback()
