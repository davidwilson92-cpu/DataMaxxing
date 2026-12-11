# Performance follow-up — 11 December 2026

Owner requested measured, iterative performance improvements and internal delivery.
Production/public release remains manual. Owner subsequently approved $7/month for staging web compute only; applied
0.5 CPU/512 MB, one instance. Production and database plans are unchanged. Preserve all 79 commercial findings and prior paid-launch safeguards.

Baseline: build40 is the latest VALID TestFlight upload. Its paid staging backend
is Render srv-dca4ii6k1f9s738ole9g, Free, Frankfurt, one instance. The first public
health request took27.342s versus0.075–0.133s for seven immediately subsequent
requests. One observation, not a cold-start percentile. Render documents idle
sleep on this tier; code changes cannot remove that hosting limitation. Resource
metrics showed about100MB RAM and low idle CPU; HTTP latency metrics unavailable.
Application logs separately show overlapping subscription refreshes (0.8–1.9s)
followed by redundant account reads. These are server durations, not iPhone render
timings. No physical-device trace has been captured in this task.

Iteration1: five independent Schedule count queries become one SQL statement,
retaining explicit owner/brand predicates. Synthetic SQLite,500 drafts,5ms injected
per SQL round trip,n=20: median33.63ms→8.23ms, p95 nearest-rank34.57ms→8.83ms.
This is not a measured production database speedup.

Iteration2: provider follower/feed reads start together on the existing bounded
executor. ORM/token work remains on the request thread; each collector rechecks
current grants. Existing user/brand/credential-signature cache keys, partial
results, freshness timestamps and disconnect rejection remain. Synthetic120ms
Instagram responses,n=10: median253.20ms→130.73ms. Live provider timing unmeasured.

Native: coalesce only overlapping subscription refreshes and use their existing
verified billing response without a second account request. No entitlement TTL
cache or purchase mutation replay. Clear pending reads on account/brand changes.
Campaign overview reads run concurrently. Returning startup overlaps server config
with authenticated loading but reveals product UI only after both succeed.
Completed onboarding no longer adds a startup request. Slow Performance reads use
local cancellable state instead of blocking navigation; older replies are ignored.

Required validation: full application/PostgreSQL/native/UI/archive checks against
the exact candidate. New native tests compare controlled serial/concurrent paths,
check fresh expiry reads and sign-out isolation, and exercise navigation during a
15s simulated provider delay. Existing tests cover Basic/Premium, pending billing,
provider failures, brand isolation, saves, scheduling and unknown publish outcomes.
No live social posts, real AI generation or customer payments are part of this run.

Iteration3: native Campaign history uses20-row stable-ID pages with Load more,
including Basic read-only history. Legacy web/client listing stays compatible.
Tests cover125 campaigns, insertion between pages and foreign user/brand isolation.

Remaining audit limits: physical verification of wakeup removal; external AI/social/Apple response latency;
physical
iPhone startup/render/text-entry traces; sustained multi-user load. Existing draft
pagination, scoped provider caching, off-main API decoding and parallel Schedule
reads already exist and are retained. No new model choice, speculative index,
authentication shortcut or publishing retry introduced.

Internal acceptance: compare cold/warm open; rapidly switch Performance→Account;
open Campaign and saved work; edit/save/reopen a post; change brands; verify current
plan, Restore, Apple management return and Basic/Premium restrictions. Record times
and errors. Improvement in controlled tests is not public-launch certification.

Validation follow-up: the paywall UI fixture returned a ready flag instead of the
real billing presentation. Corrected that fixture and reject incomplete billing
refreshes before changing the account; malformed responses retain the paywall and
existing billing state. Native compile and UI validation must pass before internal
group assignment. Build41 is superseded and was not assigned. Full measurements
and delivery status are maintained in PR63 and the performance-20261211/RESULTS.md
artifact beside this worktree. Public launch is not certified.
