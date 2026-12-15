"""Non-secret connection presentation shared by onboarding and Account."""
import os

PLATFORMS = {
    "instagram": {"name": "Instagram", "provider": "Instagram", "detail": "Connect with Instagram, or use Facebook if your professional Instagram account is linked to a Page.", "keys": ("INSTAGRAM_APP_ID", "INSTAGRAM_APP_SECRET")},
    "facebook": {"name": "Facebook", "provider": "Facebook", "detail": "Sign in to Facebook to select the Pages you manage. This does not connect Instagram.", "keys": ("META_APP_ID", "META_APP_SECRET")},
    "tiktok": {"name": "TikTok", "provider": "TikTok", "detail": "Sign in to the TikTok account you want Zova to manage.", "keys": ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET")},
    "x": {"name": "X", "provider": "X", "detail": "Sign in to the X account you want Zova to manage.", "keys": ("X_OAUTH2_CLIENT_ID",)},
}


def connection_options():
    options = {key: {**{k: v for k, v in value.items() if k != "keys"},
                  "ready": all(bool(os.environ.get(k, "").strip()) for k in value["keys"]),
                  "start": "/oauth/meta/start" if key == "facebook" else f"/oauth/{key}/start"}
            for key, value in PLATFORMS.items()}
    options["instagram"]["direct_ready"] = options["instagram"]["ready"]
    options["instagram"]["facebook_ready"] = options["facebook"]["ready"]
    options["instagram"]["ready"] = options["instagram"]["direct_ready"] or options["instagram"]["facebook_ready"]
    return options


def reviewed_page_connection():
    """Only offer Page consent on a reviewed app, service and callback combination."""
    from .membership import _paid_staging, apple_mode
    from .social import META_SCOPES
    if os.getenv("META_APP_ID") != "1034305066042973":
        return False
    base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    production = (os.getenv("RENDER_SERVICE_ID") == "srv-d9rqg6navr4c739thoeg"
                  and base == "https://zova-social.com" and apple_mode() == "apple-prod")
    if not (production or _paid_staging()):
        return False
    callback = base + "/oauth/meta/callback"
    return ((os.getenv("META_REDIRECT_URI") or callback) == callback
            and set(META_SCOPES.split(",")) == {"pages_show_list", "pages_read_engagement", "pages_manage_posts"})


def safe_login_next(value):
    import re
    if isinstance(value, str) and re.fullmatch(r"/mobile/authorize/[A-Za-z0-9_-]{43}", value):
        return value
    # Native sign-in returns to explicit consent, never a social grant.
    allowed = {"/studio", "/studio?intro=1", "/studio?strategy=1", "/account", "/account/deletion", "/brands", "/campaigns", "/subscribe", "/analytics", "/drafts", "/onboarding/complete", "/onboarding/socials", "/onboarding/writing-style"}
    allowed.update(f"/connect/{key}" for key in PLATFORMS)
    return value if value in allowed else "/studio"
