"""Offline customer journeys. Run from repo: python tests/audit_journeys48.py [--dev|--smoke].
No FastAPI lifespan, live providers, real recipients, or publishing.
"""
import hashlib, importlib, io, json, logging, math, os, smtplib, socket, statistics, sys, time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

if __name__ != '__main__' or not __debug__:
    raise RuntimeError('Run as a standalone script, assertions enabled')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.pop('ZOVA_TEST_POSTGRES', None)
import conftest
assert os.environ['DATABASE_URL'].startswith('sqlite:///') and 'zova-tests-' in os.environ['DATABASE_URL']
os.environ.update(REQUIRE_SUBSCRIPTION='true', STRIPE_MODE='test', APPLE_BILLING_ENVIRONMENT='Sandbox',
                  PLAN_LIMITS_ENABLED='true', PLAN_LIMITS_MODE='test', ZOVA_AI_CONSENT_REQUIRED='true',
                  ZOVA_MOBILE_ENABLED='true', RATE_LIMIT_SCALE='100')
logging.disable(logging.CRITICAL)
blocked_events = []
def blocked(*args, **kwargs):
    blocked_events.append('blocked')
    raise RuntimeError('Network, publication or unmocked provider disabled')

_original = socket.socket.connect
def connect(sock, addr):
    if sock.family in (socket.AF_INET, socket.AF_INET6) and addr[0] not in ("127.0.0.1","::1"):
        blocked()
    return _original(sock, addr)
socket.socket.connect = connect
socket.getaddrinfo = blocked
smtplib.SMTP = smtplib.SMTP_SSL = blocked

import jwt, pytest, requests
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select, delete
from test_account_integrity import account
from test_apple_review_billing import DecodedApple
from nova import social, ai, ai_consent, membership, recovery, scheduler
from nova.db import SessionLocal, SocialConnection, Draft, ScheduledPost, BillingAccount, RequestLimit, utcnow
from nova.security import encrypt
server = importlib.import_module('nova.app')
social.recent_posts_for_user = lambda *a,**kw: {'posts':[]}
server.publish_platform = scheduler.publish_platform = ai._responses = blocked
apple = DecodedApple(pytest.MonkeyPatch())
mailbox = []
recovery.recovery_ready = lambda: True
recovery.smtp_message = lambda address, subject, message, **kw: mailbox.append(message)
private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
jwt.PyJWKClient.get_signing_key_from_jwt = lambda *a, **kw: SimpleNamespace(key=private_key.public_key())
ai.generate_variants = lambda **kw: {p:{'posts':['Fixture caption']} for p in kw['platforms']}
ACCOUNT = '/api/native/account'
SUMMARY = '/api/native/schedule-summary'
SUB = '/api/native/subscription/'
DRAFT = '/api/drafts'
CAM = '/api/campaigns'
NET = ['x', 'instagram', 'facebook', 'tiktok']
ACCEPT = {'Accept':'application/json'}
profiles_path = Path(__file__).with_name('audit_customers48.json')
profiles = json.loads(profiles_path.read_text('utf-8'))
assert len({p['name'] for p in profiles}) == len(profiles)
assert len({tuple(p['networks']) for p in profiles}) == 16
fingerprint = hashlib.sha256(Path(__file__).read_bytes() + profiles_path.read_bytes()).hexdigest()

# Separate, entitled customer so 404s cannot be explained by a subscription gate.
observer, observer_id, *_ = account()
foreign_tx, _ = apple.purchase(observer.get(ACCOUNT).json()['billing']['account_token'])
assert observer.post(SUB+'transaction', json={'transaction':foreign_tx}).status_code == 200

def upload_png(n):
    buffer = io.BytesIO()
    Image.new('RGB', (32, 16), color=(n, 120, 82)).save(buffer, format='PNG')
    return buffer.getvalue()

