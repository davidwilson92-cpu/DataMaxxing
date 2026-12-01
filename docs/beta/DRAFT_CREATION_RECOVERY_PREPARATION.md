# Durable draft creation — review preparation, 1 December 2026

This is additive backend preparation, not deployment approval or Android acceptance.
Released iOS and legacy POST /api/drafts remain compatible. Their unkeyed creation
requests can still allocate another empty draft after a lost acknowledgement.

## Contract

Native account capability draft_creation_recovery:1 advertises:
- POST /api/draft-creations/{UUID} with exactly an empty JSON object creates one
  empty draft and its scoped metadata receipt in one transaction.
- GET that path returns the owned receipt or404. A404 is not cancellation proof:
  an earlier request may still arrive. Retry the same UUID or explicitly cancel it.
- POST /api/draft-creations/{UUID}/cancel records a non-expiring cancellation
  tombstone if creation has not committed. A delayed creation then returns409.
  If creation won, cancellation returns the original receipt without deleting it.
- Receipt fields: operation_id,status(created/cancelled),draft_id,revision,
  result_created_at,result_available. Revision is the original creation revision,
  not a newer edit's revision. Android must retain its original edit revision.
- Deleted or identity-replaced results return unavailable/null draft_id on GET,
  and410 on creation replay. Never allocate a replacement under the same UUID.
- Scope is account+brand+UUID. No content, tokens or provider calls in the ledger.
- Account lock/auth_version check serializes creation/cancel with access revocation
  and assisted erasure. Only new allocation checks the existing subscription guard;
  recovery of an existing receipt neither allocates nor charges.

Android must durably journal a fresh UUID with the local draft in encrypted,
account/brand-scoped storage BEFORE sending creation. Lost replies must retain that
UUID through restart and retry. Validate the complete receipt before using its ID;
use checked saves with initial revision and creation identity. Never fall back to
unkeyed creation if this capability is missing. A cancelled/missing-result operation
requires explicit user recovery; it must not silently become a new operation.
Until that implementation and native/process-death verification land, Android's
initial-creation duplicate risk remains open.

## Data preparation and rollback

The only new schema object is zova_draft_creation_operations and its generated
indexes/constraints: account/brand/UUID uniqueness, nullable result FK SET NULL,
initial revision/identity, status, timestamp. Existing rows are unchanged. New
metadata participates in existing assisted export/erasure. Draft deletion clears
its result reference but retains the tombstone and immutable creation identity.

Before any authorized deployment, back up the exact target and validate restoration;
use the existing offline schema-preparation procedure with writes/workers stopped,
then verify schema before starting the new code. This task prepares/tests only local
disposable databases. No production migration, account/service/RLS rollout, billing
change, publication, grant or distribution is authorized by this document.

Rollback must retain this additive table and all receipts, never delete/reset them
or expire uncertain operations into replay. Keep a compatible backend serving
creation recovery until clients with pending operations reconcile; rolling back
the endpoint alone makes those clients unable to resolve outcomes. Clients must
fail safely with local content retained if the capability disappears. Restoring a
backup older than an acknowledged receipt requires reconciliation of those client
operations before writes resume; a restored404 does not prove no prior creation.
This disaster-recovery dependency remains an operational release gate.

## Evidence and remaining gates

Iteration88 controlled baseline: new-route test404 and legacy creation compatibility
passed (1failed/1passed3.35s). First implemented pair passed. FocusedSQLite89passed
50.68s; PostgreSQL89passed53.99s,2dependency warnings each. Includes commit failure
rollback, lost postcommit reply, concurrent creation/cancellation, immutable initial
revision, deleted/reused IDs, account/brand boundaries, malformed input, entitlement,
revocation, export/erasure. Additional schema/unauthenticated and full exact-candidate
checks are recorded in outputs/zova-android-commercial/iteration88-* outside this repo.
Full application, PostgreSQL, hosted checks, client adoption and release approval
remain required. All79 inherited findings remain retained and commercial_ready=false.
