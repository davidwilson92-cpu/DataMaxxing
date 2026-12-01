from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import jwt
from oauthlib.oauth1 import Client as OAuth1Client
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.gzip import GZipMiddleware
from .assets import PublicAssets, url as asset_url
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from . import ai, billing, brands, allowances, customer_service, readiness, distribution
from .connections import connection_options, safe_login_next
from .db import (
    Activity, AuthIdentity, AuthState, Creator, CreatorPreferences, Draft, MediaAsset, OAuth2Connection, OAuthState,
    PostLog, Publication, ScheduledPost, SessionLocal, SocialConnection, User, DeletionRequest, get_db, get_preferences, utcnow,
)
from .scheduler import loop as scheduler_loop, process_due
from .security import revoke_session, current_user, decrypt, encrypt, hash_api_key, hash_password, make_state, make_user_session, verify_password, session_secret
from .user_data import normalize_country, normalize_email, normalize_name
from .social import (
    INSTAGRAM_SCOPES, INSTAGRAM_FACEBOOK_SCOPES, META_SCOPES, TIKTOK_SCOPES, X_SCOPES, analytics_for_user, instagram_authorize_url, instagram_exchange, meta_authorize_url, meta_exchange,
    publish_platform, publishing_context, recent_content_for_user, recent_posts_for_user, resolve_tiktok_post, tiktok_authorize_url, tiktok_exchange, upsert_connection, x_authorize_url, x_exchange,
)
from .storage import save_bytes
from .work_summary import draft_title, work_summary

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("nova")
# OAuth exchanges put secrets and short-lived codes in query parameters. Never
# allow the HTTP client to print those request URLs into provider logs.
logging.getLogger("httpx").setLevel(logging.WARNING)

HERE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.globals['asset_url'] = asset_url


def base_url() -> str:
    value = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    return value or "http://localhost:8000"


def subscription_guard(user: User) -> None:
    if not billing.has_access(user):
        raise HTTPException(status_code=402, detail="An active Zova subscription is required")


def template_context(request: Request, user: User | None = None, **kwargs: Any) -> dict[str, Any]:
    if user and not hasattr(request.state,'brand_id'):
        with SessionLocal() as context_db:brands.bind_request(context_db,request)
    brand = brands.context(user, getattr(request.state, 'brand_id', 0)) if user else None
    native_shell = request.cookies.get('nova_session', '').startswith('ios.')
    return {"request": request, "user": user, "brand": brand, "native_shell": native_shell, "connections": connection_options(), **customer_service.context(), **kwargs}


def set_user_cookie(response: RedirectResponse | JSONResponse, user: User, expected_auth_version: int | None = None) -> None:
    response.set_cookie(
        "nova_session", make_user_session(user.id, expected_auth_version=expected_auth_version), max_age=30 * 86400, httponly=True,
        secure=base_url().startswith("https://"), samesite="lax", path="/",
    )


def learn_voice_from_socials(db: Session, user_id: int) -> dict[str, Any] | None:
    posts = recent_content_for_user(db, user_id)
    if not posts:
        return None
    with allowances.ai_action(db, user_id):
        profile = ai.infer_voice_profile("\n\n--- POST ---\n\n".join(posts))
        from .voice_memory import save_learning, snapshot, lock_active_owner
        lock_active_owner(db, user_id)
        prefs = get_preferences(db, user_id)
        save_learning(prefs, profile, posts)
        db.commit()
        return {**profile, **snapshot(prefs), "posts_scanned": len(posts)}


def _state_row(db: Session, raw_state: str, platform: str) -> OAuthState:
    row = db.scalar(select(OAuthState).where(OAuthState.state_hash == hash_api_key(raw_state), OAuthState.platform == platform, OAuthState.used.is_(False)))
    if not row:
        raise HTTPException(400, "Invalid or already-used OAuth state")
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
    if created < utcnow() - timedelta(minutes=20):
        raise HTTPException(400, "OAuth connection request expired. Please try again.")
    row.used = True; db.commit()
    return row


def _new_state(db: Session, user_id: int, platform: str, verifier: str | None = None) -> str:
    state = make_state()
    db.add(OAuthState(user_id=user_id, brand_id=db.info.get('brand_id',0), platform=platform, state_hash=hash_api_key(state), encrypted_code_verifier=encrypt(verifier) if verifier else None))
    db.commit()
    return state


def bearer_token(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Invalid or missing API key", headers={"WWW-Authenticate": "Bearer"})
    return token


def require_legacy_creator(authorization: Annotated[str | None, Header()] = None, db: Session = Depends(get_db)) -> Creator:
    token = bearer_token(authorization)
    creator = db.scalar(select(Creator).where(Creator.api_key_hash == hash_api_key(token), Creator.active.is_(True)))
    if not creator:
        raise HTTPException(401, "Invalid or inactive creator API key")
    return creator


def _legacy_x_token(connection: OAuth2Connection, db: Session) -> str:
    expires = connection.expires_at
    if expires and expires.tzinfo is None: expires = expires.replace(tzinfo=timezone.utc)
    if expires and expires <= utcnow() + timedelta(minutes=2):
        if not connection.encrypted_refresh_token: raise RuntimeError("X connection expired")
        client_id = os.environ.get("X_OAUTH2_CLIENT_ID", ""); client_secret = os.environ.get("X_OAUTH2_CLIENT_SECRET", "")
        data = {"grant_type": "refresh_token", "refresh_token": decrypt(connection.encrypted_refresh_token)}
        auth = (client_id, client_secret) if client_secret else None
        if not client_secret: data["client_id"] = client_id
        r = httpx.post("https://api.x.com/2/oauth2/token", data=data, auth=auth, timeout=30.0)
        if r.status_code >= 400: raise RuntimeError("X token refresh failed")
        payload = r.json(); connection.encrypted_access_token = encrypt(payload["access_token"])
        if payload.get("refresh_token"): connection.encrypted_refresh_token = encrypt(payload["refresh_token"])
        connection.expires_at = utcnow() + timedelta(seconds=max(int(payload.get("expires_in", 7200))-60,60)); db.commit()
        return payload["access_token"]
    return decrypt(connection.encrypted_access_token)


def publish_legacy_creator(text: str, creator: Creator, db: Session) -> dict[str, str]:
    row = PostLog(creator_id=creator.id, text=text, status="attempted"); db.add(row); db.commit(); db.refresh(row)
    try:
        oauth = db.scalar(select(OAuth2Connection).where(OAuth2Connection.creator_id == creator.id))
        if oauth:
            token = _legacy_x_token(oauth, db)
            r = httpx.post("https://api.x.com/2/tweets", headers={"Authorization": f"Bearer {token}", "Content-Type":"application/json"}, json={"text": text}, timeout=30.0)
            if r.status_code >= 400: raise RuntimeError('X rejected the publishing request')
            pid = str(r.json()["data"]["id"])
        else:
            signer = OAuth1Client(decrypt(creator.encrypted_x_api_key), client_secret=decrypt(creator.encrypted_x_api_secret), resource_owner_key=decrypt(creator.encrypted_x_access_token), resource_owner_secret=decrypt(creator.encrypted_x_access_token_secret))
            url, headers, payload = signer.sign('https://api.x.com/2/tweets', http_method='POST', body=json.dumps({'text':text}), headers={'Content-Type':'application/json'})
            r = httpx.post(url, headers=headers, content=payload, timeout=30.0)
            if r.status_code >= 400: raise RuntimeError('X rejected the publishing request')
            pid = str(r.json()['data']['id'])
        row.status="published"; row.x_post_id=pid; db.commit()
        return {"post_id": pid, "url": f"https://x.com/{creator.x_username}/status/{pid}"}
    except Exception as exc:
        row.status="failed"; row.error="X could not confirm this request. Check the destination before retrying."; db.commit()
        raise HTTPException(502,row.error) from None


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .runtime import validate_runtime
    mode = validate_runtime()
    bootstrap_legacy_account()
    task = asyncio.create_task(scheduler_loop()) if mode == 'embedded' else None
    from .discovery_jobs import loop as discovery_loop
    discovery_task = asyncio.create_task(discovery_loop()) if mode != 'disabled' else None
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
        if discovery_task is not None:
            discovery_task.cancel()
            try: await discovery_task
            except asyncio.CancelledError: pass


app = FastAPI(title="Zova Social Publishing", version="5.1.0", lifespan=lifespan)
from .request_security import SecurityMiddleware, allowed_request
from .recovery import router as recovery_router
from .body_limit import BodyLimitMiddleware
app.add_middleware(BodyLimitMiddleware)
app.include_router(recovery_router)
from .ai_consent import router as ai_consent_router
app.include_router(ai_consent_router)
from .native_presentation import router as native_presentation_router
app.include_router(native_presentation_router)
from .schedule_routes import router as schedule_router
app.include_router(schedule_router)
from .strategy import router as strategy_router, strategy_context
from .series import router as series_router
app.include_router(strategy_router)
app.include_router(series_router)
from .campaigns import router as campaign_router
app.include_router(campaign_router)
from .campaign_controls import router as campaign_controls_router
app.include_router(campaign_controls_router)

@app.get('/campaigns', response_class=HTMLResponse)
def campaign_page(request:Request, db:Session=Depends(get_db)):
    from .campaigns import has_campaign_access
    user = current_user(request)
    return templates.TemplateResponse(request, "campaigns.html", template_context(request,user,premium=has_campaign_access(db,user.id)))

app.mount("/static", GZipMiddleware(PublicAssets(directory=str(HERE / "static")), compresslevel=4), name="static")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/v1/auth/"):
        return JSONResponse({"detail": "Invalid sign-in request."}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(HTTPException)
async def authentication_error(request: Request, exc: HTTPException):
    # Only browser pages redirect. APIs and OAuth callbacks retain their errors.
    private_pages = {"/studio", "/campaigns", "/account", "/account/deletion", "/brands", "/analytics", "/drafts", "/subscribe",
                     "/onboarding/socials", "/onboarding/writing-style", "/onboarding/complete"}
    connection_path = request.url.path
    oauth_starts = {value["start"]: f"/connect/{key}" for key, value in connection_options().items()}
    oauth_starts["/oauth/instagram/facebook/start"] = "/connect/instagram"
    if exc.status_code == 401 and request.method == "GET" and (connection_path.startswith("/connect/") or connection_path in oauth_starts):
        destination = safe_login_next(oauth_starts.get(connection_path, connection_path))
        return RedirectResponse("/login?next=" + quote_plus(destination), status_code=303)
    if exc.status_code == 401 and request.method == "GET" and request.url.path in private_pages:
        path = request.url.path
        if path == "/studio":
            for section in ("intro", "strategy"):
                if request.query_params.get(section) == "1":
                    path = f"/studio?{section}=1"
                    break
        destination = safe_login_next(path)
        return RedirectResponse("/login?next=" + quote_plus(destination), status_code=303)
    return await http_exception_handler(request, exc)


def bootstrap_legacy_account() -> None:
    needed = ["BOOTSTRAP_CREATOR_API_KEY","X_API_KEY","X_API_SECRET","X_ACCESS_TOKEN","X_ACCESS_TOKEN_SECRET","X_USERNAME"]
    if not all(os.environ.get(x) for x in needed): return
    username = os.environ["X_USERNAME"].lstrip("@")
    with SessionLocal() as db:
        if db.scalar(select(Creator).where(Creator.x_username == username)): return
        db.add(Creator(name=os.environ.get("BOOTSTRAP_CREATOR_NAME") or username, x_username=username, api_key_hash=hash_api_key(os.environ["BOOTSTRAP_CREATOR_API_KEY"]), encrypted_x_api_key=encrypt(os.environ["X_API_KEY"]), encrypted_x_api_secret=encrypt(os.environ["X_API_SECRET"]), encrypted_x_access_token=encrypt(os.environ["X_ACCESS_TOKEN"]), encrypted_x_access_token_secret=encrypt(os.environ["X_ACCESS_TOKEN_SECRET"])))
        db.commit(); log.info("Bootstrapped legacy X creator @%s", username)


# ---------- Pages + auth ----------
@app.get("/health")
def health() -> dict[str, str]: return {"status":"ok","version":"5.1.0","brand":"Zova"}

@app.get("/tiktokH8OfSOj6UphrBG5ccohezZ2qB7ZV5Oig.txt", response_class=HTMLResponse)
def tiktok_site_verification():
    return HTMLResponse("tiktok-developers-site-verification=H8OfSOj6UphrBG5ccohezZ2qB7ZV5Oig", media_type="text/plain")

@app.get("/tiktokLhw6i0tawgVTxG8CrhbsX1BM6xPj2hzj.txt", response_class=HTMLResponse)
def tiktok_sandbox_site_verification():
    return HTMLResponse("tiktok-developers-site-verification=Lhw6i0tawgVTxG8CrhbsX1BM6xPj2hzj", media_type="text/plain")

@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    try: user = current_user(request)
    except HTTPException: user = None
    return templates.TemplateResponse(request, "landing.html", template_context(request, user))

@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request, error: str | None = None):
    import pycountry
    saved = {}
    try:
        saved=json.loads(decrypt(request.cookies.get("zova_signup_input","")))
        if saved.get("expires",0)<utcnow().timestamp(): saved={}
    except Exception: saved={}
    return templates.TemplateResponse(request, "auth.html", template_context(request, heading="Create your Zova account", subheading="Use your email to create a workspace. Connect your social accounts afterwards, or skip that step.", action="/signup", button="Create Zova account", saved=saved, countries=sorted(pycountry.countries,key=lambda c:c.name), error=error, apple_ready=apple_configured()))

@app.post("/signup")
def signup(request: Request, background_tasks: BackgroundTasks, name: Annotated[str, Form()], email: Annotated[str, Form()], password: Annotated[str, Form()], password_confirmation: Annotated[str, Form()], country: Annotated[str, Form()] = "", accept_terms: Annotated[str | None, Form()] = None, marketing_consent: Annotated[str | None, Form()] = None, db: Session=Depends(get_db)):
    def retry(location, status=303):
        response=RedirectResponse(location,status)
        response.set_cookie('zova_signup_input',encrypt(json.dumps({'name':name[:160],'email':email[:320],'country':country[:2],'expires':utcnow().timestamp()+600})),max_age=600,httponly=True,secure=base_url().startswith('https://'),samesite='lax',path='/signup')
        return response
    try:
        email, name, country = normalize_email(email), normalize_name(name), normalize_country(country) if country else ""
    except ValueError as exc:
        return retry(f"/signup?error={quote_plus(str(exc))}", 303)
    if accept_terms != "yes": return retry("/signup?error=Please+accept+the+Terms+and+Privacy+Policy",303)
    if password != password_confirmation: return retry("/signup?error=Passwords+do+not+match",303)
    if not 10 <= len(password) <= 256: return retry("/signup?error=Use+a+password+of+at+least+10+characters",303)
    if db.scalar(select(User).where(User.email==email)): return retry("/signup?error=An+account+with+that+email+already+exists",303)
    now = utcnow()
    consent = marketing_consent == "yes"
    user=User(email=email,display_name=name,country_code=country,password_hash=hash_password(password),terms_accepted_at=now,marketing_consent=consent,marketing_consent_at=now if consent else None); db.add(user); db.commit(); db.refresh(user)
    db.info.update(brand_id=0,brand_user_id=user.id);request.state.brand_id=0
    get_preferences(db,user.id)
    readiness.event(user.id,'signup',user.id)
    distribution.record_signup(user.id,request)
    from .verification import welcome_verification
    welcome_verification(user, background_tasks)
    from .mobile_auth import resume_destination
    resp=RedirectResponse(resume_destination(request.cookies.get('zova_mobile_grant'), db) or "/onboarding/socials",303); set_user_cookie(resp,user); resp.delete_cookie("zova_brand",path="/"); resp.delete_cookie("zova_onboarding",path="/"); resp.delete_cookie("zova_signup_input",path="/signup"); return resp

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str | None = None):
    return templates.TemplateResponse(request, "auth.html", template_context(request, heading="Welcome back", subheading="Sign in with your Zova email and password, not your social account password.", action="/login", button="Log in to Zova", error=error, login_next=safe_login_next(request.query_params.get("next")), apple_ready=apple_configured()))


