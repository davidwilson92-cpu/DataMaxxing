"""Fresh-process fault injection; not a diagnosis of the historical intermittent import failure."""
import subprocess
import sys

import pytest


SCRIPT = r"""
import builtins
import io
import sys
from PIL import Image
from fastapi import HTTPException
image = io.BytesIO()
Image.new('RGB', (2, 2)).save(image, format='PNG')
original = builtins.__import__
attempts = []
def unavailable(name, *args, **kwargs):
    if name == 'av' or name.startswith('av.'):
        attempts.append(name)
        raise ImportError('Synthetic unavailable video decoder: private diagnostic excluded')
    return original(name, *args, **kwargs)
builtins.__import__ = unavailable
from nova.media_safety import validate_bytes
mode = sys.argv[1]
if mode == 'image':
    assert validate_bytes(image.getvalue(), 'image/png') == (image.getvalue(), 'image/png')
    assert attempts == []
elif mode == 'invalid_image':
    for data, mime in [(b'', 'image/png'), (b'not an image', 'image/png'), (image.getvalue(), 'image/jpeg')]:
        try:
            validate_bytes(data, mime)
            raise AssertionError('Invalid image accepted')
        except HTTPException as exc:
            assert exc.status_code == 400
    assert attempts == []
elif mode == 'video':
    try:
        validate_bytes(b'\x00\x00\x00\x18ftypisom', 'video/mp4')
        raise AssertionError('Unchecked video accepted')
    except HTTPException as exc:
        assert exc.status_code == 503
        assert exc.detail == 'Video validation is temporarily unavailable. Please try again later.'
        assert 'private diagnostic' not in exc.detail
    assert attempts == ['av']
"""


@pytest.mark.parametrize('mode', ['image', 'invalid_image', 'video'])
def test_video_decoder_outage_keeps_image_validation_independent(mode):
    result = subprocess.run([sys.executable, '-c', SCRIPT, mode], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_upload_decoder_outage_preserves_images_and_rejects_video_without_writes(monkeypatch):
    import builtins
    import io
    from PIL import Image
    from sqlalchemy import select
    from nova import app as module, storage
    from nova.db import MediaAsset, SessionLocal
    from test_account_integrity import account

    client, uid, _, _ = account()
    image = io.BytesIO()
    Image.new('RGB', (2, 2)).save(image, format='PNG')
    original = builtins.__import__

    def unavailable(name, *args, **kwargs):
        if name == 'av' or name.startswith('av.'):
            raise ImportError('Synthetic private decoder diagnostic')
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', unavailable)
    uploaded = client.post('/api/media', files={'files': ('image.png', image.getvalue(), 'image/png')})
    assert uploaded.status_code == 200, uploaded.text
    asset_id = uploaded.json()['assets'][0]['id']
    with SessionLocal() as db:
        asset = db.get(MediaAsset, asset_id)
        assert asset.user_id == uid and storage.get_bytes(asset.storage_key) == image.getvalue()

    before = set(storage.UPLOAD_DIR.iterdir())
    monkeypatch.setattr(module, 'save_bytes', lambda *a, **kw: pytest.fail('Rejected video must not reach storage'))
    rejected = client.post('/api/media', files={'files': ('video.mp4', b'\x00\x00\x00\x18ftypisom', 'video/mp4')})
    assert rejected.status_code == 503, rejected.text
    assert 'Video validation is temporarily unavailable' in rejected.text
    assert 'private decoder diagnostic' not in rejected.text
    assert set(storage.UPLOAD_DIR.iterdir()) == before
    with SessionLocal() as db:
        assert list(db.scalars(select(MediaAsset.id).where(MediaAsset.user_id == uid).execution_options(all_brands=True))) == [asset_id]


def test_healthy_video_decoder_upload_persists_validated_video():
    import av
    import io
    from PIL import Image
    from nova import storage
    from nova.db import MediaAsset, SessionLocal
    from test_account_integrity import account

    output = io.BytesIO()
    with av.open(output, 'w', format='mp4') as container:
        stream = container.add_stream('mpeg4', rate=10)
        stream.width, stream.height, stream.pix_fmt = 64, 64, 'yuv420p'
        frame = av.VideoFrame.from_image(Image.new('RGB', (64, 64), 'purple'))
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    client, uid, _, _ = account()
    uploaded = client.post('/api/media', files={'files': ('video.mp4', output.getvalue(), 'video/mp4')})
    assert uploaded.status_code == 200, uploaded.text
    result = uploaded.json()['assets'][0]
    assert result['kind'] == 'video' and result['mime_type'] == 'video/mp4'
    with SessionLocal() as db:
        asset = db.get(MediaAsset, result['id'])
        assert asset.user_id == uid and storage.get_bytes(asset.storage_key) == output.getvalue()