cases = []
class Journey:
    def __init__(self, p):
        self.p = p
        self.client, self.uid, self.cookie, self.email = account()
        self.goal, self.focus, self.zone, self.nets = (p[k] for k in ['goal','focus','zone','networks'])
        self.premium = p['tier']=='premium'
        self.product = membership.PREFIX + p['tier'] + '.' + p['interval']
        self.channel = self.nets[0] if self.nets else NET[p['id']//16]
        self.caption = self.goal + ' | ' + p['name']
        self.did = self.cid = None
        self.future = (utcnow()+timedelta(days=p['id']%9+3)).strftime('%Y-%m-%dT10:30')

    def run(self, family, goal, fn):
        before = len(blocked_events)
        start = time.perf_counter()
        self.steps = []
        record = {'persona':self.p['id'], 'family':family, 'goal':goal, 'steps':self.steps, 'result':'pass'}
        try:
            fn()
            assert len(self.steps)>=2, 'incomplete journey'
            assert len(blocked_events)==before, 'blocked provider attempt'
        except Exception as exc:
            tb = exc.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            message = str(exc)[:120] if isinstance(exc, (AssertionError,KeyError)) else ''
            record.update(result='fail',failure=f'{type(exc).__name__} {message} line {tb.tb_lineno}')
            print(self.p['id'], family, record['failure'], flush=True)
        record['ms'] = round((time.perf_counter()-start)*1000,2)
        cases.append(record)

    def call(self, method, path, expected=200, client=None, **kw):
        start = time.perf_counter()
        step = {'method':method, 'path':path, 'expected':expected, 'actor':'owner' if client is None else ('other' if client is observer else 'device')}
        self.steps.append(step)
        try:
            reply = (client or self.client).request(method,path,follow_redirects=False,**kw)
        finally:
            step['ms']=round((time.perf_counter()-start)*1000,2)
        step['status']=reply.status_code
        if reply.status_code not in ([expected] if isinstance(expected, int) else expected):
            raise AssertionError(f'{path}: expected {expected}, got {reply.status_code}')
        return reply

    def get(self,path,**kw):
        return self.call('GET',path,**kw).json()

    def post(self,path,data,**kw):
        return self.call('POST',path,json=data,**kw).json()

    def form(self,path,data,expected=200,**kw):
        return self.call('POST',path,expected,data=data,headers=ACCEPT,**kw)

    def checkout(self):
        info = self.get(ACCOUNT)['billing']
        assert not info['active']
        self.call('GET', SUMMARY, 402)
        self.tx, self.item = apple.purchase(info['account_token'])
        self.renewal = apple.payloads[self.item.signedRenewalInfo]
        apple.payloads[self.tx]['productId'] = self.product
        if self.p['id']%3:
            apple.payloads[self.tx].pop('offerDiscountType')
        body = {'product_id':self.product}
        first = self.post(SUB+'prepare',body)
        self.post(SUB+'prepare',body,expected=409)
        assert self.get(ACCOUNT)['billing']['purchase_pending']
        if self.focus in ('rush','double','mistakes','churn'):
            token = {'intent_revision':first['intent_revision']}
            self.post(SUB+'cancel-intent',token)
            self.post(SUB+'prepare',body)
            self.post(SUB+'cancel-intent',token,expected=409)
        if self.focus=='drop' or self.p['id']%7==0:
            with patch.object(apple.services['Sandbox'][1],'get_all_subscription_statuses',side_effect=requests.ConnectionError()):
                self.post(SUB+'transaction',{'transaction':self.tx},expected=503)
            assert not self.get(ACCOUNT)['billing']['active']

    def restore(self):
        self.post(SUB+'transaction',{'transaction':foreign_tx},expected=409)
        for _ in range(2):
            self.post(SUB+'transaction',{'transaction':self.tx})
        billing=self.get(ACCOUNT)['billing']
        assert billing['active'] and billing['tier']==self.p['tier']
        self.post(SUB+'prepare',{'product_id':self.product},expected=409)
        with SessionLocal() as db:
            assert len(db.scalars(select(BillingAccount).where(BillingAccount.user_id==self.uid)).all())==1
        self.call('GET',SUMMARY)

    def preferences(self):
        self.form('/account/preferences',{'writing_tone':self.caption,'timezone':self.zone})
        assert self.get(ACCOUNT)['voice']['timezone']==self.zone
        self.form('/account/preferences',{'timezone':'Mars/Crater','writing_tone':'discard'},422)
        assert self.get(ACCOUNT)['voice']['writing_tone']==self.caption
        self.form('/account/preferences',{'writing_tone':'Concise'})
        assert self.get(ACCOUNT)['voice']['timezone']==self.zone

    def privacy(self):
        path='/api/privacy/ai'
        body={'brief':self.goal,'platforms':[self.channel]}
        self.post('/api/ai/generate',body,expected=403)
        if self.focus!='decline':
            self.post(path,{'allowed':True,'version':ai_consent.VERSION})
            with patch.object(ai,'generate_variants',side_effect=RuntimeError('Synthetic outage')):
                self.post('/api/ai/generate',body,expected=502)
            self.post('/api/ai/generate',body)
        self.post(path,{'allowed':False,'version':ai_consent.VERSION})
        self.post('/api/ai/generate',body,expected=403)
        if self.focus!='decline':
            self.post(path,{'allowed':True,'version':ai_consent.VERSION})

    def socials(self):
        self.call('GET',ACCOUNT,400,headers={'X-Zova-Brand':'invalid'})
        self.call('GET',ACCOUNT,404,headers={'X-Zova-Brand':'999999'})
        with SessionLocal() as db:
            for platform in self.nets:
                db.add(SocialConnection(user_id=self.uid,brand_id=0,platform=platform,
                    account_id=f'fixture-{self.uid}-{platform}',username='user'+str(self.uid),
                    display_name=self.p['name'],scope='tweet.write,pages_manage_posts',
                    encrypted_access_token=encrypt('synthetic-only'),active=True,
                    metadata_json=json.dumps({'connection_health':'connected'})))
            db.commit()
        reply=self.call('GET',ACCOUNT)
        assert {c['platform'] for c in reply.json()['connections']}==set(self.nets)
        assert reply.headers.get('cache-control')=='no-store'
        assert not any(secret in reply.text for secret in ['fixture-', 'synthetic-only', 'encrypted_access_token','password_hash'])
        assert self.get(ACCOUNT,client=observer)['connections']==[]

    def save(self):
        row=self.post(DRAFT,{})
        self.did=row['id']
        self.path=DRAFT+'/'+str(self.did)
        self.variants={self.channel:{'posts':[self.caption]}}
        data={'revision':row['revision'],'platforms':[self.channel],'brief':self.goal,
              'variants':self.variants,'workspace':{'composer':self.caption}}
        self.call('PATCH',self.path,json=data)
        self.call('PATCH',self.path,409,json={**data,'brief':'Old version'})
        saved=self.get(self.path)
        assert saved['brief']==self.goal and saved['workspace']['composer']==self.caption
        self.call('GET',self.path,404,client=observer)
        self.call('PATCH',self.path,404,json=data,client=observer)

    def library(self):
        extra=self.post(DRAFT,{})
        path=DRAFT+'/'+str(extra['id'])
        self.call('DELETE',path,204)
        self.call('GET',path,404)
        assert self.get(self.path)['brief']==self.goal
        for attempt in range(3):
            content = b'corrupt' if attempt==2 else upload_png(self.p['id']+attempt)
            self.call('POST','/api/media',400 if attempt==2 else 200,files={'files':('art.png',content,'image/png')})
        assert len(self.get('/api/media/library')['assets'])==2
        assert self.get(self.path)['brief']==self.goal
        retry=self.call('POST','/api/media',files={'files':('retry.png',upload_png(96+self.p['id']),'image/png')})
        media=str(retry.json()['assets'][0]['id'])
        self.call('GET','/media/preview/'+media,307)
        self.call('GET','/media/preview/'+media,404,client=observer)
        assert len(self.get('/api/media/library')['assets'])==3

    def brand(self):
        self.call('POST','/brands',303 if self.premium else 402,data={'name':'Other '+self.p['name']})
        if self.premium:
            self.call('GET',self.path,404)
            assert self.get(ACCOUNT)['connections']==[]
            assert self.get(self.path,headers={'X-Zova-Brand':'0'})['brief']==self.goal
            self.call('POST','/brands/switch',303,data={'brand_id':'0'})
        assert self.get(self.path)['brief']==self.goal

    def strategy(self):
        path='/api/strategy'
        initial=self.get(path)
        plan={'goal':self.goal,'audience':self.p['name'],'themes':self.caption,'voice':'Welcoming',
              'platforms':self.nets or ['x'],'resources':'One hour a week'}
        data={'revision':initial['revision'],'strategy':plan}
        self.post(path+'/confirm',data)
        self.post(path+'/confirm',{**data,'strategy':{**plan,'goal':'Stale update'}},expected=409)
        assert self.get(path)['confirmed']['goal']==self.goal

    def set_health(self, status):
        with SessionLocal() as db:
            row=db.scalar(select(SocialConnection).where(SocialConnection.user_id==self.uid,SocialConnection.platform==self.channel))
            row.metadata_json=json.dumps({'connection_health':status})
            db.commit()

    def campaign(self):
        self.count=max(2,len(self.nets))
        data={'idea':self.goal,'start':self.future,'timezone':self.zone,'platforms':self.nets or ['x'],
              'frequency':'daily','count':self.count}
        if not self.premium:
            self.post(CAM,data,expected=402)
            assert self.get(CAM)==[]
            self.post('/api/series/preview',{'draft_id':self.did,'request_key':uuid4().hex,'start':self.future,
                      'timezone':self.zone,'frequency':'weekly','count':3,'mode':'repeat'},expected=402)
            return
        brief='/api/campaign-brief'
        partial={'revision':0,'idea':self.goal,'timezone':self.zone}
        self.post(brief,partial)
        self.post(brief,partial,expected=409)
        assert self.get(brief)['brief']['idea']==self.goal
        data['brief_revision']=1
        if len(self.nets)<4:
            missing = next(p for p in NET if p not in self.nets)
            self.post(CAM,{**data,'platforms':self.nets+[missing],'count':4},expected=409)
            assert self.get(CAM)==[]
        if not self.nets:
            return
        state=['expired','reconnect','unavailable','revoked'][(self.p['id']+self.p['id']//16)%4]
        self.set_health(state)
        try:
            self.post(CAM,data,expected=409)
        finally:
            self.set_health('connected')
        created=self.post(CAM,data)
        self.cid=created['id']
        self.post(CAM,data,expected=409)
        assert self.get(brief)['brief'] is None
        assert len(self.get(CAM))==1

    def plan(self):
        base=CAM+'/'+str(self.cid)
        plan='/api/ai/campaigns/'+str(self.cid)+'/plan'
        self.post(base+'/accept',{'revision':1},expected=409)
        if self.focus=='decline':
            self.post(plan,{'revision':1},expected=403)
            assert self.get(base)['revision']==1
            return
        titles=[self.goal,'An invitation to our community','Explore this week’s highlights','One final reminder']
        fixture=json.dumps({'posts':[{'caption':caption,'asset_id':None} for caption in titles[:self.count]]})
        with patch.object(ai,'editorial_response',return_value=fixture):
            self.post(plan,{'revision':1})
            self.post(plan,{'revision':1},expected=409)
        with patch.object(ai,'editorial_response',return_value='{"posts":[]}'):
            self.post(plan,{'revision':2,'feedback':'Tighter introduction please'},expected=502)
        assert self.get(base)['revision']==2
        ids=self.post(base+'/accept',{'revision':2})['draft_ids']
        assert self.post(base+'/accept',{'revision':2})['draft_ids']==ids and len(ids)==self.count
        with SessionLocal() as db:
            assert not db.scalar(select(ScheduledPost).where(ScheduledPost.user_id==self.uid))
            status=self.focus if self.focus in ('partial','unknown') else ('publishing','pending','needs_review')[self.p['id']%3]
            db.get(Draft,ids[-1]).status=status
            db.commit()
        snapshot=self.get(base)
        self.post(base+'/control', {'action':'pause','revision':snapshot['revision'],'snapshot':snapshot['control_snapshot']},expected=409)
        assert self.get(base)==snapshot

    def schedule(self):
        body={'draft_id':self.did,'platforms':[self.channel],'variants':self.variants,'media_asset_ids':[],
              'link_url':'','publish_options':{},'scheduled_local':self.future}
        self.post('/api/schedule',body,expected=400)
        review='/api/publish-review'
        if not self.nets or self.channel in ('instagram','tiktok'):
            self.post(review,body,expected=400)
            assert self.get('/api/schedules')==[]
            return
        approved=self.post(review,body)
        data={**body,'review_token':approved['review_token']}
        self.post('/api/schedule',{**data,'variants':{self.channel:{'posts':['Wrong caption']}}},expected=409)
        self.post('/api/schedule',data)
        self.post('/api/schedule',data)
        rows=self.get('/api/schedules')
        assert len(rows)==1 and rows[0]['status']=='scheduled'
        row=rows[0]
        path='/api/schedules/'+str(row['id'])
        initial={'expected_updated_at':row['updated_at']}
        self.post(path+'/reschedule',{**initial,'scheduled_local':(utcnow()+timedelta(days=16)).isoformat()})
        self.post(path+'/cancel',initial,expected=409)
        current=self.get('/api/schedules')[0]
        self.post(path+'/cancel',{'expected_updated_at':current['updated_at']})

    def performance(self):
        base='/api/analytics/dashboard?days='
        item={'platform':self.channel,'created_at':(utcnow()-timedelta(days=14)).isoformat(),'text':self.caption,
              'likes':self.p['id'],'comments':None,'shares':None,'views':160}
        fixture=({self.channel:{'connected':True,'followers':None}}, {'posts':[item]}) if self.nets else ({},{'posts':[]})
        with patch.object(server,'performance_for_user',return_value=fixture):
            report=self.get(base+'30')['summary']
            assert report['comments'] is None
            assert report['likes']==(self.p['id'] if self.nets else None)
            assert self.get(base+'7')['summary']['likes'] is None
            self.call('GET',base+'999',400)

    def simulate_renewal(self):
        other=membership.PREFIX+('basic.monthly' if self.premium else 'premium.annual')
        self.renewal.update(autoRenewProductId=other,renewalDate=apple.payloads[self.tx]['expiresDate'])
        self.post(SUB+'refresh',{})
        before=self.get(ACCOUNT)['billing']
        assert before['tier']==self.p['tier'] and before['next_product_id']==other
        self.renewal['autoRenewStatus']=0
        self.post(SUB+'refresh',{})
        after=self.get(ACCOUNT)['billing']
        assert after['active'] and not after['renewing']
        self.post(SUB+'prepare',{'product_id':self.product},expected=409)

    def lapse(self):
        status=2 if self.focus=='lapsed' else 2+(self.p['id']+self.p['id']//16)%4
        self.item.status=status
        self.renewal['gracePeriodExpiresDate']=(int(time.time())+2400)*1000
        self.post(SUB+'refresh',{})
        assert self.get(ACCOUNT)['billing']['active']==(status==4)
        self.call('GET',SUMMARY,200 if status==4 else 402)
        self.item.status=1
        self.renewal['autoRenewStatus']=1
        apple.payloads[self.tx]['productId']=self.renewal.pop('autoRenewProductId')
        self.renewal.pop('renewalDate')
        self.post(SUB+'transaction',{'transaction':self.tx})
        assert self.get(ACCOUNT)['billing']['tier']==('basic' if self.premium else 'premium')
        assert self.get(self.path)['brief']==self.goal

    def assistance(self):
        issue={
            'double':'I have two charges for the same renewal. Please investigate both.',
            'lost':'I no longer have access to my email account. Help me recover access.',
            'security':'Someone else has logged into my account. I need a person to investigate.',
            'churn':'My renewal is still active after I cancelled and I need a person to help.',
            'a11y':'I use VoiceOver and the buttons on my screen do not have useful labels.',
            'wrong':'I paid for Premium but the account says Basic. Ask someone to check.',
            'failed':'My scheduled post failed more than once. Can a person investigate?',
            'drop':'I lost my network during a purchase. Apple charged me but I cannot get in.',
            'partial':'Some posts were sent and others failed. Please have a person check.',
            'unknown':'I cannot tell if the campaign published. Can someone check?',
        }[self.focus]
        question=issue+' My goal is '+self.goal.lower()+'.'
        start=len(mailbox)
        path='/api/support/requests'
        payload={'category':'Product','question':question,'account_id':self.uid}
        self.post('/api/support/ask',{**payload,'use_ai':False})
        assert len(mailbox)==start
        request={**payload,'request_id':str(uuid4()),'confirmed':True,'ticket_version':1}
        receipt=self.post(path,request)
        assert receipt['sent']
        assert self.post(path,request)['reference']==receipt['reference']
        assert len(mailbox)==start+1
        history=self.get(path)['requests']
        assert receipt['reference'] in str(history) and question not in str(history)
        assert receipt['reference'] not in str(self.get(path,client=observer))

    def failed(self):
        with SessionLocal() as db:
            row=ScheduledPost(user_id=self.uid,draft_id=self.did,platform=self.channel,status='failed',
                              error='Synthetic publishing failure',content_json='{}',scheduled_at=utcnow()-timedelta(hours=3))
            db.get(Draft,self.did).status='failed'
            db.add(row)
            db.commit()
        assert any(item['status']=='failed' and item['draft_id']==self.did for item in self.get('/api/schedules'))
        assert self.get(self.path)['brief']==self.goal
        assert self.get('/api/schedules',client=observer)==[]

    def register(self):
        device=TestClient(server.app)
        email=uuid4().hex+'@example.test'
        password='new-password-061'
        form=dict(email=email,name=self.p['name'],password=password,password_confirmation=password)
        self.form('/signup',form,400,client=device)
        self.form('/signup',{**form,'accept_terms':'yes'},201,client=device)
        self.post('/api/v1/auth/password',{'email':email,'password':password},client=device)
        token=mailbox[-1].split('#token=')[1].strip()
        self.form('/verify-email',{'token':token},401,client=TestClient(server.app))

    def siwa(self):
        device=TestClient(server.app)
        nonce=self.post('/api/v1/auth/apple/challenge',{},client=device)['nonce']
        now=datetime.now(timezone.utc)
        email=uuid4().hex+('@privaterelay.appleid.com' if self.focus=='hidden' else '@example.test')
        claims=dict(sub=uuid4().hex,email=email,email_verified=True,nonce=nonce,iss='https://appleid.apple.com',
                    aud='com.zovasocial.app',iat=now,exp=now+timedelta(minutes=5))
        data=dict(nonce=nonce,token=jwt.encode(claims,private_key,algorithm='RS256'))
        path='/api/v1/auth/apple'
        self.post(path,data,expected=409,client=device)
        accepted={**data,'accept_terms':True}
        assert self.post(path,accepted,client=device)['access_token']
        self.post(path,accepted,expected=401,client=device)

    def handoff(self):
        device=TestClient(server.app)
        data={'email':self.email,'password':'old-password-123'}
        login=self.post('/api/v1/auth/password',data,client=device)
        bearer={'Authorization':'Bearer '+login['access_token']}
        ticket=self.post('/api/v1/native-handoff',{'destination':'/studio','purpose':'studio'},client=device,headers=bearer)
        path='/api/v1/native-web-session'
        self.post(path,{'ticket':ticket['ticket']},client=device,headers=bearer)
        assert self.get(self.path,client=device)['brief']==self.goal
        self.call('POST',path,(400,401,409),json={'ticket':ticket['ticket']},client=device,headers=bearer)

    def reset(self):
        device=TestClient(server.app)
        updated='synthetic-update-456'
        self.form('/forgot-password',{'email':self.email},202,client=device)
        token=mailbox[-1].split('#token=')[1].split()[0]
        data={'token':token,'password':updated,'confirmation':updated}
        self.form('/reset-password',data,client=device)
        self.form('/reset-password',data,400,client=device)
        self.call('GET',ACCOUNT,401)
        self.post('/api/v1/auth/password',dict(email=self.email,password='old-password-123'),expected=401,client=device)
        assert self.post('/api/v1/auth/password',dict(email=self.email,password=updated),client=device)['access_token']

    def erase(self):
        import re
        path='/account/deletion'
        proof=re.search(r'name="proof" value="([^"]+)"',self.call('GET',path).text)[1]
        form={'confirmation':'DELETE','current_password':'old-password-123','proof':proof}
        receipt=self.call('POST',path,303,data=form)
        assert 'not yet been erased' in self.call('GET',receipt.headers['location'],client=TestClient(server.app)).text
        self.call('GET',ACCOUNT,401)
        assert self.get(ACCOUNT,client=observer)['profile']['id']==observer_id

    def logout(self):
        self.call('POST','/logout',303)
        self.call('GET',ACCOUNT,401)
        assert self.get(ACCOUNT,client=observer)['profile']['id']==observer_id

    def execute(self):
        profile=self.p
        with SessionLocal() as db:
            db.execute(delete(RequestLimit))
            db.commit()
        plan=profile['tier']+' '+profile['interval']
        audience=', '.join(self.nets) or 'no connections'
        self.run('checkout','Prevent accidental repeat checkout on '+plan,self.checkout)
        self.run('restore','Replay verified '+plan+' delivery without duplicate enrolment',self.restore)
        self.run('preferences','Preserve '+self.zone+' during bad and partial edits',self.preferences)
        self.run('privacy','Reject AI requests before permission and after withdrawal for '+self.goal,self.privacy)
        self.run('socials','Check owner-only social display for '+audience,self.socials)
        self.run('draft','Save '+self.goal+' and withstand concurrent stale edits', self.save)
        self.run('library','Recover photo three after corruption and retain '+self.goal, self.library)
        self.run('brand','Check '+plan+' extra brand entitlement and content boundaries',self.brand)
        self.run('strategy','Reject concurrent overwrites to strategy for '+self.goal,self.strategy)
        self.run('campaign','Enforce plan and connection requirements for '+audience,self.campaign)
        if self.cid:
            self.run('approval','Protect '+self.goal+' from premature or repeated approval',self.plan)
        self.run('schedule','Prevent unconfirmed scheduling and duplicates on '+self.channel,self.schedule)
        self.run('performance','Separate missing stats from observed engagement on '+audience,self.performance)
        self.run('renewal','Keep paid '+plan+' until new terms apply',self.simulate_renewal)
        self.run('lifecycle','Preserve '+self.goal+' after billing interruption and plan switch',self.lapse)
        if self.focus in ('double','lost','security','churn','a11y','wrong','failed','drop','partial','unknown'):
            self.run('assistance','Escalate once with private history for '+self.p['constraint'],self.assistance)
        extra={'signup':self.register,'apple':self.siwa,'hidden':self.siwa,'recover':self.reset,
               'failed':self.failed,'phone':self.handoff,'native':self.handoff,'erase':self.erase}
        if self.focus in extra:
            self.run(self.focus,self.p['constraint']+' for '+self.p['name'],extra[self.focus])
        if self.focus not in ('recover','erase'):
            self.run('logout','Revoke owner access without disrupting other customers',self.logout)

sample = [p for p in profiles if p['id'] in [1,5,10,11,17,18,19,21,22,27,37,38,42]] if '--smoke' in sys.argv else [p for p in profiles if p['split']=='development'] if '--dev' in sys.argv else profiles
out = ROOT.parent
import anyio
if '--parallel' in sys.argv:
    import subprocess
    children=[subprocess.Popen([sys.executable,__file__,'--shard',str(i)]) for i in range(3)]
    assert [c.wait() for c in children]==[0,0,0]
    for i in range(3):
        part=json.loads((out/f'audit48-shard{i}.json').read_text('utf-8'))
        assert part['hash']==fingerprint
        cases.extend(part['cases'])
        blocked_events.extend(part['blocks'])
    cases.sort(key=lambda c:c['persona'])
else:
    if '--shard' in sys.argv:
        shard=int(sys.argv[sys.argv.index('--shard')+1])
        sample=[p for p in profiles if (p['id']-1)%3==shard]
    with anyio.from_thread.start_blocking_portal() as portal:
        TestClient.portal=portal
        for p in sample:
            Journey(p).execute()
            print(p['id'], len(cases), sum(c['result']=='fail' for c in cases),flush=True)
    if '--shard' in sys.argv:
        (out/f'audit48-shard{shard}.json').write_text(json.dumps({'hash':fingerprint,'cases':cases,'blocks':blocked_events}),'utf-8')
        sys.exit(0)
assert len({c['persona'] for c in cases})==len(sample)

def metrics(group):
    values=sorted(c['ms'] for c in group)
    failures=sum(c['result']=='fail' for c in group)
    return {'n':len(group),'passed':len(group)-failures,'failed':failures,
            'median_ms':round(statistics.median(values),1),
            'p95_ms':values[math.ceil(len(values)*0.95)-1] if len(values)>=20 else None}
suffix='-dev' if '--dev' in sys.argv else '-smoke' if '--smoke' in sys.argv else ''
families={name:metrics([c for c in cases if c['family']==name]) for name in sorted({c['family'] for c in cases})}
stats=metrics(cases)
splits={name:metrics([c for c in cases if profiles[c['persona']-1]['split']==name]) for name in {p['split'] for p in sample}}
calls=sum(len(c['steps']) for c in cases)
report={'input_hash':fingerprint,'customers':sample,'families':families,'summary':stats,'splits':splits,
        'blocked_provider_attempts':len(blocked_events),'calls':calls,'cases':cases}
(out/f'audit48-journeys{suffix}.json').write_text(json.dumps(report,indent=2),'utf-8')
lines=['# Zova commercial journey audit','',
       f'{len(sample)} synthetic customers, {len(cases)} multi-step cases across {len(families)} families, {calls} in-process HTTP steps.',
       f'{stats["passed"]} passed, {stats["failed"]} failed. {len(blocked_events)} unexpected attempts blocked.',
       'Cases reuse workflows across different accounts, social portfolios, plans and data. They are not independent human usability tests.',
       'Disposable SQLite with subscription requirements enabled. Independent holdout profiles use the same assertions.',
       'Synthetic Apple receipts, locally signed identity tokens, mocked provider and AI responses, in-memory email, no scheduler worker.',
       'Social fixtures model stored connections. No live OAuth, real subscriptions, Apple confirmation, delivery, external AI, posting, device rendering or accessibility is certified.',
       'Elapsed times include FastAPI, local database, fixtures and assertions for each whole case. They are not iPhone or deployment timings.',
       'Nearest-rank p95 shown for at least 20 cases. See the JSON for per-step status and duration.','',
       '| Segment | Cases | Passed | Failed | Median ms | p95 ms |','|---|---:|---:|---:|---:|---:|']
for name,r in {'Total':stats,**splits,**families}.items():
    lines.append(f'| {name} | {r["n"]} | {r["passed"]} | {r["failed"]} | {r["median_ms"]} | {r["p95_ms"] or "—"} |')
lines+=['','## Failure detail','']+[f'- {c["persona"]} {c["family"]} — {c["failure"]}' for c in cases if c['result']=='fail']
lines+=['','Input SHA-256 '+fingerprint]
(out/f'audit48-qa{suffix}.md').write_text('\n'.join(lines)+'\n','utf-8')
print(json.dumps(stats),splits,flush=True)
sys.exit(int(bool(stats['failed'] or blocked_events)))
