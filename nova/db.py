from __future__ import annotations

import os
from uuid import uuid4
from datetime import datetime, timezone
from fastapi import Request
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

DATABASE_URL = os.environ.get('DATABASE_URL', 'sqlite:///./nova.db')
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql+psycopg://', 1)
elif DATABASE_URL.startswith('postgresql://'):
    DATABASE_URL = DATABASE_URL.replace('postgresql://', 'postgresql+psycopg://', 1)
connect_args = {'check_same_thread': False} if DATABASE_URL.startswith('sqlite') else {}
from .runtime import database_options, validate_runtime
# Reject unsafe multi-service configuration before opening a database or running DDL.
validate_runtime()
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args, **database_options(DATABASE_URL))
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class BrandScoped:
    brand_id: Mapped[int] = mapped_column(Integer, default=0, server_default='0', index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)


class Brand(Base):
    __tablename__ = 'zova_brands'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    name: Mapped[str] = mapped_column(String(100))
    name_revision: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    creation_identity: Mapped[str | None] = mapped_column(String(36), nullable=True, default=lambda: str(uuid4()))


class BrandCreationOperation(Base):
    """Account-scoped, non-expiring receipt; never infer creation from a matching name."""
    __tablename__ = 'zova_brand_creation_operations'
    __table_args__ = (UniqueConstraint('user_id', 'operation_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    operation_id: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(20))
    requested_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    result_brand_id: Mapped[int | None] = mapped_column(ForeignKey('zova_brands.id', ondelete='SET NULL'), nullable=True)
    result_identity: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BrandVoice(BrandScoped, Base):
    __tablename__ = 'zova_brand_voices'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    writing_tone: Mapped[str] = mapped_column(Text, default='')
    audience: Mapped[str] = mapped_column(Text, default='')
    topics: Mapped[str] = mapped_column(Text, default='')
    things_to_avoid: Mapped[str] = mapped_column(Text, default='')
    example_posts: Mapped[str] = mapped_column(Text, default='')
    learned_json: Mapped[str] = mapped_column(Text, default='{}', server_default='{}')
    preferred_post_length: Mapped[int] = mapped_column(Integer, default=220)
    timezone: Mapped[str] = mapped_column(String(80), default='Europe/London')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UsageEntry(Base):
    __tablename__ = 'zova_usage_entries'
    key: Mapped[str] = mapped_column(String(180), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    period: Mapped[str] = mapped_column(String(7), index=True)
    amount: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(20), default='reserved')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Legacy X tables are intentionally retained so existing Custom GPTs keep working.
class Creator(Base):
    __tablename__ = 'creators'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    x_username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    encrypted_x_api_key: Mapped[str] = mapped_column(Text)
    encrypted_x_api_secret: Mapped[str] = mapped_column(Text)
    encrypted_x_access_token: Mapped[str] = mapped_column(Text)
    encrypted_x_access_token_secret: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OAuth2Connection(Base):
    __tablename__ = 'oauth2_connections'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey('creators.id'), unique=True, index=True)
    x_user_id: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    encrypted_access_token: Mapped[str] = mapped_column(Text)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scope: Mapped[str] = mapped_column(Text, default='tweet.read tweet.write users.read offline.access')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PostLog(Base):
    __tablename__ = 'post_logs'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey('creators.id'), index=True)
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30))
    x_post_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = 'nova_users'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(160), default='')
    default_brand_name: Mapped[str] = mapped_column(String(100), default='My brand', server_default='My brand')
    default_brand_name_revision: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    country_code: Mapped[str] = mapped_column(String(2), default='')
    password_hash: Mapped[str] = mapped_column(Text)
    auth_version: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # New ORM-created accounts get a tour; existing accounts migrate as seen.
    studio_intro_pending: Mapped[bool] = mapped_column(Boolean, default=True, server_default='false')
    stripe_customer_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    subscription_status: Mapped[str] = mapped_column(String(40), default='none')
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    marketing_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    marketing_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    preferences: Mapped['CreatorPreferences | None'] = relationship(back_populates='user', uselist=False, cascade='all,delete-orphan')
    social_connections: Mapped[list['SocialConnection']] = relationship(back_populates='user', cascade='all,delete-orphan')


