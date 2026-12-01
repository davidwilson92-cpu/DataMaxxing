# Draft identity save preparation — review only

This change is not deployed and does not certify commercial readiness.

## Contract

`POST /api/drafts` adds `created_at` to its existing id/revision receipt. It is
serialized identically to the owned draft GET response. Clients must retain this
creation identity from the creation receipt or the original owned draft snapshot;
a fresh read after losing that identity cannot prove it is the same original draft.

`PATCH /api/drafts/{id}/checked` requires `expected_created_at` (a nonempty string
of at most64characters) and a strict nonnegative signed64 revision. It uses the
existing ownership, brand, editable-state, workspace-media validation and revision
rules. An identity mismatch returns409 before mutation. Missing/invalid required
fields return422. A foreign account/brand draft returns404.

All workspace saves also fence their atomic update with the id, user, brand and
creation date captured before validation. A replacement during validation cannot
receive the stale save, even if its revision matches. Revision conflicts still
return409 and preserve the newer content.

The existing PATCH route remains available for released iOS/web clients. Optional
expected_created_at is honored there, but a legacy client that omits it cannot
recognize replacement before the request's first read. Do not claim that legacy
window is closed. The distinct checked route prevents an updated client silently
falling back to an older server which ignores an unknown JSON field.

`GET /api/native/account` advertises `draft_identity_save:1`. Updated Android must
require that capability, use the checked route without retrying the old endpoint,
retain creation identity on new and opened drafts, and retain edits if the service
is older or the identity is missing. Recovering a local copy requires explicit user
choice; never attach unknown original edits to an arbitrary fresh record.

## Deployment and rollback

No database migration, provider activity, billing change or broad account/RLS
change. Backend preparation must be validated and approved before deployment.
Android integration and end-to-end rollback behavior are still required. Old
clients remain supported. An updated client on an older server must stop the save
and preserve local recovery; it must not silently use identity-blind writes.

All79 inherited findings remain. Generic creation lost-acknowledgement idempotency,
non-workspace mutation identity checks, real deployment/physical-device acceptance
and broader release/security requirements are not closed by this contract.