def apple_configured() -> bool:
    return all(os.environ.get(k) for k in ("APPLE_CLIENT_ID", "APPLE_TEAM_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY"))


def apple_client_secret() -> str:
    now = int(datetime.now(timezone.utc).timestamp())
    key = os.environ["APPLE_PRIVATE_KEY"].replace("\\n", "\n")
    return jwt.encode({"iss": os.environ["APPLE_TEAM_ID"], "iat": now, "exp": now + 300, "aud": "https://appleid.apple.com", "sub": os.environ["APPLE_CLIENT_ID"]}, key, algorithm="ES256", headers={"kid": os.environ["APPLE_KEY_ID"]})


@app.get("/auth/apple/start")
def apple_start(request: Request, intent: str = "login", db: Session = Depends(get_db)):
    if not apple_configured(): raise HTTPException(503, "Sign in with Apple is not configured")
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    from .mobile_auth import resume_destination
    native_resume = resume_destination(request.cookies.get('zova_mobile_grant'), db)
    if native_resume:
        # Persist the entire opaque state hash. This survives Apple's cross-site
        # form_post without depending on a SameSite=Lax browser cookie.
        state += '.' + native_resume.rsplit('/', 1)[1]
    db.add(AuthState(provider="apple", state_hash=hash_api_key(state), nonce_hash=hash_api_key(nonce), intent="signup" if intent == "signup" else "login")); db.commit()
    params = httpx.QueryParams({"client_id": os.environ["APPLE_CLIENT_ID"], "redirect_uri": os.environ.get("APPLE_REDIRECT_URI", f"{base_url()}/auth/apple/callback"), "response_type": "code id_token", "response_mode": "form_post", "scope": "name email", "state": state, "nonce": nonce})
    return RedirectResponse(f"https://appleid.apple.com/auth/authorize?{params}", 302)


@app.post("/auth/apple/callback")
def apple_callback(code: Annotated[str | None, Form()] = None, id_token: Annotated[str | None, Form()] = None, state: Annotated[str | None, Form()] = None, error: Annotated[str | None, Form()] = None, user: Annotated[str | None, Form()] = None, db: Session = Depends(get_db)):
    if error or not code or not id_token or not state: return RedirectResponse("/login?error=Apple+sign-in+was+cancelled", 303)
    row = db.scalar(select(AuthState).where(AuthState.state_hash == hash_api_key(state), AuthState.provider == "apple", AuthState.used.is_(False)))
    if not row or row.created_at.replace(tzinfo=row.created_at.tzinfo or timezone.utc) < utcnow() - timedelta(minutes=10): raise HTTPException(400, "Invalid or expired Apple sign-in state")
    row.used = True; db.commit()
    token_response = httpx.post("https://appleid.apple.com/auth/token", data={"client_id": os.environ["APPLE_CLIENT_ID"], "client_secret": apple_client_secret(), "code": code, "grant_type": "authorization_code", "redirect_uri": os.environ.get("APPLE_REDIRECT_URI", f"{base_url()}/auth/apple/callback")}, timeout=30.0)
    if token_response.status_code >= 400: raise HTTPException(502, "Apple token exchange failed")
    jwks = jwt.PyJWKClient("https://appleid.apple.com/auth/keys")
    claims = jwt.decode(id_token, jwks.get_signing_key_from_jwt(id_token).key, algorithms=["RS256"], audience=os.environ["APPLE_CLIENT_ID"], issuer="https://appleid.apple.com")
    if hash_api_key(str(claims.get("nonce", ""))) != row.nonce_hash: raise HTTPException(400, "Invalid Apple sign-in nonce")
    subject, email = str(claims["sub"]), str(claims.get("email") or "").strip().lower()
    display_name = ""
    if user:
        try:
            apple_user = json.loads(user)
            apple_name = apple_user.get("name") or {}
            display_name = normalize_name(" ".join(filter(None, (apple_name.get("firstName"), apple_name.get("lastName")))))
        except (json.JSONDecodeError, TypeError, ValueError):
            display_name = ""
    identity = db.scalar(select(AuthIdentity).where(AuthIdentity.provider == "apple", AuthIdentity.subject == subject))
    user = db.get(User, identity.user_id) if identity else (db.scalar(select(User).where(User.email == email)) if email else None)
    created = user is None
    if created:
        now = utcnow()
        user = User(email=email or f"apple-{hash_api_key(subject)[:20]}@private.zova.invalid", display_name=display_name, password_hash=hash_password(secrets.token_urlsafe(48)), email_verified_at=now if claims.get("email_verified") in {True, "true"} else None, last_login_at=now, terms_accepted_at=now); db.add(user); db.commit(); db.refresh(user)
        db.info.update(brand_id=0,brand_user_id=user.id);request.state.brand_id=0
        get_preferences(db,user.id)
    else:
        if display_name and not user.display_name:
            user.display_name = display_name
        user.last_login_at = utcnow()
        db.commit()
    if not identity: db.add(AuthIdentity(user_id=user.id, provider="apple", subject=subject)); db.commit()
    if created:
        readiness.event(user.id,'signup',user.id)
        distribution.record_signup(user.id,request)
    from .mobile_auth import resume_destination
    native_resume = resume_destination(state.partition('.')[2], db)
    resp = RedirectResponse(native_resume or ("/onboarding/socials" if created else "/studio"), 303); set_user_cookie(resp, user); resp.delete_cookie("zova_brand",path="/"); resp.delete_cookie("zova_onboarding",path="/"); return resp

@app.post("/login")
def login(request: Request,email:Annotated[str,Form()],password:Annotated[str,Form()],next:Annotated[str,Form()]="/studio",db:Session=Depends(get_db)):
    from .security import authenticate_password
    destination = safe_login_next(next)
    identity = authenticate_password(db, email, password)
    if identity is None:
        return RedirectResponse("/login?error=Incorrect+email+or+password&next="+quote_plus(destination),303)
    user, verified_version = identity
    db.commit()
    resp=RedirectResponse(destination,303); set_user_cookie(resp,user,verified_version); resp.delete_cookie("zova_brand",path="/"); resp.delete_cookie("zova_onboarding",path="/"); return resp

@app.post("/logout")
def logout(request: Request):
    revoke_session(request.cookies.get("nova_session"))
    resp=RedirectResponse("/",303); resp.delete_cookie("nova_session",path="/"); resp.delete_cookie("zova_brand",path="/"); return resp