class RevokedSession(Base):
    __tablename__ = 'zova_revoked_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class RecoveryToken(Base):
    __tablename__ = 'zova_recovery_tokens'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    auth_version: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class RequestLimit(Base):
    __tablename__ = 'zova_request_limits'
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DeletionRequest(Base):
    __tablename__ = 'zova_deletion_requests'
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject_hash: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(30), default='received')
    scope: Mapped[str] = mapped_column(Text, default='Platform connection credentials')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthIdentity(Base):
    __tablename__ = 'zova_auth_identities'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    provider: Mapped[str] = mapped_column(String(30), index=True)
    subject: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuthState(Base):
    __tablename__ = 'zova_auth_states'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), index=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    nonce_hash: Mapped[str] = mapped_column(String(64), index=True)
    intent: Mapped[str] = mapped_column(String(20), default='login')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class CreatorPreferences(Base):
    __tablename__ = 'nova_creator_preferences'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), unique=True, index=True)
    writing_tone: Mapped[str] = mapped_column(Text, default='')
    audience: Mapped[str] = mapped_column(Text, default='')
    topics: Mapped[str] = mapped_column(Text, default='')
    things_to_avoid: Mapped[str] = mapped_column(Text, default='')
    example_posts: Mapped[str] = mapped_column(Text, default='')
    learned_json: Mapped[str] = mapped_column(Text, default='{}', server_default='{}')
    preferred_post_length: Mapped[int] = mapped_column(Integer, default=220)
    timezone: Mapped[str] = mapped_column(String(80), default='Europe/London')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    user: Mapped[User] = relationship(back_populates='preferences')


class SocialConnection(BrandScoped, Base):
    __tablename__ = 'nova_social_connections'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    platform: Mapped[str] = mapped_column(String(30), index=True)  # x, instagram, facebook, tiktok
    account_id: Mapped[str] = mapped_column(String(160), index=True)
    username: Mapped[str] = mapped_column(String(160), default='')
    display_name: Mapped[str] = mapped_column(String(200), default='')
    encrypted_access_token: Mapped[str] = mapped_column(Text)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_audio_user_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_user_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scope: Mapped[str] = mapped_column(Text, default='')
    metadata_json: Mapped[str] = mapped_column(Text, default='{}')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    user: Mapped[User] = relationship(back_populates='social_connections')


class OAuthState(Base):
    __tablename__ = 'nova_oauth_states'
    brand_id: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    platform: Mapped[str] = mapped_column(String(30), index=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    encrypted_code_verifier: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Draft(BrandScoped, Base):
    __tablename__ = 'nova_drafts'
    __table_args__ = (Index('ix_drafts_owner_brand_updated_id', 'user_id', 'brand_id', 'updated_at', 'id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    brief: Mapped[str] = mapped_column(Text, default='')
    title: Mapped[str] = mapped_column(String(120), default='', server_default='')
    instruction: Mapped[str] = mapped_column(Text, default='')
    platforms_json: Mapped[str] = mapped_column(Text, default='[]')
    variants_json: Mapped[str] = mapped_column(Text, default='{}')
    workspace_json: Mapped[str] = mapped_column(Text, default='{}')
    revision: Mapped[int] = mapped_column(Integer, default=0)
    thread_length: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default='draft')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DraftCreationOperation(BrandScoped, Base):
    """Content-free receipts retained to prevent replay of empty draft creation."""
    __tablename__ = 'zova_draft_creation_operations'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id', 'operation_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(20))
    result_draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id', ondelete='SET NULL'), nullable=True, index=True)
    result_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GenerationOperation(BrandScoped, Base):
    """Durable generation authority; retained tombstones prevent request replay."""
    __tablename__ = 'zova_generation_operations'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id', 'operation_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(36))
    request_hash: Mapped[str] = mapped_column(String(64), default='')
    auth_version: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default='pending')
    input_draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id', ondelete='SET NULL'), nullable=True, index=True)
    result_draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id', ondelete='SET NULL'), nullable=True, index=True)
    result_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PublishReview(BrandScoped, Base):
    __tablename__ = 'zova_publish_reviews'
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey('nova_drafts.id'), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default='review')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Publication(BrandScoped, Base):
    __tablename__ = 'zova_publications'
    __table_args__ = (UniqueConstraint('draft_id','platform',name='uq_publication_draft_platform'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey('nova_drafts.id'), index=True)
    platform: Mapped[str] = mapped_column(String(30))
    connection_id: Mapped[int] = mapped_column(ForeignKey('nova_social_connections.id'))
    review_code: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default='queued',index=True)
    result_json: Mapped[str] = mapped_column(Text,default='{}')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utcnow,onupdate=utcnow)


