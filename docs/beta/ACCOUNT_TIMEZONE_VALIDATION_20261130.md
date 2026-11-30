# Account timezone validation — review preparation, 30 November 2026

Status: local implementation under verification; not deployed or approved for release.

`POST /account/preferences` previously replaced an unrecognized timezone with
Europe/London and returned success while applying the other voice fields. Android
picker work exposed the risk of silently changing scheduling expectations when a
client and server disagree about a timezone. Android43234d8 separately checks the
authoritative value after saving; this does not repair other clients or the backend.

The bounded backend correction rejects an unknown, whitespace-padded, explicitly
blank or duplicate timezone with an actionable422 response before preference edits.
The form dependency preserves an explicitly empty value instead of letting the
form parser replace it with the omitted-field default. Valid named zones retain
their exact identifier; JSON success and web redirects remain unchanged. Requests
that omit timezone retain the existing Europe/London default for compatibility.
No historical preference data is rewritten. No schema, account/RLS/service migration,
authentication, publishing, entitlement or charging control is changed.

Regression evidence is retained in outputs/zova-android-commercial outside this
repository. The initial unknown-zone case returned200 instead of422. After basic
validation, whitespace produced PermissionError on the Windows timezone-resource
path; explicit whitespace validation fixed that. The next boundary check reproduced
empty-form default substitution. These failed runs are retained, not erased.

Required verification: unchanged stored timezone, tone and examples after every
rejection; valid US daylight-saving, Nepal fractional offset, Lord Howe half-hour
daylight-saving and UTC identifiers; JSON and web response compatibility; omitted
field compatibility and duplicate-value rejection; adjacent account/brand tests;
exact reviewed scope; full application and PostgreSQL/Linux checks.

No live account is used for this test. Tests use disposable local database data
with external HTTP blocked. No backend deployment, grant, charge, delivery or
distribution is authorized by this record. The production deployment revision is
still independently unverified. The earlier intermittent campaign-media ImportError
and all79 inherited commercial findings remain open.

Rollback preparation: the correction has no data migration. Reverting it would
restore silent substitution, so prefer a bounded forward fix. Any authorized
deployment must use the existing backup, exact-candidate, health and rollback
procedures and retain the Android warning. Production acceptance remains separate.

Focused verification:51tests passed31.63s on Windows/Python3.12.10 disposableSQLite,
and the same51passed44.17s on an isolated loopback PostgreSQL18.7 Windows cluster.
Both runs retain2library deprecation warnings. Evidence:iteration28-final-focused.txt
and iteration28-postgres-focused.txt/XML. These are local contract/account checks,
not Linux CI, real provider, production deployment or full release certification.
Full SQLite suite is running; full PostgreSQL remains to run in a fresh database.

Full local SQLite validation completed:866passed,2skipped,24warnings and2subtests
passed in408.10s (iteration28-full-suite.txt / iteration28-full-results.xml).
No campaign-media ImportError recurred; its original finding remains unresolved.
Full PostgreSQL verification is next. Hosted Linux CI is not established: the
local GitHub CLI is signed out, and no push or workflow dispatch was performed.
