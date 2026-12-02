# Instagram reconciliation attempt guard — review candidate

The isolated baseline reproduced three defects: a delayed container-status reply
overwrote a newer review attempt, overwrote a newer receipt in the same attempt,
and marked unattributed activity history as published. This is synthetic evidence,
not an observed production incident or real Instagram acceptance.

Reconciliation now conditionally updates the publication against its original
owner, brand, draft, connection, platform, unknown status, review code and receipt
JSON. A lost comparison refreshes the local row and returns without updating
history or draft summary. The existing provider status read, throttle and
PUBLISHED-only success rule remain; there is no resend or new provider grant.

Only activity with a matching actual provider post receipt is confirmed. Legacy
activity with no receipt/attempt identity stays unknown, even when the publication
ledger is resolved. That attribution gap remains open and must not be concealed by
marking every row for the draft/platform successful. Scheduled rows require exact
publication ID, review code, owner, brand and destination; status/content changes
are guarded at update time. No schema migration or backfill is introduced.

Baseline: 3 failures in4.05s. Initial adjacent checks25passed15.38s. Expanded
SQLite51passed32.43s/PostgreSQL51passed32.58s precede the final schedule-owner guard
and HTTP-route regression. Exact committed full SQLite/PostgreSQL and hosted
verification are required and retained in the workspace iteration111 evidence.

Rollout is not authorized by these tests. Preserve all79 commercial/security
findings and existing provider acceptance requirements. The Android candidate
uses stored exact-attempt checks and does not initiate this provider refresh.
Rollback must retain receipt/review metadata and unknown-outcome fences; restoring
the old unfenced handler reintroduces the reproduced race. Do not clear history,
retry delivery, change billing, or deploy broad account/RLS changes as recovery.