class MediaAsset(BrandScoped, Base):
    __tablename__ = 'nova_media_assets'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    analysis_json: Mapped[str] = mapped_column(Text, default='{}')
    filename: Mapped[str] = mapped_column(String(260))
    mime_type: Mapped[str] = mapped_column(String(120))
    storage_key: Mapped[str] = mapped_column(Text)
    public_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ScheduledPost(BrandScoped, Base):
    __tablename__ = 'nova_scheduled_posts'
    __table_args__ = (Index('ix_schedules_owner_brand_due_id', 'user_id', 'brand_id', 'scheduled_at', 'id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id'), nullable=True, index=True)
    platform: Mapped[str] = mapped_column(String(30), index=True)
    connection_id: Mapped[int | None] = mapped_column(ForeignKey('nova_social_connections.id'), nullable=True)
    content_json: Mapped[str] = mapped_column(Text)
    media_asset_ids_json: Mapped[str] = mapped_column(Text, default='[]')
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(30), default='scheduled', index=True)
    platform_post_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    post_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Activity(BrandScoped, Base):
    __tablename__ = 'nova_activity'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id'), nullable=True, index=True)
    platform: Mapped[str] = mapped_column(String(30), index=True)
    action: Mapped[str] = mapped_column(String(50), default='publish')
    status: Mapped[str] = mapped_column(String(30), index=True)
    text: Mapped[str] = mapped_column(Text, default='')
    platform_post_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics_json: Mapped[str] = mapped_column(Text, default='{}')
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UserCreatorLink(Base):
    __tablename__ = 'nova_user_creator_links'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey('creators.id'), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BillingAccount(Base):
    __tablename__ = 'zova_billing_accounts'
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    mode: Mapped[str] = mapped_column(String(10))
    customer_id: Mapped[str | None] = mapped_column(String(120), nullable=True, unique=True)
    subscription_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default='none')
    price_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    period_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checkout_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    checkout_started: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checkout_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    checkout_session: Mapped[str | None] = mapped_column(String(150), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=0)


class BillingEvent(Base):
    __tablename__ = 'zova_billing_events'
    event_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    mode: Mapped[str] = mapped_column(String(10))
    event_type: Mapped[str] = mapped_column(String(100))
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AICall(Base):
    __tablename__ = 'zova_ai_calls'
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('nova_users.id'), nullable=True, index=True)
    model: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(30))
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_gbp: Mapped[str | None] = mapped_column(String(40), nullable=True)
    rate_date: Mapped[str | None] = mapped_column(String(30), nullable=True)
    rate_snapshot: Mapped[str] = mapped_column(Text, default='{}')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ProductEvent(Base):
    __tablename__ = 'zova_product_events'
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class MailDelivery(Base):
    __tablename__ = 'zova_mail_deliveries'
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class EmailVerification(Base):
    __tablename__ = 'zova_email_verifications'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    email: Mapped[str] = mapped_column(String(320))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class PendingConnection(Base):
    __tablename__ = 'zova_pending_connections'
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    brand_id: Mapped[int] = mapped_column(Integer, default=0)
    auth_version: Mapped[int] = mapped_column(Integer)
    platform: Mapped[str] = mapped_column(String(30))
    encrypted_payload: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class PerformanceSnapshot(BrandScoped, Base):
    __tablename__ = 'zova_performance_snapshots'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id', name='uq_performance_snapshot_brand'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload_json: Mapped[str] = mapped_column(Text, default='{}')
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Strategy(BrandScoped, Base):
    __tablename__ = 'zova_strategies'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    confirmed_json: Mapped[str] = mapped_column(Text, default='{}')
    proposal_json: Mapped[str] = mapped_column(Text, default='{}')
    revision: Mapped[int] = mapped_column(Integer, default=0)


