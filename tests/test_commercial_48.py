"""Commercial regression checks with disposable accounts and no external checkout."""
import time

import pytest

from nova import billing, membership
from nova.db import BillingAccount, SessionLocal, User, get_preferences
from test_account_integrity import account
from test_apple_review_billing import DecodedApple
from test_stripe_billing import stripe


def prepare(client, product="basic.monthly"):
    return client.post("/api/native/subscription/prepare", json={"product_id": membership.PREFIX + product})


@pytest.mark.parametrize("stage",["new","resume"])
@pytest.mark.parametrize("field,value",[("client_reference_id","other"),("customer","cus_other"),("livemode",True),("mode","payment")])
def test_never_return_a_mismatched_checkout_url(monkeypatch, stripe, field, value, stage):
    _, uid, *_ = account()
    request = billing._request
    def checkout():
        with SessionLocal() as db:
            return billing.create_checkout(db, db.get(User, uid), "http://testserver")
    if stage == "resume":
        assert checkout().startswith("https://checkout.stripe.com/")
    def wrong_session(method, path, *args):
        payload = request(method, path, *args)
        if path.startswith("/checkout/sessions"):
            return dict(payload, **{field:value})
        return payload
    monkeypatch.setattr(billing,"_request",wrong_session)
    with pytest.raises(ValueError):
        checkout()
    assert len(stripe["sessions"]) == 1


@pytest.mark.parametrize("mode", ["live", "off"])
def test_legacy_billing_record_cannot_start_new_apple_subscription(monkeypatch,mode):
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Production")
    monkeypatch.setenv("STRIPE_MODE", mode)
    DecodedApple(monkeypatch)
    client, uid, *_ = account()
    with SessionLocal() as db:
        u = db.get(User, uid)
        u.stripe_subscription_id = "sub_previous"
        u.subscription_status = "active"
        db.commit()
    assert prepare(client).status_code == 409


@pytest.mark.parametrize("payload", [{}, {"data":[]}, {"data":[None]}, {"data":[{"customer":"cus_test","id":"sub_test","status":"unknown","livemode":False}]}])
def test_partial_web_sync_never_erases_existing_membership(monkeypatch, payload):
    monkeypatch.setattr(billing, "_request", lambda *args: payload)
    row = BillingAccount(customer_id="cus_test", status="active", subscription_id="sub_test", mode="test")
    with SessionLocal() as db, pytest.raises(RuntimeError):
        billing._sync(db, row)
    assert (row.status, row.subscription_id) == ("active","sub_test")


@pytest.mark.parametrize("items",[None,{},{"data":[]},{"has_more":True,"data":[{"price":{"id":"price_monthly"}}]},
                                  {"data":[{"price":{"id":"price_unknown"}}]}])
def test_incomplete_billing_items_cannot_authorize_new_purchase(stripe,items):
    row = BillingAccount(customer_id="cus_synthetic",status="none",mode="test")
    stripe["subscriptions"] = [dict(customer=row.customer_id,livemode=False,id="sub_previous",status="active",items=items)]
    with SessionLocal() as db, pytest.raises(RuntimeError):
        billing._sync(db,row)


@pytest.mark.parametrize("field,value",[("current_period_end",None), ("current_period_end",False),
    ("current_period_end","unknown"), ("current_period_end",10**12), ("cancel_at","unknown"),
    ("created",[]), ("status",[]), ("id",{}), ("cancel_at_period_end","false")])
def test_malformed_renewal_leaves_verified_record_intact(stripe,field,value):
    old = int(time.time())+3600
    row = BillingAccount(customer_id="cus_synthetic",subscription_id="sub_previous",status="active",mode="test",period_end=old)
    record = dict(customer=row.customer_id,livemode=False,id="sub_previous",status="active",current_period_end=old+1,
                  items={"data":[{"price":{"id":"price_monthly"}}]})
    record[field] = value
    stripe["subscriptions"] = [record]
    with SessionLocal() as db, pytest.raises(RuntimeError):
        billing._sync(db,row)
    assert (row.subscription_id,row.status,row.period_end) == ("sub_previous","active",old)


