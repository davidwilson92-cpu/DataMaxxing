"""Small OAuth1 transport using patched OAuthlib; no retries or credential logs."""
from pathlib import Path
from types import SimpleNamespace

import httpx
from oauthlib.oauth1 import Client as Signer


class XClient:
    def __init__(self,consumer_key,consumer_secret,access_token,access_token_secret):
        self.signer=Signer(consumer_key,client_secret=consumer_secret,
                           resource_owner_key=access_token,resource_owner_secret=access_token_secret)

    def create_tweet(self,text,media_ids=None):
        url='https://api.x.com/2/tweets'
        _,headers,_=self.signer.sign(url,http_method='POST',headers={'Content-Type':'application/json'})
        payload={'text':text}
        if media_ids:payload['media']={'media_ids':[str(item) for item in media_ids]}
        result=httpx.post(url,headers=headers,json=payload,timeout=30.0)
        if result.status_code>=400:
            raise RuntimeError('X did not confirm publication. Check the destination before retrying.')
        return SimpleNamespace(data=result.json()['data'])

    def upload_image(self,path):
        url='https://upload.twitter.com/1.1/media/upload.json'
        _,headers,_=self.signer.sign(url,http_method='POST')
        with Path(path).open('rb') as image:
            result=httpx.post(url,headers=headers,files={'media':(Path(path).name,image)},timeout=30.0)
        if result.status_code>=400:
            raise RuntimeError('X did not accept the image upload.')
        return str(result.json()['media_id_string'])
