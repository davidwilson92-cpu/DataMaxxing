# Checked draft deletion — review preparation, 1 December 2026

Released iOS1.0.0 build25, fe7f06515f5b2646c35175bfae92547971cde528,
ios/Zova/NativeScheduleView.swift:17,25 exposes Delete for draft/failed/cancelled
rows, asks for confirmation, then sends legacy DELETE /api/drafts/{id} and reloads.
That released client does not submit its reviewed creation identity or revision.
Preserve compatible deletion for old clients, without treating their stale-screen
exposure as closed. Android currently also uses the legacy endpoint; adoption of
the checked contract is still required.

## Contract and locking

New native capability draft_identity_delete:1 advertises DELETE
/api/drafts/{id}/checked with JSON revision (strict integer0..2^63-1) and
expected_created_at (nonempty strict string<=64). Path IDs must be1..2^63-1.
Both values must come from the exact record the user reviewed BEFORE confirming.
Do not fetch the latest revision after confirmation and silently delete that version.
No fallback to a legacy endpoint on capability absence or404.

The helper captures the server-observed id/user/brand/created_at/revision/status,
locks the active account and checks the authenticated auth_version, then obtains a
matching draft row FOR UPDATE. SQLite's account write serializes database writers;
PostgreSQL's row lock additionally excludes new FK references while history is
checked. Reviewed publication and recoverable generation take the account lock
first. Stale identity/revision/status returns409 before cleanup. Caller ownership
and brand scope remain required. Existing browser deletion uses the same fence.

Only unsubmitted states are deletable. Any Publication, ScheduledPost or Activity
reference blocks deletion, including legacy mis-scoped references: the existence
check returns no foreign content and mutates none. Creation/generation tombstones
are retained with references cleared; pending generation is cancelled. Cleanup and
draft deletion commit atomically, and roll back together on failure.

204 confirms deletion. A subsequent404 means no visible record under the current
account/brand; clients must not manufacture a new deletion target from it. A lost
acknowledgement followed by reused integer ID cannot delete the replacement because
creation identity remains mandatory.409 requires reload and a NEW explicit user
confirmation. Preserve local recovery until a confirmed, matching outcome is known.

## Evidence and boundaries

Initial baseline4failures on SQLite9.75s/PostgreSQL10.81s: replaced record, newer
revision and scheduled status were removed after lookup; checked route absent.
Initial70existing/new regression checks passed84.76s. Expanded SQLite28pass3fail/
PostgreSQL30pass1fail exposed fixture issues: missing required schedule content and
a concurrency harness waiting behind SQLite's held global writer. Corrected fixtures
retain incoming-HTTP contention and verify both orderings of reviewed publication
versus deletion;32passed40.52s/40.86s. A further mis-scoped legacy reference test
reproduced deletion204 instead of protection409 (SQLite1fail7.16s); existence checks
now inspect all delivery references. Final focused99passedSQLite67.38s/PostgreSQL
71.16s. Additional checked-ID bounds3passedSQLite6.88s; included in full validation.
Each focused run reported2dependency warnings. All failed-run evidence retained.
Exact full application/PostgreSQL/hosted evidence lives in iteration92 outputs and
must pass before promotion. Tests use synthetic local records and mocked publishing
adapters, never real provider delivery.

## Release and rollback

No schema migration or new dependencies. Backend first, then a checked Android
client: verify capability, JSON DELETE handling through the deployed edge, success,
conflict, ownership and retained delivery history on designated test data. No
production deletion or deployment is authorized here. Keep billing disabled and
all79 inherited findings. Rolling back the capability/route must leave Android
unable to delete until compatible service returns, rather than fall back silently.

Legacy clients still cannot fence changes made BEFORE their initial server read;
other mutation identity boundaries and legacy numeric-ID validation remain open.
Physical-device/released-iPhone/live-provider acceptance and named operations owners
are not supplied by these tests. Commercial readiness remains unapproved.
