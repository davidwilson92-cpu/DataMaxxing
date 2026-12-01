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


## Adversarial review and corrected candidate

Full initial SQLite validation at7056256:885passed,1failed,2skipped,24warnings,
2subtests passed538.92s. Initial PostgreSQL:886passed,1failed,1skipped,24warnings,
2subtests passed509.07s. Both failures were test_current_beta_scope_matches:
the intentional code/test/known-gap changes had not yet been reviewed into the
scope manifest. This is not an application-suite pass or deployment permission.

Further adversarial review found target0 took the legacy new-draft branch on the
checked route and created a new draft. Baseline2failed7.61s covers target0 returning
200 and target-1 returning404 rather than schema422. That test was added after
full-suite collection and is not covered by those earlier runs. GenerateRequest
now requires a strict positive integer when draft_id is supplied; omission/null
for legacy new generation remains supported. Expanded regression includes0,-1,
boolean,fractional and string targets. This is a correction to this review change,
not a deployed incident. Normal Android supplies its positive saved draft id.

The exact scope manifest is deliberately refreshed only for the reviewed handler,
native capability, tests and known-gap note, retaining commercial_ready=false and
all79 findings. No checks are removed or weakened and no deployment authorization
is inferred from manifest validation. Corrected exact-candidate full application
and PostgreSQL verification is required; terminal evidence remains in iteration69
outputs. Android80250b7 is unchanged by this server validation correction.


Final corrected runtime5c20ada validation completed: SQLite891passed,2skipped,
24warnings,2subtests passed492.01s; PostgreSQL892passed,1skipped,24warnings,
2subtests passed487.88s. SQLite skips require PostgreSQL advisory locks and title
migration; both are exercised in the PostgreSQL run. PostgreSQL skips the SQLite
backup test; its separate dump/restore and hosted Linux pipeline remain required.
Focused corrected validation121passed47.09s. Full-suite source content was already
final when tests started; an initially incorrect git working-directory argument
failed before being corrected, with no runtime changes during those runs.

Android80250b7 release56s,lint0errors20warnings,development-signed smoke1pass4.622s
and screen inspected. Android's additional2checks8.801s cover first generation and
missing-capability presentation. The candidate is not distribution-signed and the
backend is not deployed. The following documentation-only record preserves the
runtime5c20ada evidence. Scope JSON key ordering is restored for review readability
without changing any hash, authority field or commercial_ready=false value.
