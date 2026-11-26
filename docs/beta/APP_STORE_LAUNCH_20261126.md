# Zova Social launch record · 26 November 2026

## Distribution

Zova Social 1.0 is publicly available in the UK for iPhone with iOS 18 or later. The UK listing is free. App Store Connect shows Ready for Distribution, automatic release and review notes for build 25. The release archive associates 1.0.0 (25) with fe7f065. The backend health endpoint returned ok and version 5.1.0. That endpoint does not identify the currently deployed Git commit. Other storefronts were not verified.

UK listing: https://apps.apple.com/gb/app/zova-social/id6824416979

## Customer experience checked

The listing opens, shows four screenshot entries, names ZOVA SOCIAL LIMITED and links to the developer site and privacy policy. The configured support URL opened the Zova guide. The signed-in production homepage displayed the free beta terms but no iPhone download link. The existing App Review workspace generated and saved Instagram draft 91. It remained a draft. The brief asked for a Saturday beginners' pottery class. The caption invented a 10AM start, materials included, limited seats and a DM booking route.

## Production verification

PR 50 merged into the build 25 release branch. All eight pull-request checks passed. The final validation run recorded 828 SQLite tests passed and two skipped, and 829 PostgreSQL tests passed and one skipped. The release-scope check covers this change and retains the commercial findings. The seven remote files matched the local reviewed versions. The merge commit has the same tree as the tested head.

Render deployed be189a8df86c482f711643006d140f8975060965 to x-chatgpt-poster, replacing fe7f065. Deployment dep-dc490b2jnfac73btfda0 reported live. The production homepage download link opened the free UK listing. The privacy notice was updated to cover App Store distribution. The public terms, refunds and deletion instructions loaded during the release check.

The original fictional pottery brief generated only a Saturday beginners' class invitation in production draft 92. It survived a page reload. A follow-up supplied 11am, £28 and booking by email, and all three appeared in the revised caption. No social posts were sent.

Apple's pricing and availability screen showed Public distribution, United Kingdom Available and one available storefront. The UK web App Store search for “Zova Social” returned 12 other apps. Use the direct UK link in launch communications. Physical-device install, ordinary-account activation and social delivery still need evidence.

GitHub https://github.com/davidwilson92-cpu/DataMaxxing/pull/50

Validation https://github.com/davidwilson92-cpu/DataMaxxing/actions/runs/45887239464

Deployment https://dashboard.render.com/web/srv-d9rqg6navr4c739thoeg/deploys/dep-dc490b2jnfac73btfda0

## Before promoting broadly

| Check | Acceptance evidence |
| --- | --- |
| Store install and activation | Install build 25 from the public store on an iPhone. With a fresh ordinary account, verify email, sign in, create a draft, edit, relaunch and reopen it. Check the offer shown without review-account entitlements. |
| Draft accuracy | Repeat sparse real-world briefs after deployment. Record supplied and generated claims. Fail on invented times, prices, scarcity, inclusions or booking routes. Also test that explicitly supplied facts survive edits. |
| Publication | For each channel advertised as publishable, use a designated test social account. Confirm destination and media, approve one post, retain provider receipt and compare to the visible post. Check scheduling and cancellation on a disposable draft. Stop on unknown delivery and reconcile before retrying. |
| Operations | Attach current CI and hosting revision, outstanding commercial-register dispositions, evidence of account isolation, backup restore and support/incident ownership. Exercise account deletion on a disposable test account with approval. |
| Commercial offer | Keep the advertised free access and no-card promise. Verify the ordinary-user journey with charges disabled. Treat paid subscriptions as a separate release. |
| Mobile layout | Confirm the download link on the physical iPhone. The production desktop link reached the correct listing. |
| First launch day | Review installs, registrations, first drafts, failed sign-ins, failed publishes and support contacts. Assign incidents before widening promotion. Pause promotion if sign-in fails or a confirmed post has uncertain delivery. |

The build 25 release record lists 826 SQLite, 827 PostgreSQL, 46 native unit and 28 native UI tests for the earlier validated runtime. Its 79-section commercial register recorded 58 partial, 12 gaps and nine unverified. Reconcile against production before describing them as fixed or as present-day vulnerabilities.

## Launch announcement ready for the brand account

Zova Social is now on the UK App Store. Start with an idea or photo, turn it into a caption, and edit it in your own voice. Save your draft for later or review it before sharing. Free on iPhone, with no card required.

https://apps.apple.com/gb/app/zova-social/id6824416979
