# Zova Social 1.0.1 pre-submission review

Release decision on 26 November 2026: hold the Apple submission. The public UK iPhone build is 25. This review covers PR 51 at d25b1bb and local follow-up d4e8108.

## Customer journeys

| Area | Evidence | Finding |
| --- | --- | --- |
| Live Guide navigation | Followed 18 distinct destinations in the signed-in App Review workspace. Studio, Campaign, Schedule, Performance, Guide, legal pages, recovery and verification rendered. The Voice, Socials and Security fragments each resolved to an element on Account. | No redirect loop observed in those journeys. |
| External links | Opened the UK App Store listing, privacy policy, data deletion page, Instagram, both TikTok publishing policies and the UK ICO complaint page. | All reached the expected page. Delivery to the support email address was not tested. |
| Rendered navigation | Regression checks inspect links, form methods and assets across 23 customer routes, including Campaign. The audit now resolves HTML fragment targets on the destination document. | The original route test omitted Campaign and skipped fragments. |
| Signed-out navigation | Traced the password sign-in flow with disposable accounts. Verified the destination supplied by the login form and the server redirect after a successful login. | PR 51 restores private page destinations. The local follow-up also restores the exact Studio tour or strategy screen. Five destinations passed the local handler check. |
| Native sign-in | Added email and password sign-in, keyboard submission, inline errors and clearing of credential fields. The UI journey exercises incorrect credentials, correction and restoration after terminating the app using offline fixture transport and the device Keychain. | Verify a signed archive against the deployed server on a physical iPhone before release. Apple sign-in and registration still use system web authentication. |
| Recovery | The iPhone now opens a reset request form and returns directly to sign-in. The email link completes the reset on the web. Existing web clients keep their redirect. | Known and unknown addresses receive the same API receipt. Mail dispatch was mocked. Deliverability and the real link need a disposable mailbox. |
| Composer, Campaign and Schedule | CI exercised short mobile viewports, all four platform selections, long content, attachments, first-use guidance, retries, calendar handling, cancellation and campaign controls. | Simulator and synthetic publishing evidence cannot establish that a real provider accepted or displayed a post. |
| Unavailable connections | Inspected Account and publish-review screens against the server availability flags. | The local follow-up suppresses a connection button when the server explicitly reports the provider unavailable. Drafting stays accessible. |

## Security and privacy

Reviewed password verification, password reset during sign-in, device-session rotation and revocation, Keychain configuration, account-scoped recovery files, error handling, AI-sharing controls and media, export and deletion coverage. Local privacy tests exercised account-scoped export and erasure with synthetic data. Invalid native authentication requests now return a generic validation error without echoing request input. A regression test now observes the verifier actually called by sign-in when a password reset happens concurrently.

The live UK listing names contact information, user content, identifiers, usage data and diagnostics. The detail panel includes name, email, photos or videos, other user content, user ID, interaction and performance data. The checked-in iPhone privacy manifest declares these data types and tracking disabled. The privacy policy describes optional AI processing, sampled frames, assisted deletion and provider retention. These checks cover published disclosures and reviewed implementation. They do not independently certify every production processor or retention setting.

## Evidence

- [Release pull request 51](https://github.com/davidwilson92-cpu/DataMaxxing/pull/51)
- [Backend, browser, infrastructure and recovery validation](https://github.com/davidwilson92-cpu/DataMaxxing/actions/runs/45891933538)
- [iPhone simulator and release compilation](https://github.com/davidwilson92-cpu/DataMaxxing/actions/runs/45891933335)
- Local checks passed for 12 archive, release-scope, credential and privacy cases and 25 JavaScript cases.
- The final local patch passed the release-scope and reverse-application checks. It is outside the GitHub candidate above.

## Release blockers

1. Apply the final local patch to the release branch under review and validate the resulting exact commit.
2. Exercise the signed build with an ordinary disposable account on a physical iPhone. Check sign-in and system Apple sign-in, email recovery delivery, draft save and reopen, deletion confirmation and its status page.
3. Verify advertised live publishing on designated test accounts, including the returned provider receipt and visible media/caption. Confirm cancellation on a disposable schedule.
4. Reconcile the older commercial register against current production evidence. Its 79 entries are historical, including 58 partial, 12 gap and nine unverified assessments. Do not treat their counts as a current vulnerability count. Data retention, broad account isolation and operational ownership need explicit evidence before a full-commercial readiness claim.

## Completed validation on the GitHub candidate

| Check | Result |
| --- | --- |
| SQLite application suite | 831 passed, two skipped |
| PostgreSQL application suite | 832 passed, one skipped |
| Browser and hosting workflows | Passed. Covered mobile composer, campaign controls, asset reuse, synthetic restore, container smoke tests and dependency scans. |
| Native unit tests | 46 passed |
| iPhone UI tests | 30 passed, including invalid password, retry, relaunch, and closing password recovery back to native sign-in |
| Release compilation for iPhone | Passed |
| Follow-up patch applicability | All nine starting file hashes matched the exact GitHub candidate. Five authenticated return destinations passed local handler checks. The patch still requires CI and a signed device build. |
