# TestFlight purchase diagnostics — 8 December 2026

Build 34 loads products but the owner reports purchase cancellation before any
Apple confirmation sheet and SKInternalErrorDomain21 on Restore purchases. The
owner reports iOS26.2.1, a UK Media & Purchases account, and In-App Purchases Allowed.
The missing Developer menu and displayed USD price do not prove the cause.
PaidMembership uses Apple's Product.displayPrice; no fixed USD price is supplied.
Apple setup checks found the explicit bundle ID and IAP capability enabled,
active commercial agreements, and Basic price/localization/UK availability.
No successful physical-device purchase is established.

This bounded candidate preserves each purchase/restore checkpoint and adds an
on-device support report after a user-triggered operation. It captures app/build,
OS, time, checkpoint, runtime payment permission, last observed storefront, product
and currency, and an allowlisted error domain/code chain. StoreKit system/network
wrappers are unwrapped without copying descriptions, arbitrary userInfo, account
tokens, receipts, URLs or credentials. Unknown domains are replaced with OtherError;
traversal is bounded. The report is memory-only, resets on the next operation/view,
and is shared only through the user's explicit Share support details action.
Storefront lookup is independent of purchase execution and does not delay alerts.

Diagnostics preserve thrown errors and the original purchase outcomes. A cancelled
result is recorded as cancelled with no invented underlying error. Wrapped internal
Apple errors now receive a useful support message. Transaction verification,
account-token ownership, server delivery before finishing, and entitlement checks
remain unchanged. No fallback purchase route or automatic purchase retry is added.

Validation pending: native compilation, StoreKit tests, diagnostic privacy/error
tests and required application/PostgreSQL checks on the exact revision. The tests
include wrapped error21/server3504, network errors, unknown-domain masking, bounded
chains, cancellation, delivery failure and restore-sync failure checkpoints. Local
StoreKit tests still do not prove real TestFlight payment-sheet presentation.

After passing validation, use the existing paid internal TestFlight workflow and
group. Ask the owner to retry Restore purchases, dismiss the alert and open Purchase
support details; the report should identify whether the failure is AppStore.sync,
transaction verification, Zova delivery or account refresh. A purchase attempt can
then establish runtime storefront/currency/permission and cancellation state.

Public release remains manual. No production backend rollout, migration, real
charge or public release is included. All 79 deferred findings retain their status;
this change improves diagnosis, not proof of purchase recovery or commercial readiness.
