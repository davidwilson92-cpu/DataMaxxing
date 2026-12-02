# Exact reviewed-attempt provider refresh — review candidate

POST /api/publication-outcomes/refresh accepts the same owned review-token JSON
body as /check. /check remains stored-only. Neither route dispatches, retries,
cancels, purchases or grants access. New capability publication_attempt_refresh:1
is separate from publication_attempt_outcome:1; existing clients remain compatible.

Refresh validates the owned/scoped review, original draft identity/revision and
expected destinations before calling the existing Instagram/TikTok reconcilers.
Different attempts, changed destinations, unsubmitted/legacy/malformed snapshots
cannot supply a provider refresh target. Results are re-read after reconciliation.
Provider/parser failures keep last committed evidence and omit private diagnostics.
Existing provider timeouts/throttles remain; at most the two supported reconcilers
are eligible per request. X/Facebook outcomes are stored reads, as in the released
backend flow; do not imply universal remote reconciliation.

An in-flight TikTok destination-change test reproduced a stale reply marking the
changed destination published. TikTok claim/completion now fence owner, brand,
draft, platform and connection in addition to status/review/receipt. Activity is
owner scoped; scheduled receipt updates compare exact identity/status/content.
Instagram's iteration111 guard remains unchanged.

Result additions:
- url: only a published, HTTPS, known-platform direct post path without credentials,
  custom port, query, fragment, whitespace or backslashes. Other URLs are omitted.
  A receipt is never converted into an invented public URL.
- refresh_available: an explicit provider status read is eligible.
- refresh_needed: a client may continue bounded foreground checks for processing
  or an unresolved public TikTok post link. Inbox delivery stops automatic polling
  but remains explicitly refreshable after the user finishes in TikTok.

complete still means every intended ledger outcome is terminal, not that every
platform succeeded, a scheduled job executed, or a public link exists. A published
outcome may have complete=true and refresh_needed=true while its URL is pending.
Android must retain an encrypted result receipt/context after clearing uncertainty
to support this distinction without releasing any newer attempt's journal.

Baseline route2failed1passed4.36s (foreign404 alone not authorization evidence).
Initial15passed10.56s. TikTok destination race1failed3.12s. Focused SQLite74passed
42.77s/PostgreSQL74passed42.51s precede the final capability/stale-attempt/link tests.
Exact full local/hosted evidence is maintained in iteration112 workspace artifacts.

No migration/deployment is authorized. Preserve all79 findings. Android adoption,
stable result-screen targeting, lifecycle-bounded polling, native/local-backend,
physical and real-provider acceptance remain open; PAR073 is still failing.
Rollback must preserve review/receipt metadata and uncertainty fences. Removing
the refresh capability must disable that client path, not fall back to draft-only
evidence. Do not clear data or resend to recover a missing/legacy attempt.
