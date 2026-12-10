# Paid launch candidate — 10 December 2026

Owner requested a clean TestFlight candidate after build 39 succeeded. Public release remains MANUAL. Live customer charging and production subscription enforcement are not authorised by this task.

## Evidence carried forward

- Build 39, 10 December 21:58:55 UTC: verified Basic Monthly Sandbox transaction in GBP in the isolated Apple view, without an account token. It did not activate Zova or finish that diagnostic transaction.
- Following the authorised sandbox purchase-history reset, the normal Zova flow delivered an account-bound transaction successfully. Paid staging returned HTTP 200 twice at 22:24:24 UTC. The owner confirmed Basic persisted after relaunch and Restore reported Access restored.
- These establish build-39 live Sandbox/staging purchase and recovery. They do not establish production readiness or validate the new candidate.
- Fresh App Store Connect audit: one subscription group 22646733; Basic monthly/annual level 2, Premium monthly/annual level 1. All four products READY_TO_SUBMIT. Version 1.0.1 PENDING_DEVELOPER_RELEASE and MANUAL. Do not release the previously approved binary as this new candidate.
- Production native config: billing configured, review Sandbox routing enabled, subscription enforcement false. Paid staging: Sandbox and subscription enforcement true. The new internal TestFlight workflow deliberately targets paid staging; the production build uses the production default. Neither is interchangeable evidence for the other.

## Implementation

- Basic single posts; Premium campaigns and recurring automation. Guard creation, approval, dispatch and legacy scheduled dispatch. Retain history and allow safe pause/cancellation; do not resend unresolved provider work.
- Current subscription displayed, current product disabled, existing Apple subscribers directed to Apple's management sheet for upgrade/downgrade/period changes. Restore and recovery retain strict appAccountToken ownership and server verification before finishing.
- Signed renewal preference stored separately from current product. No early downgrade or upgrade grant. Explicit grace/retry/revocation state. Foreground/management-return refresh reconciles Apple's current state.
- Native purchase preflight and web checkout share a user lock. Existing Stripe payments/open checkout block Apple; an unresolved Apple purchase intent blocks another Apple start and web checkout. Cancellation is tied to its intent revision. A pending or ambiguous payment stays blocked until verified delivery or cancellation; absence of an entitlement alone is not proof an Ask to Buy request was cancelled.
- Four nullable/defaulted additive billing columns; no data rewrite or destructive migration. Old application versions remain compatible.
- Diagnostic runtime screens, probes, launch gate and workflow removed. Investigation sources retained under docs/investigation/build39 outside Xcode targets. Release gate rejects diagnostic/test assets and production staging strings. Debug fixtures remain build-only test infrastructure.

## Apple rules checked

[Apple subscription information](https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/auto-renewable-subscription-information/) and [subscription billing](https://developer.apple.com/documentation/storekit/handling-subscriptions-billing): higher-level upgrades take effect immediately with Apple's billing adjustment; lower-level downgrades at renewal. Equal-level, different-duration changes occur at renewal. Apple manages the actual amount, renewal date and confirmation. Zova follows verified transactions and signed renewal data.

## Validation status

In progress. Required application, PostgreSQL, native simulator, archive and final physical-device checks must be recorded against the exact candidate before internal delivery. All 79 deferred-register sections remain open at their prior status unless separately evidenced; this bounded change does not certify the entire commercial product.

Physical acceptance still required on the new build: Basic single post, Premium Campaign, same-plan/repeated taps, upgrade, scheduled downgrade, monthly/annual change, cancellation/pending/interruption, Restore/relaunch and cross-provider management. Never describe local StoreKit tests as live Apple Sandbox or production purchases.
