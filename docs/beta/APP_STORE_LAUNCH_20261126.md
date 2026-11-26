# Zova Social launch record · 26 November 2026

## Distribution

Zova Social 1.0 is publicly available in the UK for iPhone with iOS 18 or later. The UK listing is free. App Store Connect shows Ready for Distribution, automatic release and review notes for build 25. The release archive associates 1.0.0 (25) with fe7f065. The backend health endpoint returned ok and version 5.1.0. That endpoint does not identify the currently deployed Git commit. Other storefronts were not verified.

UK listing: https://apps.apple.com/gb/app/zova-social/id6824416979

## Customer experience checked

The listing opens, shows four screenshot entries, names ZOVA SOCIAL LIMITED and links to the developer site and privacy policy. The configured support URL opened the Zova guide. The signed-in production homepage displayed the free beta terms but no iPhone download link. The existing App Review workspace generated and saved Instagram draft 91. It remained a draft. The brief asked for a Saturday beginners' pottery class. The caption invented a 10AM start, materials included, limited seats and a DM booking route.

The changes on this branch add the verified iPhone download link, rename the guide support section, pass the original new-conversation request to caption generation and explicitly instruct the writer to omit unsupported offer terms. Two isolated planner regressions passed with model and HTTP transport mocked. Syntax checks passed. End-to-end model behaviour and production deployment of the fix remain unverified.

## Before promoting broadly

| Check | Acceptance evidence |
| --- | --- |
| Store install and activation | Install build 25 from the public store on an iPhone. With a fresh ordinary account, verify email, sign in, create a draft, edit, relaunch and reopen it. Check the offer shown without review-account entitlements. |
| Draft accuracy | Repeat sparse real-world briefs after deployment. Record supplied and generated claims. Fail on invented times, prices, scarcity, inclusions or booking routes. Also test that explicitly supplied facts survive edits. |
| Publication | For each channel advertised as publishable, use a designated test social account. Confirm destination and media, approve one post, retain provider receipt and compare to the visible post. Check scheduling and cancellation on a disposable draft. Stop on unknown delivery and reconcile before retrying. |
| Operations | Attach current CI and hosting revision, outstanding commercial-register dispositions, evidence of account isolation, backup restore and support/incident ownership. Exercise account deletion on a disposable test account with approval. |
| Commercial offer | Keep the advertised free access and no-card promise. Verify the ordinary-user journey with charges disabled. Treat paid subscriptions as a separate release. |
| Release checks | Run required application and PostgreSQL checks for the proposed revision. Review the rendered homepage on narrow and desktop widths and verify the install link. Re-run the production drafting test after deployment. |
| First launch day | Review installs, registrations, first drafts, failed sign-ins, failed publishes and support contacts. Assign incidents before widening promotion. Pause promotion if sign-in fails or a confirmed post has uncertain delivery. |

The build 25 release record lists 826 SQLite, 827 PostgreSQL, 46 native unit and 28 native UI tests for the earlier validated runtime. Its 79-section commercial register recorded 58 partial, 12 gaps and nine unverified. Reconcile against production before describing them as fixed or as present-day vulnerabilities.

## Launch announcement ready for the brand account

Zova Social is now on the UK App Store. Start with an idea or photo, turn it into a caption, and edit it in your own voice. Save your draft for later or review it before sharing. Free on iPhone, with no card required.

https://apps.apple.com/gb/app/zova-social/id6824416979