def test_social_reads_batch_all_missing_accounts_without_fabricating_data():
    from sqlalchemy import event
    from nova import social_reads
    from nova.db import engine
    _, uid, *_ = account()
    seen = []
    def observe(conn, cursor, statement, *args):
        if "social_connections" in statement.lower():
            seen.append(True)
    event.listen(engine, "before_cursor_execute", observe)
    try:
        with SessionLocal() as db:
            assert social_reads.read_accounts(db, uid, kind="feed") == ({}, [])
        assert len(seen) == 1
    finally:
        event.remove(engine, "before_cursor_execute", observe)


@pytest.mark.parametrize("change", ["owner", "scope"])
def test_membership_key_alone_is_not_entitlement(monkeypatch, stripe, change):
    from fastapi import HTTPException
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Sandbox")
    _, uid, *_ = account()
    _, other, *_ = account()
    with SessionLocal() as db:
        db.add(BillingAccount(key=f"{uid}:apple-test", user_id=other if change=="owner" else uid,
            mode="apple-prod" if change=="scope" else "apple-test", status="active", period_end=int(time.time())+500,
            price_id=membership.PREFIX+"premium.monthly"))
        db.commit()
        with pytest.raises(HTTPException) as problem:
            membership.account_access(db,db.get(User,uid))
        assert problem.value.status_code == 409


def test_allowance_reservation_bound_to_customer_and_action():
    from nova import allowances
    from fastapi import HTTPException
    _, uid, *_ = account()
    _, other, *_ = account()
    with SessionLocal() as db:
        key = f"synthetic:{uid}"
        allowances.reserve(db, uid, "ai", key)
        db.commit()
        for account_id,kind in [(other,"ai"),(uid,"publications")]:
            with pytest.raises(HTTPException):
                allowances.reserve(db, account_id, kind, key)
            db.rollback()


def test_checkout_lost_confirmation_blocks_other_provider_until_reconciled(monkeypatch, stripe):
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Sandbox")
    DecodedApple(monkeypatch)
    client, uid, *_ = account()
    request = billing._request

    def lose_confirmation(method, path, *args):
        response = request(method, path, *args)
        if path == "/checkout/sessions":
            raise RuntimeError("Connection dropped")
        return response

    monkeypatch.setattr(billing, "_request", lose_confirmation)
    with SessionLocal() as db, pytest.raises(RuntimeError, match="dropped"):
        billing.create_checkout(db, db.get(User, uid), "http://testserver")
    assert len(stripe["sessions"]) == 1
    monkeypatch.setattr(billing, "_request", request)
    assert prepare(client).status_code == 409
    with SessionLocal() as db:
        url = billing.create_checkout(db, db.get(User, uid), "http://testserver")
    assert url.startswith("https://checkout.stripe.com/") and len(stripe["sessions"]) == 1
    assert prepare(client).status_code == 409
    next(iter(stripe["sessions"].values()))["status"] = "expired"
    assert prepare(client).status_code == 200


@pytest.mark.parametrize("status", ["active", "past_due", "unpaid", "trialing", "paused", "incomplete"])
def test_incomplete_web_identity_never_starts_another_charge(monkeypatch, stripe, status):
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Sandbox")
    DecodedApple(monkeypatch)
    client, uid, *_ = account()
    with SessionLocal() as db:
        db.add(BillingAccount(key=f"{uid}:test", mode="test", user_id=uid, status=status,
            subscription_id="sub_synthetic", period_end=int(time.time())+3600))
        db.commit()
    assert prepare(client, "premium.annual").status_code == 409
    with SessionLocal() as db, pytest.raises(ValueError):
        billing.create_checkout(db, db.get(User, uid), "http://testserver")
    assert not stripe["requests"]


