# TestFlight purchase audit — 8 December 2026

## Finding and evidence boundary

Build 35 still cancels before any Apple confirmation sheet. Restore fails at
`AppStore.sync()` with `StoreKitError.systemError -> SKInternalErrorDomain:21`.
No successful physical-device purchase or restore has been demonstrated. The
error alone does not establish an account, region, OS or Apple service defect.

The owner's 22:07 screenshot confirms that changing all four subscriptions to
App Store-only/no multiseat did not resolve this failure. That correction matches
the account-bound entitlement design, but must not be reported as the root cause.
Screen Time allows purchases, Media & Purchases is signed in, changing networks
made no difference, and no second device is available. Do not repeat those checks.

The build-35 diagnostic screenshot reports iOS 27.2.1 (24B156), USA storefront,
USD catalogue, purchases allowed, and the storeSync stage. This supersedes the
earlier manually supplied OS version. The reported USD value is not a charge;
restore has no selected product. UK account location alone does not explain it.

## Binary and configuration review

Downloaded the actual Codemagic build-35 IPA, source a338837e573873545813f89c153a067bf3ed77c4,
from successful build 6b184674519fdb66d5c5e03c. SHA-256:
`4ee55bf1aaa3801e5a9d549e4ce8c610e520b8cd9d9e8842105aa0a7841ea57f`.

* Bundle com.zovasocial.app, app 1.0.1 (35), team 7B4W8RN6GX, SDK iphoneos26.5.
* Embedded profile ZovaSocialTestFlight, expiry 9 October 2027, app identifier
  7B4W8RN6GX.com.zovasocial.app, distribution signing, get-task-allow false.
* Mach-O signed entitlements agree with profile/app identity. Apple sign-in and
  associated domains are present. IAP does not require a separate signed entitlement.
* Backend is the isolated paid-staging Render service. No .storekit catalogue or
  test bundle exists inside the IPA. TestFlight export is internal-only.
* This is Codemagic's pre-upload artifact, not the Apple-resigned installed image.
  Its identity/signing review found no packaging fault; that is not an on-device
  receipt or Apple authentication check.

All four source product IDs match App Store Connect. Agreements/bank/tax were
active in the preceding audit. Products are Prepare for Submission; Apple TN3186
does not require prior App Review for sandbox testing. Products load on the phone.
The supported catalogue and intro offers are locally exercised in GBR/GBP. There
is no hard-coded USD price in the native chooser.

During this audit, the live availability dialogs for Premium Annual, Premium
Monthly and Basic Annual explicitly showed United Kingdom and United States
checked (Basic Monthly was checked in the preceding audit). No availability or
price changes were made. Later in the audit the service-level ordering was corrected
as described below. The public staging native-config endpoint returned
enabled/native_billing/subscription_required/sandbox_billing all true. Detailed
Render logs were not inspected: the connector has no selected workspace and the
earlier workspace-confirmation request remains pending.

## Purchase, restore and server review

The branded SwiftUI screen obtains its `PurchaseAction` from its environment,
Apple's recommended automatic presentation context. It passes one server-issued
appAccountToken and makes one purchase call. No automatic fallback/retry is used.
The inactive-scene privacy cover overlays, rather than removes, the purchase view.

Restore reads current entitlements before explicit AppStore.sync. The observed
error is before transaction delivery or server account refresh. Zova cannot turn
a successful server verification into that StoreKit sync error.

Both foreground completion and transaction updates verify the signed transaction,
known product and matching account token. The server verifies bundle/app/environment,
checks the authenticated owner and token, fetches Apple's current signed status,
and serializes updates on the account row. Delivery precedes finish. Expired or
revoked access is not granted. No tokenless route or client-only entitlement is
introduced by this candidate. Server API success with a real sandbox transaction
remains unproven until Apple produces one.

Apple sign-in is a separate AuthenticationServices flow, not StoreKit. The current
native UI explains the password request when linking an existing unverified Zova
account; a new Apple account has a separate explicit terms-consent step. Server
tests cover signed audience/issuer/nonce validation, consent and account linking.
The supplied StoreKit error screenshots do not reproduce an Apple sign-in failure.

## Discriminating checks added

The existing tests disabled confirmation dialogs. They covered delivery failure,
restore ownership and incomplete outcomes, but did not prove presentation. The
candidate adds two local UI tests with dialogs enabled: branded PurchaseAction and
Apple ProductView. Each must observe and cancel Apple's confirmation and leave no
transaction. These remain local StoreKit evidence, not live sandbox acceptance.

The isolated staging app gains an explicit Purchase checks sheet:

1. Read AppTransaction.shared and record verification, environment and identity
   matches. Do not record the signed payload, unique app transaction ID or account.
2. Only if unavailable/unverified, offer an explicit AppTransaction.refresh button.
   Apple may request authentication; never run refresh automatically.
3. Offer Apple's own ProductView for the same four products and same account token.
   It uses the existing verified delivery path; it does not bypass Zova membership.
4. Keep installation and purchase results together locally for voluntary sharing.

Verified Sandbox identity plus ProductView success would implicate the custom
presentation path. Failure in both views would weaken that hypothesis. Failure
of the independent installation check would point to a broader installation/App
Store authentication issue. None of those results alone proves a specific Apple
internal error meaning. Do not automatically retry or switch purchase routes.

References: [PurchaseAction](https://developer.apple.com/documentation/storekit/purchaseaction),
[AppTransaction.shared](https://developer.apple.com/documentation/storekit/apptransaction/shared),
[AppTransaction.refresh](https://developer.apple.com/documentation/storekit/apptransaction/refresh()),
[ProductView](https://developer.apple.com/documentation/storekit/productview),
[TN3186](https://developer.apple.com/documentation/technotes/tn3186-troubleshooting-in-app-purchases-availability-in-the-sandbox).

## Separate launch blockers

Public 1.0.1 is Pending Developer Release with the older free build 28 and free
metadata. Do not release that version as paid. Public release remains manual.
The audit found each subscription period at a different level and Basic above
Premium. Corrected and verified after reload at about 22:33 UTC: both Premium
periods are level 1; both Basic periods are level 2. This is not established as
the reason an initial purchase fails. Sandbox notifications point to the staging
endpoint; the production notification URL remains unset and must be configured
with the production billing deployment before paid launch. Preserve all 79 findings in
the commercial deferred register; this audit is not commercial certification.

## Validation

Initial candidate 1a1d55b passed application CI48174803668 (843 SQLite / 844
PostgreSQL tests, browser/recovery/image checks and retained beta guardrails).
Native CI48174803623 passed five StoreKit and four compact tests but failed the
new UI checks: one selector was wrong and the branded route failed in a test
scheme that did not declare a local catalogue. Dedicated Debug-only ZovaStoreKit
scheme in candidate 81151fa resolved presentation. CI48176817800 captured Apple's
actual confirmation sheet for BOTH routes (product, free trial, GBP price, no-charge
notice and Subscribe button). Both tests still failed because they expected Cancel
instead of the observed Close/dismiss control. Correct those assertions; do not
report the failed run as passing. Full application CI48176817799 passed again.
The archive scheme remains Zova with no local catalogue. Final exact-candidate
validation and physical-device acceptance remain pending.
No Apple support report has been sent. The prepared escalation is a draft only.
