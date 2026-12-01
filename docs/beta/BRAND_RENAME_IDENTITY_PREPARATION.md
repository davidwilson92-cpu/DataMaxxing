# Checked brand renaming — review preparation

Released iOS authority remains 1.0.0 build25, fe7f06515f5b2646c35175bfae92547971cde528,
ios/Zova/NativeAccountView.swift. It submits name-only /brands/{id}/name then reloads.
Android3ec427e still uses that legacy rename route. Both can overwrite a newer name
from a stale screen. The retained legacy test demonstrates this limitation; new
checked-contract baseline tests fail on the preceding backend74b2014. No released
iPhone/device acceptance is implied by source inspection.

## Contract and invariants

GET /api/brands/{id}/name returns id, name, revision, creation_identity for an owned
workspace, including workspace0. The current native account brand projection adds
revision/creation_identity, and capability brand_identity_rename:1. Reads do not
allocate identities, rename a workspace, switch brands or consume allowance.

POST /api/brands/{id}/name/checked accepts only name, revision, creation_identity.
Name is a strict string (raw1..1000, trimmed1..100 Unicode code points); revision
is a strict integer0..2147483646; identity is UUID. Path ID is0..2147483647. Active
account/auth_version is verified under the account writer lock, then ownership,
identity and revision are checked. A conditional UPDATE changes only the reviewed
record/version. Reply200 contains saved:true and the exact id/name/new revision/
identity written, not a later read that could describe somebody else's change.
Any stale/replaced review returns409; foreign/missing workspace404; invalid input
400/422; revoked account401. Counter exhaustion fails closed rather than wrapping.

Legacy /brands/{id}/name retains its303 redirect/name normalization and now takes
the same authority lock and advances the name revision. It still lacks a client
review token, so its pre-request stale-screen overwrite limitation remains. A name
changing away and back advances the revision twice; comparing only text is unsafe.
No content, voice, campaign, publication, schedule, entitlement or selected-brand
mutation is introduced. Existing brand-creation receipts keep their original name
and creation identity after renames.

Android adoption must capture account/brand/revision/identity when reviewing the
name, durably retain entered text and submitted uncertainty before HTTP, and validate
the exact reply. An interrupted request requires readback and explicit review; do
not automatically rebase onto the latest revision or retry a name-only route. Old
revision retries after a committed lost reply return409. Native UI/process/backend
integration is a separate remaining step.

## Bounded schema preparation and rollback

Add default_brand_name_revision INTEGER NOT NULL DEFAULT0 to nova_users and
name_revision INTEGER NOT NULL DEFAULT0 to zova_brands. Existing workspaces receive
revision0. Offline preparation assigns UUIDs only to existing brands whose previously
nullable creation_identity is missing; preserves already assigned IDs and receipts.
This supersedes iteration101's earlier leave-old-identities-null behavior. It is
not the unfinished broad account/service/RLS migration.

Default workspace identity is a deterministic opaque UUID derived from its account
ID and UTC-normalized creation timestamp; no new default-workspace row is created.
Additional workspace identity remains its stored creation UUID. Preparation is
repeatable and must preserve names, ownership, credentials, auth_version and drafts.
Verify mode refuses absent columns or missing brand identities without repairing
them. The account export now includes default brand name/revision and additional
brand identity/revision. Assisted erasure still removes names and revokes authority;
the new counters/opaque IDs do not authorize a delayed rename after erasure.

Keep additive columns and identities on application rollback. Mixed old/new writers
are not verified: every writer must advance revisions before promoting checked
Android clients. An old writer can otherwise change names without incrementing the
new revision. Deployment preparation must verify all writer versions and schema,
preserve recovery journals/creation receipts and perform designated live acceptance.
No production migration, deployment, billing activation or distribution is authorized.

## Evidence and remaining gates

Iteration103 baseline SQLite2failed/1passed3.74s; initial17passed10.11s; expanded
63passed29.53s. Focused PostgreSQL95passed/1skipped59.76s preceded final lost-reply,
verify-data and lifecycle cases. Final focused SQLite101passed/1skipped75.00s,
plus2 isolated export/erasure checks; final focused PostgreSQL and full exact-candidate
results are recorded in the external iteration103 evidence. Do not infer a final
pass from these earlier stages. Tests use synthetic data only.

Coverage includes concurrent writers, legacy-vs-checked conflict, ABA names, replaced
IDs, ownership, both default/additional workspaces, revocation, malformed input,
Unicode limits, immutable replies despite a following write, lost acknowledgements,
populated/repeated preparation and readonly verify refusal. Exact application and
PostgreSQL full checks, hosted validation, Android adoption, deployed/live/physical/
TalkBack/released-iPhone acceptance remain distinct requirements. All79 inherited
commercial/security findings remain. Commercial gate FAIL.
