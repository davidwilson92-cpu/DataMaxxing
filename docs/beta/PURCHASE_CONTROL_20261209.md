# Isolated Apple purchase control

Owner requested a new TestFlight version after builds 37/38 still failed before
Apple confirmation. This candidate closes engineering diagnostic gaps; it does
not claim to repair Apple's internal errors 14/21. All 79 commercial findings
remain tracked. Public release remains manual; no production backend changes.

## Isolation and safety

The dedicated manual `paid-testflight-purchase-control` workflow uses the existing
staging backend, signing identity and standard export with upload-only publishing.
It sets `ZOVA_PURCHASE_CONTROL=YES`. The launcher requires both that setting and
the exact HTTPS staging hostname; ordinary/public builds use the normal root.

The control root does not instantiate `NativeProductRoot` until Open Zova normally
is selected. Consequently no Zova sign-in, account token, shared catalogue, backend
client or membership recovery task participates in the isolated test. A direct-ID
`ProductView` loads products itself with no purchase-options modifier. App identity,
signing, device and Apple account remain shared: this is not a separate app.

The tester must cancel the system confirmation, not confirm a subscription. The
diagnostic never delivers, grants, rebinds or finishes a transaction. Verified,
unverified, pending, unknown or interrupted outcomes lock repeat testing across
launches; the report is retained. A successful test may change sandbox subscription
state and trial eligibility. Stop and review deliberately before any further
purchase; do not auto-finish or clear history to hide that outcome. Normal native
and server account-ownership checks remain unchanged and reject unbound purchases.

## Evidence improvements

- Explicit purchase start/completion UTC, monotonic elapsed time, observed-sheet
  Yes/No, build/OS, product and allowlisted error codes. Reports persist on device.
- No automatic AppTransaction probe before either native purchase view. Installation
  shared/refresh checks are explicit and separate from presentation testing.
- Explicit, ephemeral, credential/cookie-free HEAD checks to two fixed Apple sandbox
  hosts, redirects refused, ordinary TLS validation intact, bounded timeouts.
  HTTP 403/404 responses are recorded as connectivity only. Date headers allow a
  qualified approximate device-clock comparison, not an automatic clock diagnosis.
- Include safe underlying OSStatus/CFNetwork error domains without error messages,
  arbitrary userInfo, account tokens, signed receipts, certificates or response bodies.
- Explain separate Sandbox Apple Account testing and link Apple's current guide.
  The app cannot read/switch the purchasing account or enable Developer settings.

## Required acceptance

Native unit/StoreKit tests cover tokenless success retained unfinished, normal
ownership rejection, cancellation/pending classification, gating, private-error
redaction, credential-free HTTP403 probe and clock parsing. Dialog-enabled UI tests
must show the pure ProductView confirmation then cancel; an interrupted probe must
lock on relaunch. Compile both ordinary Release and control Release. Required
application/PostgreSQL and exact-scope checks remain mandatory.

Simulator checks are not physical TestFlight purchase proof. On the phone, first
use the Apple-only test and cancel if confirmation appears. Record Yes/No, share
the report, then run separate installation/HTTPS checks if the test is unlocked.
Use Open Zova normally for the existing account-bound purchase path. Reopening
starts the control again without deleting the existing Zova session.

## Remaining evidence

A second Apple sandbox account must be provisioned/selected through Apple's tools
with owner-controlled credentials; no account change is claimed here. Exact failed
purchase correlation in the full device unified log and Apple's interpretation
of certificate-trust telemetry remain outstanding. No TLS bypass, account reset,
public release, external tester invitation or customer-charge change is included.