@pytest.mark.parametrize("terminal", ["canceled", "incomplete_expired"])
def test_completed_historical_checkout_with_closed_subscription_can_switch(monkeypatch, stripe, terminal):
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Sandbox")
    DecodedApple(monkeypatch)
    client, uid, *_ = account()
    with SessionLocal() as db:
        billing.create_checkout(db, db.get(User, uid), "http://testserver")
    s = next(iter(stripe["sessions"].values()))
    s.update(status="complete", subscription="sub_old")
    stripe["subscriptions"] = [dict(id="sub_old",status=terminal,customer=s["customer"],livemode=False,
        items={"data":[{"price":{"id":"price_monthly"}}]})]
    assert prepare(client).status_code == 200


@pytest.mark.parametrize("mismatch", [dict(subscription=None), dict(subscription="sub_other"), dict(livemode=True),
                                      dict(customer="cus_other"), dict(mode="payment")])
def test_closed_record_alone_cannot_release_unmatched_web_checkout(monkeypatch, stripe, mismatch):
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Sandbox")
    DecodedApple(monkeypatch)
    client, uid, *_ = account()
    with SessionLocal() as db:
        billing.create_checkout(db, db.get(User, uid), "http://testserver")
    s = next(iter(stripe["sessions"].values()))
    stripe["subscriptions"] = [dict(id="sub_old",status="canceled",customer=s["customer"],livemode=False,
        items={"data":[{"price":{"id":"price_monthly"}}]})]
    s.update(status="complete", subscription="sub_old")
    s.update(mismatch)
    assert prepare(client).status_code == 409
    with SessionLocal() as db, pytest.raises(ValueError):
        billing.create_checkout(db, db.get(User, uid), "http://testserver")
    assert len(stripe["sessions"]) == 1


@pytest.mark.parametrize("bad", ["Unsupported/Zone", "../UTC", "no such zone"])
def test_invalid_or_omitted_timezone_cannot_reset_posting_time(bad):
    client, uid, *_ = account()
    headers = {"Accept":"application/json"}
    def save(**params):
        return client.post("/account/preferences", data=params, headers=headers)
    assert save(timezone="Asia/Kolkata",writing_tone="Warm").status_code == 200
    assert save(timezone=bad,writing_tone="Cold").status_code == 422
    with SessionLocal() as db:
        assert get_preferences(db,uid).writing_tone == "Warm"
    assert save(writing_tone="Light").status_code == 200
    with SessionLocal() as db:
        assert get_preferences(db,uid).timezone == "Asia/Kolkata"


def test_apple_revoke_after_interleaved_renewal_reloads_locked_owner(monkeypatch, stripe):
    monkeypatch.setenv("APPLE_BILLING_ENVIRONMENT", "Sandbox")
    apple = DecodedApple(monkeypatch)
    _, uid, *_ = account()
    with SessionLocal() as db:
        token = membership.presentation(db, db.get(User, uid))["account_token"]
    transaction, item = apple.purchase(token)
    item.status = 5
    with SessionLocal() as db:
        membership.reconcile(db, transaction, db.get(User, uid))
    # A delivery can look up its owner before another delivery commits. Keep
    # this identity in memory, just as reconcile_in_scope does before the lock.
    with SessionLocal() as delayed:
        owner = delayed.get(BillingAccount, f"{uid}:apple-test")
        assert owner.apple_state == "revoked"
        delayed.commit()  # release the read transaction, keep the identity
        item.status = 1
        with SessionLocal() as concurrent:
            membership.reconcile(concurrent, transaction, concurrent.get(User, uid))
            assert membership.account_access(concurrent, concurrent.get(User, uid))["active"]
        item.status = 5
        membership.reconcile(delayed, transaction, delayed.get(User, uid))
    with SessionLocal() as db:
        saved = db.get(BillingAccount, f"{uid}:apple-test")
        assert (saved.status, saved.apple_state) == ("expired", "revoked")
        assert not membership.account_access(db, db.get(User, uid))["active"]
