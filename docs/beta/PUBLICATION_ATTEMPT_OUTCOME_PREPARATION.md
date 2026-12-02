# Reviewed publication outcome preparation

Review-only backend change based on633c2c1. No deployment, provider grant, real publication, broad schema/RLS migration or commercial approval.

New reviews freeze UTC draft creation identity and draft revision in the existing immutable JSON snapshot. Confirmation checks the frozen creation identity before any claim or provider dispatch. Old snapshots remain accepted by the existing confirmation route for compatibility; they do not gain verified identity retrospectively.

POST /api/publication-outcomes/check accepts exactly one JSON review_token (20–64 URL-safe characters, body at most1024bytes). Authentication and account/brand scoping are required. The token is never placed in a URL, returned verbatim or included in validation diagnostics. Keep request bodies out of infrastructure logs. Blocking authentication/database work runs in the thread pool.

The response identifies the review by SHA-256, includes draft_id,review_revision,frozen draft_created_at and every expected platform. It reads stored records only: no provider refresh, dispatch, retry, cancellation or database mutation. Every intended platform must have a row from that exact review and frozen destination connection. Missing,different-attempt,destination-changed,malformed,legacy and replaced-draft evidence stays incomplete. A current draft aggregate or another attempt cannot supply evidence for this review.

complete=true means every intended ledger outcome is known terminal (published,failed,cancelled or scheduled), not that every post succeeded, that a scheduled job executed, or that retry is authorised. Unknown,pending,inbox-completion-required and unsubmitted reviews remain incomplete. Clients must retain explicit confirmation and server duplicate prevention. Responses should be checked against the locally frozen identity and expected platform set before resolving recovery.

Limitations remain release gates: legacy reviews lack frozen identity; replaced ledger rows do not preserve historical receipts; never-submitted reviews are not durably cancelled by a read; stored evidence does not refresh provider state. Safe provider refresh, historical attempt retention and explicit cancellation need separate verification. In particular, audit legacy Instagram reconciliation concurrency before routing new recovery through it. Android adoption, real backend/device/provider acceptance, physical/TalkBack/iPhone parity, production configuration/signing/Play and operational ownership remain open.

No database schema change. Preserve snapshots and review/publication records on rollback. Roll back application code only; do not remove identity metadata or delete unresolved local journals. Older clients ignore additive metadata but retain their existing reconciliation limitations.

Prefinal focused evidence:20 reviewed/outcome tests pass; broader63SQLite tests pass39.97s and63PostgreSQL tests pass40.61s. A result-state label was clarified from superseded to different_attempt after these runs; exact-candidate full application/PostgreSQL and hosted evidence are still required. All79 inherited findings remain,commercial_ready=false.
