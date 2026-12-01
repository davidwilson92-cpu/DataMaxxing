# Recoverable brand creation — review preparation

Released iOS authority remains 1.0.0 build25, fe7f06515f5b2646c35175bfae92547971cde528,
ios/Zova/NativeAccountView.swift. Add brand posts a name to /brands, then reloads
the account; Rename current posts to /brands/{id}/name. Android currently follows
these legacy routes. No physical iPhone comparison is claimed by this source review.

## Defect and bounded correction

A lost successful legacy creation reply cannot be replayed after the brand consumes
the last slot: the first request returns303, the second409. Existing allowance
locking already serializes allocation. This change does not claim that default-cap
duplicate creation was reproduced or that allowance locking was absent.

New account capability brand_creation_recovery:1 enables these authenticated routes:

- POST /api/brand-creations/{operation_uuid}: strict JSON name only; trim, require
  1..100 Unicode code points. Account auth_version is checked under the account
  writer lock. Allocation and its receipt commit together. Replaying the same
  UUID/name returns the original receipt without another allowance check or brand.
- GET the same path: read the account-scoped receipt, or404. Unknown/missing is not
  proof that an in-flight request cannot still commit.
- POST the same path plus /cancel: atomically persist a cancellation tombstone if
  creation has not committed. A committed creation is returned, never deleted.
  A delayed create after cancellation returns409.

Receipt fields are operation_id, status (created/cancelled), name (the immutable
normalized requested name), brand_id, creation_identity, result_available. A later
rename does not change the receipt. Same UUID/different normalized name returns409.
Deleted or replaced results are unavailable; replay returns410 and never recreates
the brand. Account ownership and immutable random creation identity prevent a
reused integer ID from becoming the recovered result. Existing brand-header
ownership validation still applies. Receipts are account-wide, not brand-wide.

Client integration must durably store account, UUID and immutable name before HTTP,
retain uncertain outcomes across process death, validate every receipt, and provide
explicit result review/cancellation. Never fall back to unkeyed legacy creation,
deduplicate by name, automatically switch to an unverified brand, or treat a local
discard as server cancellation. Android integration and native acceptance remain
separate work. Brand rename conflicts/recovery are not fixed here.

## Small additive schema and lifecycle

zova_brands gains nullable creation_identity VARCHAR(36); existing rows stay null,
new ORM allocations receive UUIDs. New zova_brand_creation_operations contains
account/UUID uniqueness, immutable requested name, status, result ID/identity and
timestamp. Its brand FK uses SET NULL on deletion; identity also protects legacy
SQLite paths without enforced foreign keys. Account erasure deletes these receipts;
the existing account export includes their data. No broad account/service/RLS
migration or production preparation is authorized.

Offline preparation must use the established initialize path before verify-only
workers start. Verify mode must refuse missing schema without modifying it. Tested
populated synthetic upgrade preserves user password hash/auth_version, existing
brand/name and draft ownership/content/revision, then repeats preparation safely.
Retain additive schema on application rollback. Preserve receipts/tombstones for
the account lifetime; never purge and permit a delayed UUID to allocate again.
Operational growth limits/retention ownership remain to be reviewed, not certified.

## Evidence and release limits

Iteration101 baseline:2failed/1passed (new routes absent). Expanded contract and
allowance checks:33passed16.92s. Focused upgrade/lifecycle/runtime checks:
SQLite68passed/1skipped43.57s, PostgreSQL68passed/1skipped48.60s, two dependency
deprecation warnings each. Tests cover lost replies, rollback before receipt commit,
postcommit response loss, concurrent create/create and create/cancel, different
operations competing for the final slot, changed input, account/brand isolation,
revoked authority, deleted/reused result IDs, invalid input and export/erasure.
All records and failures are synthetic. No live backend/provider/device claim.

Full exact-candidate SQLite/PostgreSQL and hosted checks remain required before
promotion. Backend deployment and designated live acceptance must precede client
distribution. Existing legacy routes are compatible but retain their missing
durable creation identity. All79 inherited findings and disabled charges remain.
Commercial gate FAIL: no deployment, public distribution, physical/TalkBack,
released-iPhone journeys, provider delivery, production signing/links/Play or
commercial entitlement acceptance is implied.
