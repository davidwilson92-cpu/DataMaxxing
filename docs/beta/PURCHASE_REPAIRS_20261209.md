# Purchase recovery and App Review compatibility

This candidate corrects defects found after build 36. It does not establish a fix
for the owner's `SKInternalErrorDomain:14/21` failures. Apple feedback
[FB25917527](https://feedbackassistant.apple.com/feedback/25917527) is submitted.
Public release remains manual and all 79 historical commercial findings remain.

## Changes

- Observe Apple storefront updates, invalidate stale offers, and refresh products
  and introductory-offer eligibility. Preserve an in-progress purchase and reject
  superseded catalogue results. Both purchase views share the catalogue.
- Run transaction updates independently of restoration/catch-up. Cancel recovery
  when its account/session ends and retain deliver-before-finish ordering.
- Keep the initial installation result, combine repeated identical refresh results,
  identify purchase presentation origin, and show a visible refresh result with
  one sanitized error chain. No receipts, arbitrary error descriptions or tokens
  enter support reports.
- Support Apple Review sandbox purchases for explicitly designated, dedicated
  accounts while ordinary customers retain production verification and access.
- Preserve staging notification handling and provide an opt-in route for verified
  nonlocal sandbox events to the separately verified production review handler.
- Require review compatibility in the production archive readiness check.
- Update PyAV 18.1.0 (withdrawn for a double-free defect) to 18.1.1. API scope is
  unchanged; application/media regression and installed-package audits are required.

## Review-account configuration

Apple [tests purchases in the sandbox during review](https://developer.apple.com/help/app-review/before-submitting-for-review/configure-in-app-purchases).
Keep `APPLE_BILLING_ENVIRONMENT=Production` on the public deployment. Configure
`APPLE_REVIEW_USER_IDS` with comma-separated positive IDs of existing, active,
dedicated Zova review accounts. Do not designate paying customers or accounts
containing customer data or customer social connections. Existing live billing
history makes an account ineligible for the sandbox review context.

These accounts still need a real Apple-verified sandbox purchase. Their account
tokens and entitlements use the separate `apple-test` scope; client-supplied
environment fields cannot select access. Their live Stripe checkout, portal,
return and refresh paths are disabled. Ordinary customers continue to use
production Apple and live Stripe records. Removing a review ID withdraws its
sandbox eligibility without deleting transaction history or affecting customers.
Malformed configuration disables the review capability and stops a paid release
build; it does not switch normal customer access into the sandbox.

Provide the dedicated account credentials and explain sandbox review handling in
App Review notes. Never put those credentials in this repository or CI output.
The public `review_sandbox_billing` flag is readiness information, not account IDs.
Verify the actual review account can purchase and restore in the release binary.

## Notifications without replacing the staging callback

App Store Connect supports one sandbox notification URL. Preserve the existing
paid-staging URL. After deploying and testing the production review handler,
set `APPLE_REVIEW_NOTIFICATION_FORWARD_ENABLED=true` on staging only.

Staging first verifies the Apple notification and nested transaction. Local
account tokens are reconciled locally. Only verified nonlocal events can be sent
to the fixed `https://zova-social.com/apple/subscription-notifications` endpoint.
Production independently verifies signatures, app identity, sandbox environment
and current eligible review ownership before touching any entitlement. No
payload-controlled URL or redirects are permitted. Delivery failures return a
retryable error; receipt payloads are never logged. The feature defaults off and
cannot forward from a Production deployment.

Set the separate production notification URL to the production endpoint only after
the validated production handler is live. Test both environments, local staging
renewals, relayed review renewals, duplicate events, revocation and removal of
review eligibility. A verified TEST notification only acknowledges transport;
it never grants access.

## Release sequence

1. Pass exact-candidate application/PostgreSQL, native simulator/Release and package
   audit checks. Preserve existing users and data; no broad RLS migration is included.
2. Deploy the validated compatible server to paid staging and verify health,
   native configuration, sign-in and test-account billing isolation.
3. Prepare the production service, dedicated review account, verification secrets,
   production notification endpoint and optional staging relay. Verify the existing
   customer migration/access path before enabling subscription enforcement.
4. The `paid-testflight` archive checks sandbox configuration. The `paid-app-review`
   archive checks production billing and isolated review readiness. Build 36 is an
   internal-only staging archive and cannot be the public release artifact.
5. Demonstrate physical purchase, server access, restore, renewal/cancellation,
   expiry and wrong-account rejection. The owner's ProductView outcome remains an
   independent evidence requirement; simulator confirmation is not live acceptance.
6. Use the normal production App Store archive, attach the first subscriptions and
   correct review metadata, and retain manual release. Do not release old free28.

## Validation record

Implementation validation is in progress. Focused tests cover server-selected
review scopes, wrong ownership/environment, paid-customer preservation, Stripe
guards, SDK notification environment checks, relay restrictions, catalogue races,
recovery cancellation and diagnostic privacy/history. The real pinned Apple SDK
is exercised for environment/identity checks with signature decoding mocked;
this does not claim real cryptographic or live Apple validation.

Deployment and device results must be recorded separately from code/test results.
