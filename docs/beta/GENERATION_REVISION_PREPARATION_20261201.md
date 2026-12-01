# Existing-draft generation revision preparation

Review-only change, not deployed or commercially approved. All79 inherited
findings remain open at their recorded status. No migration, publication,
provider grant, customer charge or production data operation is part of this work.

## Reproduced problem

An existing-draft generation request could carry input from an older client
snapshot. The server read the latest revision at request start and then used that
revision for its commit check. This prevented changes during generation but did
not reject input that was already stale when the request arrived. A disposable
SQLite regression reproduced a successful overwrite of newer copy (iteration69
baseline,1failure3.18s). The first attempted fixture failed earlier on the existing
pending-message/conversation invariant; that failure is retained separately and
is not evidence of the product defect.

## Contract

GenerateRequest now accepts optional expected_revision: a strict nonnegative
integer valid only with an existing draft_id. Ownership and editable-status
checks precede revision comparison. A mismatch returns409 before media inspection
or AI generation. The existing commit-time revision/status condition remains.
The separate /api/ai/generate-checked route requires both target and revision;
legacy servers lack this route and cannot silently ignore its contract. The native account response advertises capabilities.generation_expected_revision=1.
This is an additive response field; presentation_version remains1.

Legacy clients that omit expected_revision retain their existing behavior. Their
stale-input exposure is not closed by this compatibility path. Source-draft forks
retain their separate required source_revision check. No claim of full mutation
idempotency or authoritative unknown-outcome reconciliation is made.

Android preparation sends its saved revision for existing-draft generation and
requires the advertised capability and uses the checked endpoint without fallback. An older server therefore leaves the idea
pending with an update-required message rather than silently ignoring revision
protection. New source-draft forks retain source_revision. This makes backend
deployment and live capability verification a concrete prerequisite for the new
Android candidate's existing-draft generation, including adding a platform.

## Evidence and remaining gates

Focused SQLite25tests15.90s preceded the additional concurrent-change/legacy tests
and capability field. Expanded SQLite112tests43.57s passed on Windows/Python3.12
with2library deprecation warnings. Synthetic tests cover stale input, unchanged
content, no AI call on rejection, matching revision/replay, malformed revisions,
foreign ownership, changes during generation, legacy compatibility, native
presentation, source-fork recovery, conversation, allowances and consent.
PostgreSQL and Android results are recorded in the workspace's
outputs/zova-android-commercial/iteration69-* evidence; final candidate validation
must be completed before any deployment decision. Full application/Linux CI,
deployed revision/capability, real cross-device behavior and provider acceptance
remain unverified. Existing account/service/RLS rollout remains out of scope.

## Rollout and recovery

Prepare and review the exact backend candidate, complete required SQLite and
PostgreSQL/application checks and deployment authorization, then verify the native
account capability and controlled stale-write rejection on the deployed build.
Only then validate the paired Android candidate against that deployment. Do not
enable capability advertising independently of the handler enforcement. A backend
rollback removes the capability; refresh/restart the Android account session and
verify generation fails safely. A cached capability cannot bypass the checked endpoint: an older server returns404
and Android retains the pending idea without falling back to unchecked generation.
A mixed-version deployment can still cause temporary failures; rollout consistency
and live rollback acceptance remain operational release requirements. Prefer a forward fix; never clear recovery journals to force retries.

Final checked-route verification:116tests passed52.70s on disposable SQLite and
116passed74.53s on isolated loopback PostgreSQL18.7. Both retain2library warnings.
These supersede the earlier112-test runs for the endpoint contract. Native Android
54synthetic/API36 checks passed41.945s including cached-capability rollback,
missing capability, stale generation and original caption preservation. Full
application validation, release packaging and live integration remain pending.
