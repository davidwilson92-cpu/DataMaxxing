# Durable generation recovery preparation — 1 December 2026

Review-only implementation. Not deployed, not commercial approval, no provider calls or charges in validation. Android integration and final candidate/hosted validation are still required. All79 inherited findings remain in deferred-register.json. This is an additive generation-receipt table, not the unfinished broad account/service/RLS migration.

## Contract

`POST /api/ai/generations/{UUID}` accepts a saved target plus expected_revision, or a saved fork source plus source_revision. Both identities and revisions use strict positive/nonnegative integer validation. Existing legacy and checked generation endpoints remain compatible; legacy unversioned-client exposure is not closed.

A scoped `(user_id, brand_id, operation_id)` record binds a canonical request hash to one attempt. Different input with the same identifier is rejected. A duplicate pending request returns202 without provider work; a completed duplicate returns the saved result metadata without consuming a second allowance. Failed/cancelled identifiers cannot restart generation. Missing/deleted results return410 on mutation replay rather than generating again.

`GET /api/generations/{UUID}` reads an owned receipt without AI permission or provider calls. It returns status, result draft id/revision and result_available. The draft itself remains authoritative; a later draft revision must not be silently overwritten by a client recovering an earlier result. Creation-time identity and ownership checks prevent reused integer draft IDs from being presented as the original result.

`POST /api/generations/{UUID}/cancel` cancels only a pending operation. It can create a cancellation tombstone before the original request arrives; delayed submissions cannot bypass it. A completed operation stays completed and returns its result. Cancellation fences the local commit; it does not claim an already-running AI provider computation has been undone. There is no automatic timeout that replays an unknown operation. Clients must retain their operation identifier and exact body securely before sending.

## Transactions and lifecycle

Claim commits before provider work. After provider work, commit acquires account, operation and draft authority in that order. The account must remain active at the authenticated account auth_version. Receipt completion, draft mutation and consumed allowance commit together. A failure after that commit cannot release already-consumed allowance or turn the receipt into failure. Existing publication allowance semantics and billing flags are unchanged.

Deletion initiation cancels pending generation across brands while holding account authority. Assisted erasure removes generation records. Draft deletion clears references while retaining replay-preventing tombstones. New-table foreign keys use SET NULL; explicit cleanup also covers SQLite. Draft update comparisons include creation identity as well as revision/status, so a replacement row cannot receive a late result. Read/export/erase use existing account and brand boundaries. Exports include operation metadata, not request hashes or duplicated content.

The account-version fence covers account-wide access revocation and password-version changes. It is not evidence for every individual mobile-session revocation race. Existing auth and commercial findings remain open.

## Evidence in progress

Workspace evidence: outputs/zova-android-commercial/iteration74-* (outside this repository).
- Initial invocation from the wrong directory failed import; no product result claimed.
- Baseline missing recovery endpoint:1fail6.53s.
- Initial generation/compatibility tests:19pass24.29s.
- Expanded adversarial tests:11pass1fixture-expectation failure21.28s; request diagnostics converts the injected postcommit exception to a safe500 rather than raising into TestClient. Assertion corrected.
- Expanded SQLite:91pass121.17s before atomic allowance fix.
- Completed-result allowance incorrectly released reproduced:1fail7.33s.
- First complete recovery implementation:134SQLite192.80s and134PostgreSQL193.08s,2library warnings each. Source hashes recorded in iteration74-stage1-source.json. These precede account-revocation commit fencing.
- Account-fenced focused verification:137 SQLite checks196.74s and137 PostgreSQL checks passed,2library warnings each; see iteration74-fenced-sqlite.txt and iteration74-checked-postgres.txt for exact output. Draft-reference indexes added for lifecycle lookups after these focused runs; complete application validation now required. No blanket completion claim.

## Rollout, rollback and remaining gates

Do not deploy until exact-candidate full SQLite/PostgreSQL/hosted checks pass and deployment is approved. Initialize only the additive receipt table using reviewed schema preparation; verify-mode services must refuse startup if it is missing. Keep old clients and original tables/data. Production backup/restore and ownership remain separate required gates.

Rollback must retain the operation table and completed/cancelled records. Never clear receipts to force retry. Old clients do not gain recovery protection merely because the table exists. PostgreSQL foreign keys and current draft cleanup preserve deleted-result semantics; SQLite identity checks protect lookup when legacy maintenance bypasses reference cleanup. Mixed-version production acceptance remains unverified.

The receipt table contains no generated-content copy. Metadata/tombstone retention and capacity need an explicit operational policy: naive expiry permits delayed replay and is not implemented. Process termination, real provider/network acceptance, Android secure journal/recovery UI, physical-device testing, individual mobile-session revocation, deployed capability/auth configuration and all broader commercial gates remain open. Charges remain disabled. No broad migration or production data operation is authorised by this preparation.


## Result identity follow-up — 1 December 2026, iteration78

The outcome response now includes result_created_at from the existing immutable
receipt identity, including after result deletion. Pending/cancelled operations
without a result return null. No schema migration is introduced. Older clients
ignore the additive property. Android must match it against the fetched draft's
created_at before accepting the result, including normal successful generation;
a reused numeric id and a higher revision are insufficient identity evidence.
Missing metadata on rollback must preserve the local recovery record, not retry
through the legacy generation endpoint. This is not a claim that all later draft
writes have creation-identity fencing; that broader race remains for review.

Previous b270639 full local suites passed918SQLite/919PostgreSQL plus2subtests,
and hosted run46690127140 passed all4jobs; artifacts are retained outside the repo.
New field baseline1fail7.44s. New focused137SQLite226.02s and137PostgreSQL226.88s
passed with2library warnings each. Deletion/id-reuse retention assertions added
afterward. Exact new full application and PostgreSQL validation remains required.
No production deployment, live provider acceptance, billing change or closure of
all79 inherited findings. Operational retention, numeric bounds, individual-session
revocation, mixed-version rollout and physical-device evidence remain open.
