# Paid subscription release

The internal TestFlight workflow uses the dedicated Zova paid staging hostname. Its backend must serve the new native configuration and account routes before a build is uploaded. Use an isolated database for sandbox purchases. The existing public version has a manual release setting. Production also needs the explicitly isolated App Review sandbox accounts and verified notification routing described in [PURCHASE_REPAIRS_20261209.md](PURCHASE_REPAIRS_20261209.md); a Production-only verifier cannot handle Apple's review purchases.

## Server and storefront configuration

| Setting | Internal validation | Paid launch |
|---|---|---|
| Apple server environment | `APPLE_BILLING_ENVIRONMENT=Sandbox` | `APPLE_BILLING_ENVIRONMENT=Production` |
| Apple verification | Mount Apple root certificates as DER `.cer` files in `APPLE_ROOT_CERT_DIR`. Mount the In-App Purchase private key in `APPLE_BILLING_KEY_PATH` and configure `APPLE_BILLING_ISSUER_ID` and `APPLE_BILLING_KEY_ID` through hosting secrets. | Use the production deployment's secret mounts. Set both App Store Server Notifications V2 URLs to the corresponding environment's `/apple/subscription-notifications` endpoint. |
| Stripe | Use test-mode prices, credentials, portal and webhook signing secret. | Use the corresponding live values, `STRIPE_MODE=live` and `STRIPE_LIVE_CHECKOUT_ENABLED=true`. The signed endpoint is `/billing/webhook`. Enable plan changes in the customer portal. |
| Access | Set `REQUIRE_SUBSCRIPTION=true` and `PLAN_LIMITS_ENABLED=true`. Enable native sessions on the test backend. | Apply the same access rules after verifying paid customers and the production catalogue. |
| Reminder delivery | Exercise verification, cancellation suppression and duplicate delivery with a test mailbox. | Provide the existing SMTP configuration and run the scheduler. Check claimed or delivery-uncertain reminders before retrying mail manually. |

Set `STRIPE_{BASIC,PREMIUM}_{ANNUAL,MONTHLY}_PRICE_ID` for GBP. Set the matching `_USD_PRICE_ID` values for US accounts. Keep previous price IDs mapped during migration. Existing verified legacy Creator subscriptions default to Basic access.

All four Apple products belong in one group. Confirm UK and US availability, localizations, one-week introductory offers, pricing and review information. Rank Premium above Basic with both billing intervals at the same level within each tier.

## Device acceptance

1. Check the sandbox `/api/v1/native-config` reports native sessions, native billing, sandbox billing and subscription enforcement enabled. Use the Codemagic `paid-testflight` workflow with the existing signing integration. Record its build number and assign it to the internal testers in App Store Connect.
2. Open the signed build on an iPhone with an unsubscribed Zova account. The chooser must appear before Studio, with Basic Annual and Premium Annual visible and Monthly one tap away. Check the Apple sheet against the storefront price and trial eligibility.
3. Complete a sandbox trial. Verify account ownership, access from a second session, restore, trial conversion, Basic-to-Premium upgrade, cancellation, expiry and refund. Try a second Zova account on the same phone and verify it cannot claim the first account's purchase. Check a verified Stripe subscriber skips the chooser.
4. Confirm a verified customer receives the reminder before their trial ends, with the plan, renewal terms and management link. Verify a cancelled trial uses the end-of-access message. Check saved drafts remain available after resubscription and expired accounts cannot publish a scheduled post.
5. Build a separate App Store candidate against the production service. Keep manual release selected, attach the subscriptions for review and verify their actual approval status before making the version public. An internal-only TestFlight archive is for device validation.
