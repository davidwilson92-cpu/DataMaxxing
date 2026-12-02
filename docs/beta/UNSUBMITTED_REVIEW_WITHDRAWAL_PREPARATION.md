# Unsubmitted review withdrawal preparation

Review-only backend work; not deployed. All 79 inherited findings and the Android
commercial acceptance matrix remain required. No migration or billing change.

`POST /api/publication-outcomes/withdraw` accepts only a JSON `review_token` body.
The capability is `publication_attempt_withdrawal:1`. A future Android action must
require explicit user confirmation; neither polling nor startup may call it.

The operation locks the account in the same order as publication confirmation and
account deletion. It verifies the owned brand/draft/review snapshot, rejects any
submitted, legacy or unverifiable attempt, checks for delivery/job evidence, and
atomically changes only an unclaimed `review` to `withdrawn`. Expired unused
reviews can be withdrawn. The immutable reviewed payload is preserved. A delayed
confirmation cannot claim a withdrawn review. A concurrent confirmation that wins
first makes withdrawal fail. This does not cancel a published, scheduled, pending
or unknown delivery and does not send, retry or delete content.

Readback identifies `state:withdrawn`, `complete:true`, and each exact reviewed
destination as `state:not_submitted` with its original connection ID. This is
proof of revoked unused authority, not a manufactured provider result. Repeated
withdrawal is idempotent. Conflicting or malformed delivery evidence stays blocked.
Current Android e8e7215 does not yet accept this state or expose the action; it
fails closed. New client adoption and native/process verification remain required.

Initial absent-endpoint baseline: two failures. Targeted tests cover late
confirmation, submitted rejection, concurrent winner, owner/brand isolation,
expiry, immutable payload, conflicting publication/job records, malformed legacy
snapshots and non-reflective validation errors. Full SQLite/PostgreSQL, exact scope,
hosted validation, client adoption and release acceptance remain pending. No
real provider, physical-device or production evidence is inferred.

Rollback must preserve pending client journals and withdrawn review tombstones.
Do not deploy a rollback that treats `withdrawn` as reusable confirmation authority.
Legacy or historical attempts without sufficient identity remain unresolved.
