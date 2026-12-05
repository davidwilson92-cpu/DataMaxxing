from types import SimpleNamespace

import pytest

from nova.x_oauth1 import XClient


def client():
    return XClient('consumer','consumer-secret','token','token-secret')


def test_signed_json_request_has_bounded_transport_and_no_retries(monkeypatch):
    calls=[]
    def post(url,**kwargs):
        calls.append((url,kwargs))
        return SimpleNamespace(status_code=200,json=lambda:{'data':{'id':'synthetic-post'}})
    monkeypatch.setattr('httpx.post',post)
    result=client().create_tweet('Approved text',media_ids=['image-1'])
    assert result.data['id']=='synthetic-post'
    assert len(calls)==1
    url,request=calls[0]
    assert url=='https://api.x.com/2/tweets'
    assert request['json']=={'text':'Approved text','media':{'media_ids':['image-1']}}
    assert request['timeout']==30.0
    header=request['headers']['Authorization']
    assert header.startswith('OAuth ') and 'oauth_signature=' in header
    assert 'consumer-secret' not in header and 'token-secret' not in header


def test_provider_error_is_fixed_and_not_retried(monkeypatch):
    calls=[]
    def post(*args,**kwargs):
        calls.append(1)
        return SimpleNamespace(status_code=429,text='private-provider-detail')
    monkeypatch.setattr('httpx.post',post)
    with pytest.raises(RuntimeError,match='Check the destination') as exc:
        client().create_tweet('Approved text')
    assert 'private-provider-detail' not in str(exc.value)
    assert len(calls)==1


def test_image_upload_is_signed_and_file_is_closed(monkeypatch,tmp_path):
    path=tmp_path/'image.png';path.write_bytes(b'synthetic-image')
    files=[]
    def post(url,**kwargs):
        assert url=='https://upload.twitter.com/1.1/media/upload.json'
        assert kwargs['headers']['Authorization'].startswith('OAuth ')
        stream=kwargs['files']['media'][1];files.append(stream)
        assert stream.read()==b'synthetic-image'
        return SimpleNamespace(status_code=200,json=lambda:{'media_id_string':'synthetic-image-id'})
    monkeypatch.setattr('httpx.post',post)
    assert client().upload_image(path)=='synthetic-image-id'
    assert files[0].closed