class StrategyAction(BrandScoped, Base):
    __tablename__ = 'zova_strategy_actions'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id', 'action_key'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_key: Mapped[str] = mapped_column(String(80))
    strategy_revision: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='open')
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    feedback: Mapped[str] = mapped_column(String(80), default='')
    draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id'), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class CampaignPreview(Base):
    __tablename__ = 'zova_campaign_previews'
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CampaignBriefDraft(BrandScoped, Base):
    __tablename__ = 'zova_campaign_brief_drafts'
    __table_args__ = (UniqueConstraint('user_id','brand_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    payload_json: Mapped[str] = mapped_column(Text)


class Campaign(BrandScoped, Base):
    __tablename__ = 'zova_campaigns'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    payload_json: Mapped[str] = mapped_column(Text)


class ContentSeries(BrandScoped, Base):
    __tablename__ = 'zova_content_series'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id', 'request_key'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_key: Mapped[str] = mapped_column(String(80))
    spec_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='active')
    revision: Mapped[int] = mapped_column(Integer, default=0)


class SeriesOccurrence(BrandScoped, Base):
    __tablename__ = 'zova_series_occurrences'
    __table_args__ = (UniqueConstraint('series_id', 'position'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey('zova_content_series.id'), index=True)
    position: Mapped[int] = mapped_column(Integer)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    draft_id: Mapped[int | None] = mapped_column(ForeignKey('nova_drafts.id'), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default='planned')


class SeriesApproval(BrandScoped, Base):
    __tablename__ = 'zova_series_approvals'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey('zova_content_series.id'))
    revision: Mapped[int] = mapped_column(Integer)
    token: Mapped[str] = mapped_column(String(80), unique=True)
    payload_json: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AIConsent(Base):
    __tablename__ = 'zova_ai_consent'
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), primary_key=True)
    version: Mapped[str] = mapped_column(String(40), default='')
    allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MobileGrant(Base):
    __tablename__ = 'zova_mobile_grants'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(40))
    redirect_uri: Mapped[str] = mapped_column(String(500))
    challenge: Mapped[str] = mapped_column(String(43))
    state: Mapped[str] = mapped_column(String(128))
    user_id: Mapped[int | None] = mapped_column(ForeignKey('nova_users.id'), nullable=True)
    auth_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    code_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class MobileSession(Base):
    __tablename__ = 'zova_mobile_sessions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('nova_users.id'), index=True)
    auth_version: Mapped[int] = mapped_column(Integer)
    access_hash: Mapped[str] = mapped_column(String(64), unique=True)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MobileRefresh(Base):
    __tablename__ = 'zova_mobile_refresh_tokens'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('zova_mobile_sessions.id'), index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class MobileHandoff(Base):
    __tablename__ = 'zova_mobile_handoffs'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('zova_mobile_sessions.id'), index=True)
    destination: Mapped[str] = mapped_column(String(500))
    purpose: Mapped[str] = mapped_column(String(20))
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class WorkerHeartbeat(Base):
    __tablename__ = 'zova_worker_heartbeats'
    role: Mapped[str] = mapped_column(String(30), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20))


class DiscoveryJob(BrandScoped, Base):
    __tablename__ = 'zova_discovery_jobs'
    __table_args__ = (UniqueConstraint('user_id', 'brand_id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    strategy_revision: Mapped[int] = mapped_column(Integer)
    themes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='pending', index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    lease: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_json: Mapped[str] = mapped_column(Text, default='{}')
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


from .runtime import prepare_schema
prepare_schema(Base.metadata, engine)


def get_db(request: Request):
    db = SessionLocal()
    try:
        from .brands import bind_request
        bind_request(db, request)
        yield db
    finally:
        db.close()


def get_preferences(db: Session, user_id: int) -> CreatorPreferences:
    from .brands import voice
    branded = voice(db, user_id)
    if branded is not None:
        return branded
    pref = db.scalar(select(CreatorPreferences).where(CreatorPreferences.user_id == user_id))
    if pref is None:
        pref = CreatorPreferences(user_id=user_id)
        db.add(pref)
        db.commit()
        db.refresh(pref)
    return pref
