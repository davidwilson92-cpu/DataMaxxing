# Checked draft rename — review preparation, 1 December 2026

Released iOS1.0.0 build25 / fe7f06515f5b2646c35175bfae92547971cde528,
ios/Zova/NativeScheduleView.swift:17,21–24: Rename opens a title input and Save
sends legacy form title and revision to /drafts/{id}/title, then reloads. Rename
is also offered for historical posts. Android currently uses the same legacy form.
Neither client submits creation identity. Do not count later candidate sources as
released-device evidence.

## Behavior and contract

The legacy route retains its existing saved/title/revision response and title
normalization. It now captures id/user/brand/created_at/revision, checks the active
account auth_version under its writer lock, and atomically updates only that exact
record/revision. Replacement or concurrent revision changes return409. Historical
post titles remain editable metadata; content, publication and scheduling state
are not mutated. No provider call or charge is introduced.

New capability draft_identity_rename:1 advertises POST
/api/drafts/{id}/title/checked with strict JSON title, revision and
expected_created_at. Path IDs are1..2^63-1; revisions0..2^63-2 so increment cannot
overflow. The raw title is1..1000characters and its whitespace-normalized value
must be1..120characters. Creation identity is a nonempty string of at most64characters.
Response includes saved:true, normalized title, next revision and original created_at.
Clients must validate the acknowledgement, preserve entered title on uncertain or
rejected outcome, and never fall back to the unbound form. Capture account/brand,
revision and identity when opening the rename editor, not after the save gesture.
A conflict requires refresh and deliberate review; never overwrite a new title by
silently refreshing the revision and retrying.

Legacy in-request protection does not close prerequest stale-ID reuse for clients
that omit creation identity. Android adoption, actual pairing, native UX and physical
acceptance remain required. Unknown response means check saved state; replay with
old revision returns409 if the original write already committed.

## Browser deletion recovery correction

The browser deletion route previously labelled every helper HTTPException as
retained delivery history. Changed-draft409 now gives refresh/review guidance;
delivery-history409 retains its explanation; other errors, including revoked-access
401, reach the existing error handler. This changes no deletion authorization.

## Evidence and rollout

Iteration94 retains baseline3failSQLite6.76s/PostgreSQL5.43s and initial20SQLite
13.63s/3PostgreSQL4.34s passes. Separate browser baseline2fail3.47s. Expanded88focused checks passed SQLite53.34s/PostgreSQL53.79s,2dependency warnings each. Exact full/hosted evidence must pass before promotion.
All tests use synthetic records, never real provider delivery.

No schema or dependency migration. Backend first, then checked Android client;
verify capability and POST contract through the deployed edge on designated test
data before distribution. Rollback must keep newer clients fail closed, never
silently downgrade. Existing creation/generation/deletion journals, tombstones,
account data and delivery safeguards remain intact. No production deployment or
billing activation is authorized. Retain all79 inherited commercial/security
findings. Physical devices, actual released-iPhone comparisons, production signing,
Play and named operational ownership remain independent release requirements.