@app.get("/subscribe", response_class=HTMLResponse)
def subscribe(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    info=billing.summary(db,user)
    return templates.TemplateResponse(request,"membership.html",template_context(request,user,billing_info=info,usage=allowances.summary(db,user.id),catalog=allowances.PLANS,subscription_required=billing.require_subscription()))

@app.get('/brands', response_class=HTMLResponse)
def brand_settings(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    return templates.TemplateResponse(request,'brands.html',template_context(request,user))

@app.post('/brands')
def create_brand(request:Request,name:Annotated[str,Form()],db:Session=Depends(get_db)):
    from .db import Brand
    user=current_user(request)
    name=name.strip()
    if not name or len(name)>100:raise HTTPException(400,'Use a brand name between 1 and 100 characters.')
    allowances.brand_slot(db,user.id)
    row=Brand(user_id=user.id,name=name);db.add(row);db.commit();db.refresh(row)
    response=RedirectResponse('/studio',303)
    response.set_cookie('zova_brand',str(row.id),httponly=True,secure=base_url().startswith('https://'),samesite='lax',max_age=30*86400)
    return response


class BrandCreateRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    name: str = Field(strict=True, min_length=1, max_length=1000)


@app.post('/api/brand-creations/{operation_id}')
def api_brand_creation(operation_id:UUID,body:BrandCreateRequest,request:Request,db:Session=Depends(get_db)):
    from .brand_creation import create
    return create(db,current_user(request),operation_id,body.name)


@app.get('/api/brand-creations/{operation_id}')
def api_brand_creation_outcome(operation_id:UUID,request:Request,db:Session=Depends(get_db)):
    from .brand_creation import outcome
    return outcome(db,current_user(request).id,operation_id)


@app.post('/api/brand-creations/{operation_id}/cancel')
def api_cancel_brand_creation(operation_id:UUID,request:Request,db:Session=Depends(get_db)):
    from .brand_creation import cancel
    return cancel(db,current_user(request),operation_id)

@app.post('/brands/switch')
def switch_brand(request:Request,brand_id:Annotated[int,Form()],db:Session=Depends(get_db)):
    from .db import Brand
    user=current_user(request)
    row=db.get(Brand,brand_id) if brand_id else None
    if brand_id and (not row or row.user_id!=user.id):raise HTTPException(404,'Brand workspace not found')
    response=RedirectResponse('/studio',303)
    response.set_cookie('zova_brand',str(brand_id),httponly=True,secure=base_url().startswith('https://'),samesite='lax',max_age=30*86400)
    return response

@app.post('/brands/{brand_id}/name')
def rename_brand(brand_id:int,request:Request,name:Annotated[str,Form()],db:Session=Depends(get_db)):
    from .brand_names import rename
    if not 0<=brand_id<=2**31-1:raise HTTPException(422,'Invalid brand identifier')
    rename(db,current_user(request),brand_id,name)
    return RedirectResponse('/brands',303)


class BrandRenameRequest(BrandCreateRequest):
    revision: int = Field(strict=True, ge=0, le=2147483646)
    creation_identity: UUID


@app.get('/api/brands/{brand_id}/name')
def api_brand_name(brand_id:int,request:Request,db:Session=Depends(get_db)):
    from .brand_names import snapshot
    if not 0<=brand_id<=2**31-1:raise HTTPException(422,'Invalid brand identifier')
    return snapshot(db,current_user(request).id,brand_id)


@app.post('/api/brands/{brand_id}/name/checked')
def api_rename_checked_brand(brand_id:int,body:BrandRenameRequest,request:Request,db:Session=Depends(get_db)):
    from .brand_names import rename
    if not 0<=brand_id<=2**31-1:raise HTTPException(422,'Invalid brand identifier')
    return rename(db,current_user(request),brand_id,body.name,body.revision,str(body.creation_identity))

@app.get("/billing/checkout")
def checkout_link(request:Request):
    current_user(request)
    if not billing.checkout_enabled():raise HTTPException(409,"Paid checkout is disabled during testing.")
    return RedirectResponse('/subscribe',303)

@app.post("/billing/checkout")
def billing_checkout(request:Request,plan:str=Form('monthly'),db:Session=Depends(get_db)):
    user=db.get(User,current_user(request).id)
    if not billing.checkout_enabled():raise HTTPException(409,"Checkout is disabled. Your current access is unchanged.")
    try:url=billing.create_checkout(db,user,base_url(),plan)
    except (RuntimeError,ValueError) as exc:
        db.rollback();return RedirectResponse('/subscribe?error='+quote_plus(str(exc)),303)
    return RedirectResponse(url,303)

@app.get("/billing/success")
def billing_success(request:Request,session_id:str=Query(...),db:Session=Depends(get_db)):
    user=db.get(User,current_user(request).id)
    if not allowed_request(f"billing-return:{user.id}",20,300):raise HTTPException(429,"Please wait before refreshing billing again.")
    try:billing.verify_return(db,user,session_id)
    except PermissionError:raise HTTPException(403,"Checkout session does not belong to this account")
    except ValueError:raise HTTPException(400,"Invalid checkout session")
    except RuntimeError:
        db.rollback();return RedirectResponse('/subscribe?pending=1',303)
    return RedirectResponse('/subscribe?returned=1',303)

@app.get("/billing/portal")
def portal_link(request:Request):
    current_user(request)
    return RedirectResponse('/subscribe',303)

@app.post("/billing/portal")
def billing_portal(request:Request,db:Session=Depends(get_db)):
    user=db.get(User,current_user(request).id)
    try:url=billing.create_portal(db,user,base_url())
    except (RuntimeError,ValueError) as exc:
        db.rollback();return RedirectResponse('/subscribe?error='+quote_plus(str(exc)),303)
    return RedirectResponse(url,303)

@app.post("/billing/refresh")
def billing_refresh(request:Request,db:Session=Depends(get_db)):
    user=db.get(User,current_user(request).id)
    try:billing.refresh(db,user)
    except RuntimeError:
        db.rollback();return RedirectResponse('/subscribe?pending=1',303)
    return RedirectResponse('/subscribe',303)

@app.post("/billing/webhook")
async def billing_webhook(request:Request,db:Session=Depends(get_db)):
    raw=await request.body()
    if not billing.verify_webhook(raw,request.headers.get('stripe-signature','')):raise HTTPException(400,"Invalid Stripe signature")
    try:
        event=json.loads(raw)
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(billing.apply_event,db,event)
    except (ValueError,TypeError):
        db.rollback();raise HTTPException(400,"Invalid Stripe event")
    except RuntimeError:
        db.rollback();raise HTTPException(503,"Billing sync unavailable; retry this event")
    return {'received':True}

@app.get("/security",response_class=HTMLResponse)
def security_page(request:Request):
    try:user=current_user(request)
    except HTTPException:user=None
    return templates.TemplateResponse(request, "security.html",template_context(request,user,contact_email=os.environ.get("PRIVACY_CONTACT_EMAIL","privacy@zova-social.com")))

@app.get("/privacy",response_class=HTMLResponse)
@app.get("/privacy-policy",response_class=HTMLResponse)
def privacy_policy(request:Request):
    try:user=current_user(request)
    except HTTPException:user=None
    return templates.TemplateResponse(request, "privacy.html",template_context(request,user,contact_email=os.environ.get("PRIVACY_CONTACT_EMAIL","privacy@zova-social.com"),legal_name=os.environ.get("LEGAL_ENTITY_NAME","Zova Social Limited")))

@app.get("/terms",response_class=HTMLResponse)
@app.get("/terms-of-service",response_class=HTMLResponse)
def terms_of_service(request:Request):
    try:user=current_user(request)
    except HTTPException:user=None
    return templates.TemplateResponse(request, "terms.html",template_context(request,user,contact_email=os.environ.get("LEGAL_CONTACT_EMAIL") or os.environ.get("PRIVACY_CONTACT_EMAIL","legal@zova-social.com"),legal_name=os.environ.get("LEGAL_ENTITY_NAME","Zova Social Limited")))

@app.get("/refunds",response_class=HTMLResponse)
@app.get("/refund-policy",response_class=HTMLResponse)
def refund_policy(request:Request):
    try:user=current_user(request)
    except HTTPException:user=None
    return templates.TemplateResponse(request, "refunds.html",template_context(request,user,contact_email=os.environ.get("REFUND_CONTACT_EMAIL") or os.environ.get("BILLING_CONTACT_EMAIL","billing@zova-social.com"),legal_name=os.environ.get("LEGAL_ENTITY_NAME","Zova Social Limited")))

@app.get("/data-deletion",response_class=HTMLResponse)
def data_deletion_instructions(request:Request):
    try:user=current_user(request)
    except HTTPException:user=None
    return templates.TemplateResponse(request, "data_deletion.html",template_context(request,user,contact_email=os.environ.get("PRIVACY_CONTACT_EMAIL","privacy@zova-social.com")))

@app.get("/account/deletion", response_class=HTMLResponse)
def account_deletion(request: Request):
    user = current_user(request)
    from .account_deletion import proof_for
    return templates.TemplateResponse(request, "account_deletion.html", template_context(request, user,proof=proof_for(request.cookies.get('nova_session',''))))

@app.post("/account/deletion")
def request_account_deletion(request: Request, confirmation: Annotated[str, Form()]='', current_password: Annotated[str, Form()]='', proof: Annotated[str, Form()]=''):
    user = current_user(request)
    from .account_deletion import check_proof, initiate
    if not allowed_request(f'account-deletion:{user.id}',5,900):
        raise HTTPException(429,'Please wait before trying account deletion again.')
    if not check_proof(request.cookies.get('nova_session',''),proof):
        raise HTTPException(400,'This confirmation expired. Reopen Delete account and try again.')
    if confirmation.strip() != 'DELETE':
        raise HTTPException(400,'Type DELETE to confirm account deletion.')
    with SessionLocal() as account_db:
        code=initiate(account_db,user.id,current_password)
    response=RedirectResponse(f'/data-deletion/status/{code}',303)
    response.delete_cookie('nova_session',path='/')
    response.delete_cookie('zova_brand',path='/')
    return response

@app.post("/data-deletion/callback")
async def meta_data_deletion_callback(request:Request,db:Session=Depends(get_db)):
    form=await request.form(); signed=str(form.get("signed_request") or "")
    try:
        encoded_sig,encoded_payload=signed.split(".",1)
        decode=lambda value:base64.urlsafe_b64decode(value+"="*(-len(value)%4))
        payload=json.loads(decode(encoded_payload))
        secrets_to_try=[value.encode() for value in (os.environ.get("INSTAGRAM_APP_SECRET"),os.environ.get("META_APP_SECRET")) if value]
        supplied=decode(encoded_sig)
        if not secrets_to_try or not any(hmac.compare_digest(supplied,hmac.new(secret,encoded_payload.encode(),hashlib.sha256).digest()) for secret in secrets_to_try):raise ValueError("signature")
        external_id=str(payload.get("user_id") or "")
        if not external_id:raise ValueError("user")
    except Exception:raise HTTPException(400,"Invalid deletion request")
    rows=db.scalars(select(SocialConnection).where(SocialConnection.account_id==external_id,SocialConnection.platform.in_(("instagram","facebook")))).all()
    for row in rows:
        row.active=False;row.encrypted_access_token="";row.encrypted_refresh_token=None
        row.encrypted_audio_user_token=None;row.audio_user_token_expires_at=None
    confirmation=secrets.token_urlsafe(24)
    db.add(DeletionRequest(code=confirmation,subject_hash=hash_api_key(external_id),status="connection_removed"))
    db.commit()
    return {"url":f"{base_url()}/data-deletion/status/{confirmation}","confirmation_code":confirmation}

@app.get("/data-deletion/status/{confirmation_code}",response_class=HTMLResponse)
def data_deletion_status(request:Request,confirmation_code:str,db:Session=Depends(get_db)):
    row=db.get(DeletionRequest,confirmation_code)
    if not row: raise HTTPException(404,"Deletion request not found")
    from .deletion_policy import timing
    return templates.TemplateResponse(request, "data_deletion_status.html",template_context(request,None,confirmation_code=row.code,deletion=row,deletion_timing=timing(row)))

@app.get("/studio",response_class=HTMLResponse)
def studio(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    readiness.event(user.id,'visit',utcnow().strftime('%Y-%m-%d'))
    connections={}
    for row in db.scalars(select(SocialConnection).where(SocialConnection.user_id==user.id,SocialConnection.active.is_(True))).all():
        connections.setdefault(row.platform,[]).append(row.username or row.account_id or "Connected account")
    return templates.TemplateResponse(request, "studio.html",template_context(request,user,subscription_blocked=not billing.has_access(user),studio_connections=connections,studio_prefs=get_preferences(db,user.id)))

@app.post('/api/studio/intro/claim')
def claim_studio_intro(request: Request, db: Session = Depends(get_db)):
    user = current_user(request)
    # Atomic across tabs/devices; no analytics or content is recorded.
    result = db.execute(update(User).where(User.id == user.id, User.studio_intro_pending.is_(True)).values(studio_intro_pending=False))
    db.commit()
    return {'show': result.rowcount == 1}

@app.get("/drafts",response_class=HTMLResponse)
def drafts_page(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    query=request.query_params.get("q","").strip()[:200]
    statement=select(Draft).where(Draft.user_id==user.id)
    if 'post' in request.query_params:
        post=request.query_params['post']
        statement=statement.where(Draft.id==(int(post) if post.isascii() and post.isdigit() and len(post)<=18 else -1))
    selected_status=request.query_params.get('status','all')
    if selected_status not in {'all','draft','scheduled','published','needs_review','awaiting_results'}:selected_status='all'
    if selected_status=='awaiting_results':statement=statement.where(Draft.id.in_(select(Publication.draft_id).where(Publication.user_id==user.id,Publication.brand_id==db.info.get('brand_id',0),Publication.status.in_(('unknown','pending','publishing','queued')))))
    elif selected_status=='needs_review':statement=statement.where(Draft.status.in_(('needs_review','failed','partial')))
    elif selected_status=='draft':statement=statement.where(Draft.status.in_(('draft','cancelled')))
    elif selected_status!='all':statement=statement.where(Draft.status==selected_status)
    if query:statement=statement.where(or_(Draft.title.icontains(query,autoescape=True),Draft.brief.icontains(query,autoescape=True),Draft.variants_json.icontains(query,autoescape=True),Draft.workspace_json.icontains(query,autoescape=True)))
    try:page=max(1,min(10000,int(request.query_params.get('page','1'))))
    except ValueError:page=1
    rows=db.scalars(statement.order_by(Draft.updated_at.desc(),Draft.id.desc()).offset((page-1)*30).limit(31)).all()
    has_more=len(rows)>30
    rows=rows[:30]
    drafts=[]
    from .workspace import draft_kind
    for row in rows:
        if draft_kind(row) == 'conversation' and 'post' not in request.query_params: continue
        try:platforms=json.loads(row.platforms_json or "[]")
        except (TypeError,json.JSONDecodeError):platforms=[]
        try:
            variants=json.loads(row.variants_json or '{}')
            excerpt=next((str(post)[:240] for value in variants.values() if isinstance(value,dict) for post in value.get('posts',[]) if isinstance(post,str) and post.strip()),'')
        except (TypeError,ValueError,AttributeError):excerpt=''
        drafts.append({"id":row.id,"title":draft_title(row),"revision":row.revision,"brief":row.brief,"excerpt":excerpt,"platforms":platforms,"status":row.status,"created_at":row.created_at,"updated_at":row.updated_at})
    return templates.TemplateResponse(request, "drafts.html",template_context(request,user,drafts=drafts,page=page,has_more=has_more,selected_status=selected_status,work_summary=work_summary(db,user.id)))

@app.post('/drafts/{draft_id}/title')
def rename_draft(draft_id:int,request:Request,title:str=Form(...),revision:int=Form(...),db:Session=Depends(get_db)):
    user=current_user(request)
    if not 0<draft_id<=2**63-1:raise HTTPException(422,'Invalid draft identifier')
    row=db.get(Draft,draft_id)
    if not row or row.user_id!=user.id:raise HTTPException(404,'Draft not found')
    from .workspace import rename_saved_draft
    result=rename_saved_draft(db,row,title=title,revision=revision,auth_version=user.auth_version)
    return {key:result[key] for key in ('saved','title','revision')}


@app.get("/analytics",response_class=HTMLResponse)
def analytics_page(request:Request):
    user=current_user(request)
    return templates.TemplateResponse(request, "analytics.html",template_context(request,user))

@app.get("/onboarding/socials", response_class=HTMLResponse)
def onboarding_socials(request: Request, db: Session = Depends(get_db)):
    user = current_user(request)
    rows = db.scalars(select(SocialConnection).where(SocialConnection.user_id == user.id, SocialConnection.active.is_(True))).all()
    by = {}
    for row in rows: by.setdefault(row.platform, []).append(row)
    response = templates.TemplateResponse(request, "onboarding_socials.html", template_context(request, user, by_platform=by))
    response.set_cookie("zova_onboarding", str(user.id), max_age=1800, httponly=True, secure=base_url().startswith("https://"), samesite="lax", path="/")
    return response

@app.get("/onboarding/writing-style", response_class=HTMLResponse)
def onboarding_writing_style(request: Request, db: Session = Depends(get_db)):
    user = current_user(request)
    connected = db.scalar(select(SocialConnection.id).where(SocialConnection.user_id == user.id, SocialConnection.active.is_(True)).limit(1)) is not None
    return templates.TemplateResponse(request, "onboarding_writing.html", template_context(request, user, prefs=get_preferences(db, user.id), connected=connected))

@app.get("/onboarding/complete")
def onboarding_complete(request: Request):
    current_user(request)
    response = RedirectResponse("/studio", 303); response.delete_cookie("zova_onboarding", path="/"); return response

@app.get("/account",response_class=HTMLResponse)
def account(request:Request,db:Session=Depends(get_db)):
    user=current_user(request); prefs=get_preferences(db,user.id); rows=db.scalars(select(SocialConnection).where(SocialConnection.user_id==user.id,SocialConnection.active.is_(True)).order_by(SocialConnection.id.desc())).all(); by={}
    for r in rows: by.setdefault(r.platform,[]).append(r)
    from .voice_memory import memory
    response=templates.TemplateResponse(request, "account.html",template_context(request,user,prefs=prefs,voice_memory=memory(prefs),by_platform=by,billing_ready=billing.configured()))
    response.delete_cookie("zova_onboarding",path="/")
    return response


def require_admin(request: Request) -> User:
    """Return the signed-in administrator without revealing this page to other users."""
    try:
        user = current_user(request)
    except HTTPException:
        raise HTTPException(404, "Not found")
    allowed = {email.strip().lower() for email in os.environ.get("ADMIN_EMAILS", "").split(",") if email.strip()}
    if user.email.lower() not in allowed or user.email_verified_at is None:
        raise HTTPException(404, "Not found")
    return user


@app.get("/admin/users", response_class=HTMLResponse, include_in_schema=False)
def admin_users(request: Request, q: str = "", subscription: str = "", country: str = "", page: int = 1, db: Session = Depends(get_db)):
    admin = require_admin(request)
    page, page_size = max(page, 1), 50
    query = select(User)
    search = q.strip()[:160]
    if search:
        like = f"%{search}%"
        query = query.where(or_(User.email.ilike(like), User.display_name.ilike(like)))
    if subscription:
        query = query.where(User.subscription_status == subscription[:40])
    country_code = country.strip().upper()[:2]
    if country_code:
        query = query.where(User.country_code == country_code)
    filtered = query.subquery()
    total = db.scalar(select(func.count()).select_from(filtered)) or 0
    users = db.scalars(query.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    summary = {
        "users": db.scalar(select(func.count(User.id))) or 0,
        "active": db.scalar(select(func.count(User.id)).where(User.active.is_(True))) or 0,
        "subscribers": db.scalar(select(func.count(User.id)).where(User.subscription_status.in_(("active", "trialing")))) or 0,
        "marketing": db.scalar(select(func.count(User.id)).where(User.marketing_consent.is_(True))) or 0,
    }
    statuses = db.scalars(select(User.subscription_status).distinct().order_by(User.subscription_status)).all()
    countries = db.scalars(select(User.country_code).where(User.country_code != "").distinct().order_by(User.country_code)).all()
    return templates.TemplateResponse(request, "admin_users.html", template_context(request, admin, users=users, summary=summary, statuses=statuses, countries=countries, total=total, page=page, page_size=page_size, q=search, subscription=subscription, country=country_code))

async def submitted_voice_timezone(request:Request, timezone_name:Annotated[str,Form(alias="timezone")]="Europe/London") -> str:
    # Form defaults otherwise turn an explicit empty value into the legacy omitted-field default.
    values = (await request.form()).getlist("timezone")
    if len(values) > 1 or (values and not isinstance(values[0], str)):
        raise HTTPException(status_code=422, detail="Choose a valid timezone before saving your voice settings.")
    return values[0] if values else timezone_name


@app.post("/account/preferences")
def save_preferences(request:Request,writing_tone:Annotated[str,Form()]="",audience:Annotated[str,Form()]="",topics:Annotated[str,Form()]="",things_to_avoid:Annotated[str,Form()]="",example_posts:Annotated[str,Form()]="",preferred_post_length:Annotated[int,Form()]=220,timezone_name:str=Depends(submitted_voice_timezone),next_url:Annotated[str,Form(alias="next")]="",db:Session=Depends(get_db)):
    from .voice_memory import mark_edits, lock_active_owner
    user=current_user(request)
    try:
        if not timezone_name or timezone_name != timezone_name.strip():
            raise ValueError("Invalid timezone")
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail="Choose a valid timezone before saving your voice settings.")
    lock_active_owner(db,user.id); prefs=get_preferences(db,user.id)
    mark_edits(prefs,dict(writing_tone=writing_tone[:5000],audience=audience[:5000],topics=topics[:5000],things_to_avoid=things_to_avoid[:5000],example_posts=example_posts[:12000],preferred_post_length=max(30,min(preferred_post_length,4000)),timezone=timezone_name))
    db.commit()
    if 'application/json' in request.headers.get('accept', ''):
        return {'saved': True}
    return RedirectResponse("/onboarding/complete" if next_url == "/onboarding/complete" else "/account?saved=voice",303)

@app.post('/account/voice/clear-examples')
def clear_voice_examples(request:Request, db:Session=Depends(get_db)):
    from .voice_memory import memory, lock_active_owner
    uid=current_user(request).id
    lock_active_owner(db,uid); prefs=get_preferences(db,uid)
    state=memory(prefs); state['approved_examples']=[]; state.pop('approved_at',None)
    prefs.learned_json=json.dumps(state,ensure_ascii=False)
    db.commit()
    return RedirectResponse('/account?saved=voice#voice',303)

@app.post("/account/profile")
async def update_profile(request: Request, display_name: Annotated[str, Form()] = "", guidance: Annotated[str | None, Form()] = None, next_url: Annotated[str, Form(alias="next")] = "", db: Session = Depends(get_db)):
    user = db.get(User, current_user(request).id); prefs = get_preferences(db, user.id)
    try: user.display_name = normalize_name(display_name)
    except ValueError: return RedirectResponse("/account?error=profile", 303)
    profile_form=await request.form()
    if 'guidance' in profile_form:
        from .voice_memory import mark_edits
        mark_edits(prefs,{'things_to_avoid':str(profile_form['guidance']).strip()[:5000]})
    db.commit(); return RedirectResponse("/onboarding/complete" if next_url == "/onboarding/complete" else "/account?saved=profile", 303)

@app.post("/account/password")
def change_password(request: Request, current_password: Annotated[str, Form()], new_password: Annotated[str, Form()], new_password_confirmation: Annotated[str, Form()], db: Session = Depends(get_db)):
    user = db.get(User, current_user(request).id)
    if not verify_password(current_password, user.password_hash): return RedirectResponse("/account?error=current_password", 303)
    if not 10 <= len(new_password) <= 256: return RedirectResponse("/account?error=password_length", 303)
    if new_password != new_password_confirmation: return RedirectResponse("/account?error=password_match", 303)
    verified_version = user.auth_version
    changed = db.execute(update(User).where(User.id == user.id, User.active.is_(True),
        User.auth_version == verified_version, User.password_hash == user.password_hash).values(
            password_hash=hash_password(new_password), auth_version=User.auth_version + 1).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, 'Your account changed. Sign in again before changing your password.')
    db.commit()
    response = RedirectResponse("/account?saved=password", 303)
    set_user_cookie(response, user, verified_version + 1)
    return response

@app.post("/api/voice/scan-socials")
def scan_social_voice(request: Request, db: Session = Depends(get_db)):
    user = current_user(request)
    try: profile = learn_voice_from_socials(db, user.id)
    except HTTPException:
        raise
    except Exception:
        log.warning("Social voice scan failed")
        raise HTTPException(502, "Zova could not scan recent posts. Your saved voice is unchanged. Try again.") from None
    if not profile:
        connected=db.scalar(select(SocialConnection.id).where(SocialConnection.user_id==user.id,SocialConnection.active.is_(True)).limit(1))
        return {"status": "waiting", "message": "No readable captions were returned. Your voice is unchanged; add writing examples below or try again later." if connected else "Connect a social account, or add writing examples below."}
    return {"status": "learned", **profile}

@app.post("/account/connections/{connection_id}/unlink")
def unlink(connection_id:int,request:Request,db:Session=Depends(get_db)):
    user=current_user(request); conn=db.get(SocialConnection,connection_id)
    if not conn or conn.user_id!=user.id: raise HTTPException(404,"Connection not found")
    from .connection_lifecycle import unlink_local
    brand_id=conn.brand_id
    unlink_local(db,conn)
    return RedirectResponse(f"/account?unlinked=1&workspace={brand_id}#socials",303)


# ---------- OAuth connections ----------
@app.get("/connect/{platform}", response_class=HTMLResponse)
def connect_platform(platform: str, request: Request):
    user = current_user(request)
    options = connection_options()
    if platform not in options:
        raise HTTPException(404, "Unknown social platform")
    return templates.TemplateResponse(request, "connect.html", template_context(request, user, platform=platform, connection=options[platform]))


def connection_return(request: Request, platform: str, outcome: str = "connected"):
    from .mobile_shell import social_return
    if response := social_return(request, platform, outcome):
        return response
    destination = "/onboarding/socials" if request.cookies.get("zova_onboarding")==str(current_user(request).id) else "/account"
    return RedirectResponse(f"{destination}?{outcome}={platform}", 303)


def connection_state(db: Session, request: Request, state: str, platform: str):
    # Bind authorisation to the same signed-in Zova workspace that started it.
    user = current_user(request)
    owner = db.scalar(select(OAuthState.user_id).where(OAuthState.state_hash == hash_api_key(state), OAuthState.platform == platform))
    if owner != user.id:
        raise HTTPException(400, "Return to the Zova workspace where you started connecting and try again.")
    row=_state_row(db,state,platform)
    db.info.update(brand_id=row.brand_id,brand_user_id=user.id)
    request.state.brand_id=row.brand_id
    return row


def ensure_connection_ready(request: Request, platform: str):
    if not connection_options()[platform]["ready"]:
        return RedirectResponse(f"/connect/{platform}?error=unavailable", 303)
    return None


@app.get("/oauth/x/start")
def oauth_x_start(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if unavailable := ensure_connection_ready(request,"x"): return unavailable
    verifier=secrets.token_urlsafe(64); state=_new_state(db,user.id,"x",verifier); return RedirectResponse(x_authorize_url(state,verifier),302)

@app.get("/callback/x")
@app.get("/oauth/x/callback")
def oauth_x_callback(request:Request,code:str|None=None,state:str|None=None,error:str|None=None,db:Session=Depends(get_db)):
    if error:return connection_return(request,"x","cancelled")
    if not code or not state:raise HTTPException(400,"Missing OAuth code or state")
    row=connection_state(db,request,state,"x"); verifier=decrypt(row.encrypted_code_verifier) if row.encrypted_code_verifier else ""
    try:token,user_info=x_exchange(code,verifier)
    except (RuntimeError, httpx.HTTPError):return connection_return(request,"x","connection_failed")
    from .connection_review import stage
    return stage(db,request,row,'x',[dict(platform="x",account_id=str(user_info["id"]),username=user_info.get("username","") or "",display_name=user_info.get("name","") or "",access=token["access_token"],refresh=token.get("refresh_token"),expires_in=token.get("expires_in"),scope=token.get("scope", ""),metadata={"profile_image_url":user_info.get("profile_image_url")})])

@app.get("/oauth/meta/start")
def oauth_meta_start(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if unavailable := ensure_connection_ready(request,"facebook"): return unavailable
    state=_new_state(db,user.id,"meta"); return RedirectResponse(meta_authorize_url(state),302)

@app.get("/oauth/instagram/facebook/start")
def oauth_instagram_facebook_start(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if not connection_options()["instagram"]["facebook_ready"]:
        return RedirectResponse("/connect/instagram?error=facebook_unavailable",303)
    state=_new_state(db,user.id,"instagram_facebook")
    return RedirectResponse(meta_authorize_url(state,include_instagram=True),302)

@app.get("/oauth/meta/callback")
def oauth_meta_callback(request:Request,code:str|None=None,state:str|None=None,error:str|None=None,db:Session=Depends(get_db)):
    # The stored, unguessable state chooses the intent, never an arbitrary query parameter.
    state_platform=db.scalar(select(OAuthState.platform).where(OAuthState.state_hash==hash_api_key(state))) if state else None
    instagram_intent=state_platform=="instagram_facebook"
    target="instagram" if instagram_intent else "facebook"
    if error:return connection_return(request,target,"cancelled")
    if not code or not state:raise HTTPException(400,"Missing Meta OAuth code or state")
    row=connection_state(db,request,state,"instagram_facebook" if instagram_intent else "meta")
    try:pages=meta_exchange(code,include_instagram=True) if instagram_intent else meta_exchange(code)
    except (RuntimeError, httpx.HTTPError):return connection_return(request,target,"connection_failed")
    pages=[page for page in pages if page.get("id") and page.get("access_token")]
    if instagram_intent:
        pages=[page for page in pages if (page.get("instagram_business_account") or {}).get("id")]
    if not pages:return connection_return(request,target,"no_pages")
    candidates=[]
    for page in pages:
        if not page.get('access_token') or not page.get('id'):continue
        if instagram_intent:
            ig=page['instagram_business_account']
            candidates.append(dict(platform='instagram',account_id=str(ig['id']),username=ig.get('username','') or '',display_name=ig.get('name','') or ig.get('username','') or '',access=page['access_token'],scope=page.get('granted_scope', INSTAGRAM_FACEBOOK_SCOPES),metadata={'auth_provider':'facebook_login','facebook_page_id':str(page['id']),'profile_picture_url':ig.get('profile_picture_url')},audio_user_token=page.get('_audio_user_token'),audio_user_token_expires_in=page.get('_audio_user_token_expires_in')))
        else:
            candidates.append(dict(platform='facebook',account_id=str(page['id']),username='',display_name=page.get('name',''),access=page['access_token'],scope=page.get("granted_scope",""),metadata={'tasks':page.get('tasks',[])}))
    from .connection_review import stage
    if not candidates:return connection_return(request,target,'no_pages')
    return stage(db,request,row,target,candidates)

@app.get("/oauth/instagram/start")
def oauth_instagram_start(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if not connection_options()["instagram"]["direct_ready"]:
        return RedirectResponse("/connect/instagram?error=unavailable",303)
    try:url=instagram_authorize_url(_new_state(db,user.id,"instagram"))
    except RuntimeError: return RedirectResponse("/connect/instagram?error=unavailable",303)
    return RedirectResponse(url,302)

@app.get("/oauth/instagram/callback")
def oauth_instagram_callback(request:Request,code:str|None=None,state:str|None=None,error:str|None=None,error_description:str|None=None,db:Session=Depends(get_db)):
    if error:return connection_return(request,"instagram","cancelled")
    if not code or not state:raise HTTPException(400,"Missing Instagram OAuth code or state")
    row=connection_state(db,request,state,"instagram")
    try:result=instagram_exchange(code)
    except (RuntimeError, httpx.HTTPError):
        log.warning("Direct Instagram connection failed")
        return connection_return(request,"instagram","connection_failed")
    profile=result["profile"]
    from .connection_review import stage
    return stage(db,request,row,'instagram',[dict(platform="instagram",account_id=str(profile["id"]),username=profile.get("username","") or "",display_name=profile.get("name","") or profile.get("username","") or "",access=result["access_token"],expires_in=result.get("expires_in"),scope=result.get("scope", ""),metadata={"auth_provider":"instagram_login","profile_picture_url":profile.get("profile_picture_url"),"long_lived":result.get("long_lived",False),"token_obtained_at":utcnow().timestamp()})])
@app.get("/oauth/tiktok/start")
def oauth_tiktok_start(request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if unavailable := ensure_connection_ready(request,"tiktok"): return unavailable
    state=_new_state(db,user.id,"tiktok"); return RedirectResponse(tiktok_authorize_url(state),302)

@app.get("/oauth/tiktok/callback")
def oauth_tiktok_callback(request:Request,code:str|None=None,state:str|None=None,error:str|None=None,db:Session=Depends(get_db)):
    if error:return connection_return(request,"tiktok","cancelled")
    if not code or not state:raise HTTPException(400,"Missing TikTok OAuth code or state")
    row=connection_state(db,request,state,"tiktok")
    try:token,info=tiktok_exchange(code)
    except (RuntimeError, httpx.HTTPError):return connection_return(request,"tiktok","connection_failed")
    from .connection_review import stage
    return stage(db,request,row,'tiktok',[dict(platform="tiktok",account_id=str(info.get("open_id")),username="",display_name=info.get("display_name","") or "",access=token["access_token"],refresh=token.get("refresh_token"),expires_in=token.get("expires_in"),scope=token.get("scope", ""),metadata={"avatar_url":info.get("avatar_url")})])


# ---------- API models ----------
class GenerateRequest(BaseModel):
    include_saved_draft: bool = False
    media_asset_ids:list[int]=Field(default_factory=list,max_length=10)
    brief:str=Field(min_length=1,max_length=12000); instruction:str=Field(default="",max_length=5000); platforms:list[str]; thread_length:int=1; link_url:str=""; draft_id:int|None=Field(default=None,gt=0,le=2**63-1,strict=True)
    source_draft_id:int|None=Field(default=None,gt=0,le=2**63-1)
    source_revision:int|None=Field(default=None,ge=0,le=2**63-1)
    expected_revision:int|None=Field(default=None,ge=0,le=2**63-1,strict=True)
    @field_validator("thread_length")
    @classmethod
    def valid_thread(cls,v:int): return v if v in {1,3,5} else 1
    @model_validator(mode='after')
    def valid_source(self):
        if self.expected_revision is not None and self.draft_id is None:
            raise ValueError('An expected revision requires an existing target draft.')
        if (self.source_draft_id is None) != (self.source_revision is None):
            raise ValueError('A source draft requires its saved revision.')
        if self.source_draft_id is not None and self.draft_id is not None:
            raise ValueError('A source draft is only valid when creating a new draft.')
        return self
class RewriteRequest(BaseModel):
    media_asset_ids:list[int]=Field(default_factory=list,max_length=10)
    platform:str; posts:list[str]; action:str=""; instruction:str=Field(default="",max_length=1000)
class ScheduleSuggestRequest(BaseModel): platforms:list[str]; context:str=""
class InsightRequest(BaseModel):
    question:str=Field(min_length=1,max_length=2000)
    days:int=Field(default=7)

    @field_validator("days")
    @classmethod
    def valid_window(cls, value):
        if value not in (7,30):raise ValueError("Choose a 7 or 30 day post window")
        return value
class ConversationRequest(BaseModel):
    media_asset_ids:list[int]=Field(default_factory=list,max_length=10)
    message:str=Field(min_length=1,max_length=12000)
    draft_id:int|None=None
    selected_platforms:list[str]=Field(default_factory=list,max_length=4)
    active_platform:str='x'
    recent_messages:list[dict[str,str]]=Field(default_factory=list,max_length=12)

@app.post('/api/conversation/plan')
def conversation_plan(body:ConversationRequest,request:Request,db:Session=Depends(get_db)):
    from .conversation import plan_message
    from .workspace import EDITABLE
    user=current_user(request);subscription_guard(user)
    context={'brand_strategy':strategy_context(db,user.id),'selected_platforms':body.selected_platforms,'active_platform':body.active_platform,'conversation':body.recent_messages}
    if body.draft_id:
        row=db.get(Draft,body.draft_id)
        if not row or row.user_id!=user.id:raise HTTPException(404,'Draft not found')
        context.update(brief=row.brief,variants=json.loads(row.variants_json),status=row.status)
        if row.status not in EDITABLE:
            return {'action':'answer','platforms':[],'reply':'This item is already submitted. Start a new chat for another post.'}
    from .media_inspection import inspect_assets
    from .readiness import ai_user
    ai_context=ai_user.set(user.id)
    try:
        inspected=inspect_assets(db,user.id,body.media_asset_ids)
        db.commit()
        context['attachment_observations']=inspected
        try:
            result=plan_message(body.message,context).model_dump()
            result['media_inspection']=inspected
            return result
        except Exception:raise HTTPException(502,'I could not interpret that request. Your idea is saved. Try “Draft a caption for Friday appointments”.')
    finally:
        ai_user.reset(ai_context)

class VoiceLearnRequest(BaseModel): content:str=Field(min_length=80,max_length=30000)
class PreviewRequest(BaseModel):
    platforms:list[str]
    variants:dict[str,Any]
    connection_ids:dict[str,int]={}
class PublishRequest(BaseModel):
    draft_id:int|None=None
    platforms:list[str]
    variants:dict[str,Any]
    media_asset_ids:list[int]=[]
    link_url:str=""
    publish_options:dict[str,Any]={}
    review_token:str|None=None
    connection_ids:dict[str,int]={}
class ReviewRequest(PublishRequest): scheduled_local:str|None=None
class ScheduleRequest(PublishRequest): scheduled_local:str
class DraftSaveRequest(BaseModel):
    brief:str=Field(default="",max_length=12000)
    instruction:str=Field(default="",max_length=5000)
    platforms:list[str]=[]
    variants:dict[str,Any]={}
    thread_length:int=1
    workspace:dict[str,Any]|None=None
    revision:int|None=None
    expected_created_at:str|None=Field(default=None,min_length=1,max_length=64,strict=True)
class CheckedDraftSaveRequest(DraftSaveRequest):
    revision:int=Field(ge=0,le=2**63-1,strict=True)
    expected_created_at:str=Field(min_length=1,max_length=64,strict=True)
class CheckedDraftDeleteRequest(BaseModel):
    revision:int=Field(ge=0,le=2**63-1,strict=True)
    expected_created_at:str=Field(min_length=1,max_length=64,strict=True)
class CheckedDraftRenameRequest(BaseModel):
    title:str=Field(min_length=1,max_length=1000,strict=True)
    revision:int=Field(ge=0,le=2**63-2,strict=True)
    expected_created_at:str=Field(min_length=1,max_length=64,strict=True)
class LegacyPostRequest(BaseModel):
    text:str=Field(min_length=1,max_length=280); approved:bool=False


@app.post("/api/voice/learn")
def learn_voice(payload: VoiceLearnRequest, request: Request, db: Session = Depends(get_db)):
    with allowances.ai_action(db,current_user(request).id):
        user = current_user(request)
        try:
            profile = ai.infer_voice_profile(payload.content)
        except Exception:
            log.warning("Voice learning failed")
            raise HTTPException(502, "Zova could not analyse that sample. Your saved voice is unchanged. Try again.") from None
        from .voice_memory import save_learning, snapshot, lock_active_owner
        lock_active_owner(db,user.id)
        prefs = get_preferences(db, user.id)
        try:
            save_learning(prefs,profile,[payload.content])
        except (ValueError, TypeError, KeyError):
            raise HTTPException(502, "Zova could not analyse that sample. Your saved voice is unchanged. Try again.") from None
        db.commit()
        return {**profile, **snapshot(prefs)}


def _validate_platforms(values:list[str])->list[str]:
    allowed=[p for p in values if p in {"x","instagram","facebook","tiktok"}]
    if not allowed:raise HTTPException(400,"Choose at least one supported platform")
    return list(dict.fromkeys(allowed))

def _user_assets(db:Session,user_id:int,ids:list[int])->list[MediaAsset]:
    assets=[]
    for value in ids[:10]:
        row=db.get(MediaAsset,int(value))
        if row and row.user_id==user_id:assets.append(row)
    return assets

def _validate_media_targets(platforms:list[str],assets:list[MediaAsset])->None:
    videos=[asset for asset in assets if asset.mime_type.startswith("video/")]
    if not videos:return
    if len(videos)>1 or len(assets)>1:
        raise HTTPException(400,"Add one video per post and do not mix video with images")
    unsupported=[p for p in platforms if p not in {"instagram","tiktok"}]
    if unsupported:
        names=["X" if p=="x" else p.title() for p in unsupported]
        raise HTTPException(400,f"Videos can only be published to Instagram and TikTok. Remove {', '.join(names)}.")


@app.post("/api/media")
async def upload_media(request:Request,files:list[UploadFile]=File(...),db:Session=Depends(get_db)):
    from .media_safety import validated_upload, VIDEO_TYPES
    user=current_user(request); subscription_guard(user)
    if not 1 <= len(files) <= 10: raise HTTPException(400,"Choose between one and ten files.")
    if any((f.content_type or '').startswith('video/') for f in files) and len(files)!=1:
        raise HTTPException(400,"Add one video per post and do not mix video with images")
    validated=[await validated_upload(file) for file in files]
    db.scalar(select(User).where(User.id==user.id).with_for_update())
    used=db.scalar(select(func.coalesce(func.sum(MediaAsset.size_bytes),0)).where(MediaAsset.user_id==user.id).execution_options(all_brands=True))
    if used+sum(len(data) for data,mime in validated)>500*1024*1024:
        raise HTTPException(413,"Your media storage limit has been reached. Contact support to manage older uploads.")
    result=[]
    for file,(data,mime) in zip(files,validated):
        stored=save_bytes(data,file.filename or 'media',mime,base_url())
        row=MediaAsset(user_id=user.id,filename=(file.filename or 'media')[:260],mime_type=mime,storage_key=stored.storage_key,public_url=stored.public_url,size_bytes=len(data))
        db.add(row); db.flush()
        result.append({'id':row.id,'filename':row.filename,'kind':'video' if mime in VIDEO_TYPES else 'image','mime_type':mime,'url':stored.public_url or f'/media/preview/{row.id}'})
    db.commit()
    return {'assets':result}

from .media_delivery import router as media_delivery_router
app.include_router(media_delivery_router)

class RecoverableGenerateRequest(GenerateRequest):
    source_draft_id: int | None = Field(default=None, gt=0, le=2**63-1, strict=True)
    source_revision: int | None = Field(default=None, ge=0, le=2**63-1, strict=True)

    @model_validator(mode='after')
    def require_saved_input(self):
        if self.draft_id is None and self.source_draft_id is None:
            raise ValueError('Recoverable generation requires a saved input draft.')
        if self.draft_id is not None and self.expected_revision is None:
            raise ValueError('Recoverable generation requires the saved revision.')
        return self


@app.get('/api/generations/{operation_id}')
def api_generation_outcome(operation_id: UUID, request: Request, db: Session = Depends(get_db)):
    from .generation_recovery import outcome
    return outcome(db, current_user(request).id, operation_id)


@app.post('/api/generations/{operation_id}/cancel')
def api_generation_cancel(operation_id: UUID, request: Request, db: Session = Depends(get_db)):
    from .generation_recovery import cancel
    user = current_user(request)
    return cancel(db, user.id, operation_id, user.auth_version)


@app.post('/api/ai/generations/{operation_id}')
def api_recoverable_generation(operation_id: UUID, body: RecoverableGenerateRequest,
                               request: Request, db: Session = Depends(get_db)):
    from . import generation_recovery
    user = current_user(request)
    uid = user.id
    _, fresh = generation_recovery.claim(db, uid, operation_id, body, user.auth_version)
    if fresh:
        try:
            _generate(body, request, db, operation_id)
        except Exception:
            generation_recovery.fail(db, uid, operation_id)
            raise
    result = generation_recovery.outcome(db, uid, operation_id)
    code = 200 if result['status'] == 'completed' else 202 if result['status'] == 'pending' else 409
    if result['status'] == 'completed' and not result['result_available']:
        code = 410
    return JSONResponse(result, status_code=code)


@app.post("/api/ai/generate")
@app.post("/api/ai/generate-checked")
def api_generate(body:GenerateRequest,request:Request,db:Session=Depends(get_db)):
    if request.url.path == '/api/ai/generate-checked' and (body.draft_id is None or body.expected_revision is None):
        raise HTTPException(422,'Checked generation requires an existing draft and its saved revision.')
    return _generate(body, request, db)


def _generate(body, request, db, operation_id=None):
    from . import generation_recovery
    with allowances.ai_action(db,current_user(request).id) as usage_key:
        from .workspace import EDITABLE, clean_workspace
        user=current_user(request); subscription_guard(user); platforms=_validate_platforms(body.platforms); prefs=get_preferences(db,user.id)
        row=db.get(Draft,body.draft_id) if body.draft_id else None
        if body.draft_id and (not row or row.user_id!=user.id):raise HTTPException(404,'Draft not found')
        if row and row.status not in EDITABLE:raise HTTPException(409,'This draft is already submitted.')
        if row and body.expected_revision is not None and row.revision!=body.expected_revision:
            raise HTTPException(409,'This draft changed. Open the latest saved version before generating.')
        source=db.get(Draft,body.source_draft_id) if body.source_draft_id is not None else None
        if body.source_draft_id is not None:
            if not source or source.user_id!=user.id:raise HTTPException(404,'Source draft not found')
            if source.status not in EDITABLE:raise HTTPException(409,'This source draft is already submitted.')
            if source.revision!=body.source_revision:raise HTTPException(409,'The source draft changed. Open the latest saved version before retrying.')
        revision=row.revision if row else 0
        from .media_inspection import inspect_assets, context as media_context
        inspected=inspect_assets(db,user.id,body.media_asset_ids)
        try:variants=ai.generate_variants(brief=body.brief,instruction=body.instruction+strategy_context(db,user.id)+media_context(inspected),platforms=platforms,thread_length=body.thread_length,preferences=prefs,link_url=body.link_url)
        except Exception:raise HTTPException(502,'Content generation failed. Your previous draft is unchanged; try again.')
        if operation_id is not None:
            generation_recovery.acquire_commit(db, user.id, operation_id, body.draft_id or body.source_draft_id)
        if row:
            existing=json.loads(row.variants_json or '{}');existing.update(variants);variants=existing
            all_platforms=list(dict.fromkeys(json.loads(row.platforms_json or '[]')+platforms))
            workspace=json.loads(row.workspace_json or '{}');workspace['pending_message']=''
            workspace.pop('pending_media_asset_ids',None);workspace.pop('pending_link_url',None)
            claimed=db.execute(update(Draft).where(Draft.id==row.id,Draft.created_at==row.created_at,Draft.revision==revision,Draft.status.in_(EDITABLE)).values(brief=body.brief,instruction=body.instruction,platforms_json=json.dumps(all_platforms),variants_json=json.dumps(variants,ensure_ascii=False),workspace_json=json.dumps(workspace,ensure_ascii=False),thread_length=body.thread_length,revision=Draft.revision+1,updated_at=utcnow()).execution_options(synchronize_session=False))
            if claimed.rowcount!=1:db.rollback();raise HTTPException(409,'This draft changed while generating. Open the latest saved version.')
            if operation_id is not None:
                generation_recovery.complete(db, user.id, operation_id, row)
                allowances.finish(db, usage_key)
            db.commit();db.refresh(row)
        else:
            target_workspace={}
            if source:
                # Consume the persisted retry marker in the same transaction as
                # the new draft. Preserve every other saved workspace field.
                workspace=json.loads(source.workspace_json or '{}')
                workspace['pending_message']=''
                workspace.pop('pending_media_asset_ids',None);workspace.pop('pending_link_url',None)
                target_workspace=clean_workspace({**workspace,'selected_platforms':platforms,
                    'active_platform':platforms[0],'text_history':[]},db,user.id,previous_workspace=workspace)
                claimed=db.execute(update(Draft).where(Draft.id==source.id,Draft.user_id==user.id,
                    Draft.created_at==source.created_at,Draft.revision==body.source_revision,Draft.status.in_(EDITABLE)).values(
                    workspace_json=json.dumps(workspace,ensure_ascii=False),revision=Draft.revision+1,
                    updated_at=utcnow()).execution_options(synchronize_session=False))
                if claimed.rowcount!=1:
                    db.rollback();raise HTTPException(409,'The source draft changed while generating. Open the latest saved version before retrying.')
            row=Draft(user_id=user.id,brief=body.brief,instruction=body.instruction,platforms_json=json.dumps(platforms),variants_json=json.dumps(variants,ensure_ascii=False),workspace_json=json.dumps(target_workspace,ensure_ascii=False),thread_length=body.thread_length)
            db.add(row)
            if operation_id is not None:
                generation_recovery.complete(db, user.id, operation_id, row)
                allowances.finish(db, usage_key)
            db.commit();db.refresh(row)
        readiness.event(user.id,'generated',row.id)
        if body.include_saved_draft:
            snapshot = api_draft(row.id, request, db)
            return {'draft_id':row.id,'saved':True,'revision':snapshot['revision'],'draft':snapshot}
        return {'draft_id':row.id,'variants':variants,'saved':True,'revision':row.revision}


@app.post("/api/ai/rewrite")
def api_rewrite(body:RewriteRequest,request:Request,db:Session=Depends(get_db)):
    with allowances.ai_action(db,current_user(request).id):
        user=current_user(request);subscription_guard(user);prefs=get_preferences(db,user.id)
        from .media_inspection import inspect_assets, context as media_context
        inspected=inspect_assets(db,user.id,body.media_asset_ids)
        try:posts=ai.rewrite_variant(platform=body.platform,posts=body.posts,action=body.action,instruction=body.instruction+strategy_context(db,user.id)+media_context(inspected),preferences=prefs)
        except RuntimeError as exc:raise HTTPException(502,str(exc))
        db.commit()
        return {"posts":posts}


@app.post("/api/ai/schedule")
def api_schedule_suggest(body:ScheduleSuggestRequest,request:Request,db:Session=Depends(get_db)):
    with allowances.ai_action(db,current_user(request).id):
        user=current_user(request);subscription_guard(user);prefs=get_preferences(db,user.id);platforms=_validate_platforms(body.platforms)
        try:s=ai.propose_schedule(platforms=platforms,timezone_name=prefs.timezone,context=body.context)
        except RuntimeError as exc:raise HTTPException(502,str(exc))
        return {"timezone":prefs.timezone,"suggestions":s,"note":"Suggested starting points, not recommendations based on your account performance."}


@app.post("/api/preview")
def api_preview(body:PreviewRequest,request:Request):
    user=current_user(request); subscription_guard(user); platforms=_validate_platforms(body.platforms); problems=[]
    for p in platforms:
        posts=((body.variants.get(p) or {}).get("posts") or [])
        if not posts:problems.append(f"{p}: no draft")
        if p=="x" and any(len(str(x))>280 for x in posts):problems.append("X: one or more posts exceed 280 characters")
    if problems:raise HTTPException(400,"; ".join(problems))
    return {"valid":True,"summary":f"Ready for {', '.join(platforms)}. Nothing has been published."}

@app.post("/api/publish-context")
def api_publish_context(body:PreviewRequest,request:Request,db:Session=Depends(get_db)):
    user=current_user(request);subscription_guard(user);platforms=_validate_platforms(body.platforms);contexts={}
    for platform in platforms:
        try:
            contexts[platform]=publishing_context(db,user.id,platform,body.connection_ids.get(platform))
            contexts[platform]['accounts']=[{'id':c.id,'account_id':c.account_id,'name':c.display_name or c.username or c.account_id} for c in db.scalars(select(SocialConnection).where(SocialConnection.user_id==user.id,SocialConnection.platform==platform,SocialConnection.active.is_(True))).all()]
        except RuntimeError as exc:contexts[platform]={"platform":platform,"error":"Account publishing settings are unavailable. Check the connection and try again."}
    return {"platforms":contexts}

@app.post('/api/publish-review')
def api_publish_review(body:ReviewRequest,request:Request,db:Session=Depends(get_db)):
    from .publishing_workflow import prepare_review
    user=current_user(request);subscription_guard(user)
    return prepare_review(db,user.id,body)

@app.post('/api/publish')
def api_publish(body:PublishRequest,request:Request,db:Session=Depends(get_db)):
    from .publishing_workflow import confirm_review
    user=current_user(request);subscription_guard(user)
    return confirm_review(db,user.id,body,'publish',publish_platform)

@app.post('/api/schedule')
def api_schedule(body:ScheduleRequest,request:Request,db:Session=Depends(get_db)):
    from .publishing_workflow import confirm_review
    user=current_user(request);subscription_guard(user)
    return confirm_review(db,user.id,body,'schedule',publish_platform)

@app.get('/api/draft-creations/{operation_id}')
def api_draft_creation_outcome(operation_id:UUID,request:Request,db:Session=Depends(get_db)):
    from .draft_creation import outcome
    return outcome(db,current_user(request).id,operation_id)


@app.post('/api/draft-creations/{operation_id}')
def api_draft_creation(operation_id:UUID,body:dict,request:Request,db:Session=Depends(get_db)):
    from .draft_creation import create
    user=current_user(request)
    if body:
        raise HTTPException(422,'Draft creation accepts an empty object only')
    return create(db,user,operation_id,subscription_guard)


@app.post('/api/draft-creations/{operation_id}/cancel')
def api_cancel_draft_creation(operation_id:UUID,request:Request,db:Session=Depends(get_db)):
    from .draft_creation import cancel
    return cancel(db,current_user(request),operation_id)


@app.post("/api/drafts")
def api_create_draft(request:Request,db:Session=Depends(get_db)):
    user=current_user(request); subscription_guard(user)
    row=Draft(user_id=user.id)
    db.add(row);db.commit();db.refresh(row)
    return {"id":row.id,"revision":row.revision,"created_at":row.created_at.isoformat()}

@app.get("/api/drafts")
def api_drafts(request:Request,offset:int=Query(0,ge=0,le=100000),status:str=Query("all",pattern="^(all|draft|scheduled|published|needs_review|awaiting_results)$"),limit:int=Query(100,ge=1,le=100),db:Session=Depends(get_db)):
    user=current_user(request)
    query=request.query_params.get("q","").strip()[:200]
    statement=select(Draft).where(Draft.user_id==user.id)
    if status=='awaiting_results':statement=statement.where(Draft.id.in_(select(Publication.draft_id).where(Publication.user_id==user.id,Publication.brand_id==db.info.get('brand_id',0),Publication.status.in_(('unknown','pending','publishing','queued')))))
    elif status=='needs_review':statement=statement.where(Draft.status.in_(('needs_review','failed','partial')))
    elif status=='draft':statement=statement.where(Draft.status.in_(('draft','cancelled')))
    elif status!='all':statement=statement.where(Draft.status==status)
    if query:statement=statement.where(or_(Draft.title.icontains(query,autoescape=True),Draft.brief.icontains(query,autoescape=True),Draft.variants_json.icontains(query,autoescape=True),Draft.workspace_json.icontains(query,autoescape=True)))
    rows=db.scalars(statement.order_by(Draft.updated_at.desc(),Draft.id.desc()).offset(offset).limit(limit)).all()
    from .workspace import draft_media_previews, draft_kind
    previews=draft_media_previews(db,rows,user.id)
    links = {}
    if rows:
        activities = db.execute(select(Activity.draft_id, Activity.platform, Activity.url).where(
            Activity.user_id == user.id, Activity.draft_id.in_([row.id for row in rows]),
            Activity.url.is_not(None)).order_by(Activity.id.desc()))
        for activity in activities:
            links.setdefault(activity.draft_id, []).append({'platform': activity.platform, 'url': activity.url})
    output=[]
    for r in rows:
        title=draft_title(r)
        try:platforms=json.loads(r.platforms_json or "[]")
        except (TypeError,ValueError):platforms=[]
        output.append({"id":r.id,"kind":draft_kind(r),"revision":r.revision,"thumbnail":previews.get(r.id),"title":title[:100],"brief":r.brief,"platforms":platforms,"status":r.status,"created_at":r.created_at.isoformat(),"updated_at":r.updated_at.isoformat(),"links":links.get(r.id,[])})
    return output

@app.get("/api/drafts/{draft_id}")
def api_draft(draft_id:int,request:Request,db:Session=Depends(get_db)):
    user=current_user(request); row=db.get(Draft,draft_id)
    if not row or row.user_id!=user.id:raise HTTPException(404,"Draft not found")
    from .series import planned_context
    from .workspace import hydrate_workspace_media
    workspace=hydrate_workspace_media(json.loads(row.workspace_json or "{}"),db,user.id)
    return {"title":row.title,"display_title":draft_title(row),"planned":planned_context(db,row.id),"id":row.id,"brief":row.brief,"instruction":row.instruction,"revision":row.revision,"workspace":workspace,"platforms":json.loads(row.platforms_json or "[]"),"variants":json.loads(row.variants_json or "{}"),"thread_length":row.thread_length,"status":row.status,"created_at":row.created_at.isoformat(),"updated_at":row.updated_at.isoformat()}

class ReportedOutcome(BaseModel):
    previous: str = Field(max_length=500)
    note: str = Field(max_length=500)


def published_for_notes(db, user_id, draft_id):
    row = db.scalar(select(Draft).where(Draft.id == draft_id, Draft.user_id == user_id,
                    Draft.brand_id == db.info.get('brand_id', 0), Draft.status == 'published'))
    if row is None:
        raise HTTPException(404, 'Published post not found')
    return row


@app.get('/api/drafts/{draft_id}/reported-outcome')
def read_reported_outcome(draft_id: int, request: Request, db: Session = Depends(get_db)):
    row = published_for_notes(db, current_user(request).id, draft_id)
    return {'note': json.loads(row.workspace_json or '{}').get('reported_outcome', '')}


@app.put('/api/drafts/{draft_id}/reported-outcome')
def save_reported_outcome(draft_id: int, body: ReportedOutcome, request: Request, db: Session = Depends(get_db)):
    row = published_for_notes(db, current_user(request).id, draft_id)
    workspace = json.loads(row.workspace_json or '{}')
    previous = workspace.get('reported_outcome', '')
    note = body.note.strip()
    if previous == note:
        return {'note': note}
    if previous != body.previous:
        raise HTTPException(409, 'The result changed. Reopen it before saving.')
    workspace['reported_outcome'] = note
    updated = db.execute(update(Draft).where(Draft.id == row.id, Draft.user_id == row.user_id,
        Draft.brand_id == row.brand_id, Draft.status == 'published', Draft.workspace_json == row.workspace_json
    ).values(workspace_json=json.dumps(workspace, ensure_ascii=False)))
    if updated.rowcount != 1:
        raise HTTPException(409, 'The post changed. Reopen it before saving.')
    db.commit()
    return {'note': note}


@app.patch("/api/drafts/{draft_id}")
def api_save_draft(draft_id:int,body:DraftSaveRequest,request:Request,db:Session=Depends(get_db)):
    from .workspace import save_workspace
    user=current_user(request)
    result=save_workspace(db,db.get(Draft,draft_id),body,user.id)
    readiness.event(user.id,'revised',f"{draft_id}:{result.get('revision',0)}")
    return result

@app.patch("/api/drafts/{draft_id}/checked")
def api_save_checked_draft(draft_id:int,body:CheckedDraftSaveRequest,request:Request,db:Session=Depends(get_db)):
    # Separate route cannot silently fall back to identity-blind older servers.
    return api_save_draft(draft_id,body,request,db)


@app.delete("/api/drafts/{draft_id}",status_code=204)
def api_delete_draft(draft_id:int,request:Request,db:Session=Depends(get_db)):
    user=current_user(request);row=db.get(Draft,draft_id)
    if not row or row.user_id!=user.id:raise HTTPException(404,"Draft not found")
    if row.status not in {"draft","failed","cancelled"}:raise HTTPException(409,"Published or scheduled drafts are retained in your history")
    from .workspace import delete_unsubmitted_draft
    delete_unsubmitted_draft(db,row,auth_version=user.auth_version);return Response(status_code=204)

@app.post("/api/drafts/{draft_id}/title/checked")
def api_rename_checked_draft(draft_id:int,body:CheckedDraftRenameRequest,request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if not 0<draft_id<=2**63-1:raise HTTPException(422,'Invalid draft identifier')
    row=db.get(Draft,draft_id)
    if not row or row.user_id!=user.id:raise HTTPException(404,'Draft not found')
    from .workspace import rename_saved_draft
    return rename_saved_draft(db,row,title=body.title,revision=body.revision,auth_version=user.auth_version,expected_created_at=body.expected_created_at)

@app.delete("/api/drafts/{draft_id}/checked",status_code=204)
def api_delete_checked_draft(draft_id:int,body:CheckedDraftDeleteRequest,request:Request,db:Session=Depends(get_db)):
    user=current_user(request)
    if not 0<draft_id<=2**63-1:raise HTTPException(422,"Invalid draft identifier")
    row=db.get(Draft,draft_id)
    if not row or row.user_id!=user.id:raise HTTPException(404,"Draft not found")
    if row.status not in {"draft","failed","cancelled"}:raise HTTPException(409,"Published or scheduled drafts are retained in your history")
    from .workspace import delete_unsubmitted_draft
    delete_unsubmitted_draft(db,row,auth_version=user.auth_version,
        expected_revision=body.revision,expected_created_at=body.expected_created_at)
    return Response(status_code=204)

@app.post("/drafts/{draft_id}/delete")
def delete_draft_page(draft_id:int,request:Request,db:Session=Depends(get_db)):
    user=current_user(request);row=db.get(Draft,draft_id)
    if not row or row.user_id!=user.id:raise HTTPException(404,"Draft not found")
    if row.status not in {"draft","failed","cancelled"}:return RedirectResponse("/drafts?error=Published+and+scheduled+items+remain+in+your+history",303)
    from .workspace import delete_unsubmitted_draft
    try:delete_unsubmitted_draft(db,row,auth_version=user.auth_version)
    except HTTPException as error:
        if error.status_code!=409:raise
        message=('This draft changed. Refresh and review the current version before deleting.'
            if str(error.detail).startswith('This draft changed.') else 'This draft has delivery records and is retained.')
        return RedirectResponse('/drafts?error='+quote_plus(message),303)
    return RedirectResponse("/drafts?deleted=1",303)

@app.get("/api/activity")
def api_activity(request:Request,db:Session=Depends(get_db)):
    user=current_user(request); rows=db.scalars(select(Activity).where(Activity.user_id==user.id).order_by(Activity.id.desc()).limit(20)).all()
    conn=db.scalar(select(SocialConnection).where(SocialConnection.user_id==user.id,SocialConnection.platform=="tiktok",SocialConnection.active.is_(True)).order_by(SocialConnection.id.desc()))
    if conn:
        for row in rows:
            if row.platform=="tiktok" and row.status in {"pending","processing"} and row.platform_post_id:
                try:
                    state=resolve_tiktok_post(db,conn,row.platform_post_id); remote=str(state.get("status") or "").upper()
                    if remote=="PUBLISH_COMPLETE":row.status="published"
                    elif remote in {"FAILED","PUBLISH_FAILED"}:row.status="failed";row.error=state.get("fail_reason") or "TikTok processing failed"
                    else:row.status="processing"
                except Exception:pass
        db.commit()
    return [{"platform":r.platform,"action":r.action,"status":r.status,"text":r.text,"url":r.url,"error":r.error,"created_at":r.created_at.isoformat()} for r in rows]

@app.get("/api/analytics")
def api_analytics(request:Request,db:Session=Depends(get_db)):
    user=current_user(request); view,_=_performance_view(db,user.id); return {**view["platforms"],"_summary":view["summary"],"_note":view["note"]}

from .analytics_view import dashboard as _analytics_dashboard

def _performance_view(db, uid, days=7, refresh=False):
    from .performance import connection_stamp
    from .social import json_meta
    def connections():
        return db.scalars(select(SocialConnection).where(
            SocialConnection.user_id == uid, SocialConnection.active.is_(True)
        ).execution_options(populate_existing=True)).all()
    def identity(rows):
        return sorted((row.platform, row.id, row.account_id, row.scope,
                       json_meta(row).get('connection_health') == 'reconnect') for row in rows)
    before = identity(connections())
    accounts = analytics_for_user(db, uid, True, refresh)
    feed = recent_posts_for_user(db, uid, limit=30, refresh=refresh)
    after = connections()
    if before != identity(after):
        raise HTTPException(409, 'Your social connections changed. Refresh results to use the current accounts.')
    return _analytics_dashboard(accounts, feed, window_days=days), connection_stamp(after)

@app.get("/api/analytics/dashboard")
def api_analytics_dashboard(request:Request,days:int=Query(7),refresh:bool=Query(True),db:Session=Depends(get_db)):
    from .performance import record
    user=current_user(request)
    if days not in (7,30):raise HTTPException(400,'Choose a 7 or 30 day post window')
    view,connections=_performance_view(db,user.id,days,refresh)
    from sqlalchemy.exc import SQLAlchemyError
    try:
        record(db,user.id,view,connections=connections)
        view['recommendation_history_saved']=True
    except SQLAlchemyError:
        db.rollback()
        log.warning('Performance evidence could not be saved for recommendations')
        view['note']+=' These results could not be saved for Next move; refresh to try again.'
        view['recommendation_history_saved']=False
    from .campaigns import has_campaign_access
    from .campaign_review import campaign_results
    if has_campaign_access(db,user.id):
        view['campaigns'] = campaign_results(db,user.id,view)
    return view

@app.post("/api/insights")
def api_insights(body:InsightRequest,request:Request,db:Session=Depends(get_db)):
    from .analytics_view import insight_fallback
    user=current_user(request)
    dashboard,_=_performance_view(db,user.id,body.days)
    summary=dashboard.get('summary') or {}
    connected=any(value.get('connected') for value in dashboard['platforms'].values())
    answer=insight_fallback(dashboard,body.question,body.days)
    # Analysis of numbers supplied by the creator does not require OAuth. The
    # normal AI consent and allowance checks still apply inside ai_action.
    supplied_figures = bool(re.search(r'\d', body.question) and re.search(
        r'\b(?:views?|saves?|comments?|clicks?|sales?|likes?|orders?|bookings?|enquir(?:y|ies)|conversions?)\b', body.question, re.I))
    if (connected or supplied_figures) and os.environ.get("OPENAI_API_KEY"):
        try:
            with allowances.ai_action(db,user.id):
                answer=ai.analyse_performance(question=body.question,dashboard=dashboard,preferences=get_preferences(db,user.id))
        except HTTPException:raise
        except Exception:log.warning("AI performance analysis failed; using account-data fallback")
    return {"answer":answer,"summary":summary,"has_signal":bool(connected),"recommendations":dashboard.get("recommendations") or []}

@app.get("/api/recent-posts")
def api_recent_posts(request:Request,db:Session=Depends(get_db)):
    user=current_user(request);return recent_posts_for_user(db,user.id)

@app.post("/internal/run-due")
def run_due(authorization:Annotated[str|None,Header()]=None):
    secret=os.environ.get("SCHEDULER_SECRET") or os.environ.get("ADMIN_API_KEY")
    token=bearer_token(authorization)
    if not secret or not hmac.compare_digest(token,secret):raise HTTPException(401,"Invalid scheduler secret")
    from .runtime import scheduler_mode
    if scheduler_mode() == 'external':
        raise HTTPException(409,'The dedicated worker manages scheduled delivery')
    return process_due()


# ---------- Backward-compatible Custom GPT X Action ----------
@app.post("/x/preview")
def legacy_preview(body:LegacyPostRequest,creator:Creator=Depends(require_legacy_creator)):
    return {"text":body.text,"character_count":len(body.text),"valid":len(body.text)<=280,"account":f"@{creator.x_username}"}

@app.post("/x/post")
def legacy_publish(body:LegacyPostRequest,creator:Creator=Depends(require_legacy_creator),db:Session=Depends(get_db)):
    if body.approved is not True:raise HTTPException(400,"Publication requires approved=true after explicit user confirmation")
    result=publish_legacy_creator(body.text,creator,db);return {"success":True,"post_id":result["post_id"],"url":result["url"],"text":body.text,"account":f"@{creator.x_username}"}

@app.get("/guide",response_class=HTMLResponse)
@app.get("/help",response_class=HTMLResponse)
def help_page(request:Request):
    # Help is also linked from the native welcome screen, before authentication.
    from .security import user_from_session
    user = user_from_session(request.cookies.get('nova_session'))
    return templates.TemplateResponse(request, "help.html", template_context(request, user))

from .operations import router as operations_router
app.include_router(operations_router)
from .connection_health import router as connection_health_router
app.include_router(connection_health_router)
app.include_router(readiness.router)
app.include_router(distribution.router)
app.middleware("http")(distribution.capture_reference)
from .verification import router as verification_router
app.include_router(verification_router)

@app.get('/media/preview/{asset_id}')
def media_preview(asset_id:int,request:Request,db:Session=Depends(get_db)):
    from .storage import get_public_url, verify_available
    row=db.get(MediaAsset,asset_id)
    if not row or row.user_id!=current_user(request).id:raise HTTPException(404,'Media not found')
    try:
        verify_available(row.storage_key,row.size_bytes)
        return RedirectResponse(get_public_url(row.storage_key,row.public_url,expires=300),307)
    except RuntimeError:raise HTTPException(404,'Media preview unavailable')

from .connection_review import router as connection_review_router
app.include_router(connection_review_router)
from .media_export import router as media_export_router
app.include_router(media_export_router)
from .media_library import router as media_library_router
app.include_router(media_library_router)
from .instagram_audio import router as instagram_audio_router
app.include_router(instagram_audio_router)

# Native authority is disabled by default; the existing Studio stays shared.
from .mobile_auth import router as mobile_auth_router
from .mobile_shell import router as mobile_shell_router, NativeBillingMiddleware
from .access_logging import install as redact_access_logs
redact_access_logs()
app.include_router(mobile_auth_router)
app.include_router(mobile_shell_router)
app.add_middleware(NativeBillingMiddleware)
app.add_middleware(SecurityMiddleware)
from .observability import RequestDiagnostics
app.add_middleware(RequestDiagnostics)
