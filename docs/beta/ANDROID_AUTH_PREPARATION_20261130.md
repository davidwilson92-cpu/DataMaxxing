# Android browser authentication preparation — not deployed

Baseline backend checkout: `66fa9c0400d54f297c5845ce61f6c6f0bc952a7d`.
Candidate branch: `codex/android-browser-auth-20261130`.

The existing browser authorization flow only registered `zova-ios`. The bounded
candidate adds a separate `zova-android` registration using the same consent,
S256 PKCE, one-use authorization code, device session and refresh controls.
No schema migration, account/data movement, billing change or provider grant is
included. The default native-config response remains the iOS client; Android
requests `/api/v1/native-config?client_id=zova-android` explicitly. Missing or
invalid Android configuration returns disabled and cannot create a grant.

Required deployment configuration, to be reviewed before enabling:

- `ZOVA_MOBILE_ENABLED=true` is the existing shared native gate.
- `ZOVA_ANDROID_REDIRECT_URI`: exact owned HTTPS callback, proposed
  `https://zova-social.com/mobile/android/callback`. No credentials, query,
  fragment, whitespace, backslash or nonstandard port are allowed.
- `ZOVA_ANDROID_PACKAGE_NAME`: final application ID, not an assumed preview ID.
- `ZOVA_ANDROID_SHA256_CERT_FINGERPRINTS`: one to four comma-separated SHA-256
  signing-certificate fingerprints in colon-delimited hexadecimal format.
  No debug certificate or production signing identity is supplied by this change.

`/.well-known/assetlinks.json` remains unavailable unless all required association
values are valid. It declares only link handling, not credential sharing. With
Play App Signing, use the app signing certificate delivered to devices, which
can differ from the upload key. Official references checked 30 November 2026:
[website associations](https://developer.android.com/training/app-links/configure-assetlinks)
and [device verification](https://developer.android.com/training/app-links/verify-applinks).

The Android client still needs encrypted pending-state handling, exact callback
and state checking, one-time code exchange, expiry/cancellation/restart behavior,
and verified app-link acceptance. A server patch alone does not close Android
authentication parity. Browser Apple authentication requires designated-account
provider acceptance; no successful Apple journey is claimed by synthetic tests.

Local verification uses disposable SQLite data, synthetic credentials, and
blocked external provider HTTP. Evidence lives in the Android project's shared
`outputs/zova-android-commercial/iteration22-*` records. Exact results and commit
must be appended after tests complete. SQLite results do not substitute for
required PostgreSQL/application CI, production association verification or
physical-device acceptance.

Before deployment, review the exact diff and all mandatory application/PostgreSQL
checks, preserve the 79-section deferred register, obtain deployment authorization,
and verify the package, signing certificate and domain ownership. Keep charges
disabled and existing iOS callback configuration unchanged. Do not merge or deploy
the broad account/service/RLS migration as part of this change.

Rollback: disable the Android registration by removing its redirect configuration
and withdraw its association configuration. Device association caches may outlive
the website change; withdrawal is not an immediate device-side revocation. The
server registration check must remain the authority for accepting new grants.
Existing device-session revocation is
separate; do not imply disabling new grants revokes already issued sessions.
No database rollback is needed for this patch. Existing iOS flows must be checked
before and after any authorized deployment. Production remains unchanged.

## Android client implementation acceptance still open

1. Fetch the Android-specific configuration and require the expected client,
   HTTPS origin and exact callback. Never silently use the iOS registration.
2. Generate independent cryptographic state and verifier; store pending request
   material in the existing device-bound encrypted vault with bounded expiry.
   Do not put verifier, code or tokens in saved-state Bundles, logs or screenshots.
3. Open the system authentication browser. Keep cancellation and unavailable-
   browser recovery understandable, with password sign-in still available.
4. Accept only the exact registered callback and unique expected parameters;
   check pending state and expiry before any code exchange. Reject foreign,
   duplicate, malformed, unsolicited and expired callbacks without changing an
   already authenticated account. Remove the callback from the retained Intent.
5. Consume pending authority before transmission; never automatically replay a
   code after timeout, process death or lost response. A fresh sign-in is safer
   than silently retrying a one-use grant. Preserve unrelated draft recovery.
6. Store accepted credentials securely, identify the authoritative account, then
   load the same brands/drafts/connections as password sign-in. Handle recreation
   and process death without resurrecting another account's UI or saved fields.
7. Verify fixture rejection cases, browser cancellation, cold-start callback,
   foreground callback, expired request, duplicate callback, bad token response,
   storage failure and interrupted exchange. These are independent from real
   Apple/browser provider acceptance and OS app-link verification.

Security review correction: configuration now rejects even empty userinfo, query
and fragment delimiters. Additional regressions cover these cases; a syntactically
empty query/fragment can still break callback construction.

Initial local result: 67 focused Android/iOS/native-presentation tests passed in
39.32 seconds on Windows/Python3.12.10 with disposable SQLite. Two library
deprecation warnings remain. An additional Android cancellation regression and
the broader Python suite were then exercised: 848 passed, 2 failed, 2 skipped,
24 warnings, 2 subtests passed in411.12s. One failure is the expected changed-scope
guard. The other is a campaign upload ImportError, passing alone and in the ordered
first153 tests (152 pass plus scope failure). Root cause remains unresolved; these
passes do not erase the original failure. A fixture-only diagnostic hook captures
the traceback on recurrence without changing production content-free logging.

The candidate scope is being deliberately updated for these bounded auth changes,
tests and this retained known-gap note. This is a review record, not permission to
deploy, a passing CI claim or commercial approval. No other runtime files, iOS
implementation, schemas, controls or inherited register sections have changed.

Final local SQLite rerun with the corrected callback cases and reviewed scope:
853 passed, 2 skipped, 24 deprecation warnings and 2 subtests passed in455.39s.
Evidence: `iteration22-sqlite-final.txt` and `iteration22-sqlite-final-results.xml`.
The transient media ImportError did not recur under diagnostic capture; its root
cause is still unresolved and retained as BACKEND-MEDIA-IMPORT-001 in the Android
readiness register. No production logging was relaxed. This is Windows/SQLite
evidence only. PostgreSQL/Linux CI, real authentication providers and deployment
remain unverified and required before release.
