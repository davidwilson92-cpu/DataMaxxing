# Billing UX audit remediation — 11 December 2026

Follow-up to the final build40 synthetic audit. The owner requested all five findings fixed. Server/web changes only; no native binary, schema, credential, production flag or public release change.

- F1: Web shows the verified scheduled Apple product and effective renewal date separately from current access. Renewal-off removes the future plan. No early entitlement changes.
- F2: One Apple management link, provider-specific footer, accurate comparison heading and no obsolete assisted-change instructions. Apple customers see feature comparisons with Apple-confirmed prices instead of Stripe catalogue prices.
- F3: Unresolved Apple purchase intents show pending/Restore guidance and suppress web checkout. Viewing the page never clears the intent. Existing active Stripe management remains available.
- F4: Grace and billing retry show Apple payment-update guidance and truthful access dates. Grace access and expired/revoked restrictions remain unchanged.
- F5: Non-retryable verification failures return400 with Restore/support guidance. Retryable verification, App Store API failures and transport failures return503. Transactions roll back; existing access, ownership and pending intent remain intact. Internal receipts/tokens/errors are not returned to users.

Regression coverage: `tests/test_billing_ux.py` covers ordinary Sandbox/Production customers, scheduled changes/cancellation, pending duplicate protection, grace/retry, signature/environment/app identity rejection and provider outages. Full application/PostgreSQL checks and fresh corrected persona/rendered-UX evidence are required before paid staging deployment. Earlier exact native build40 evidence remains applicable to unchanged iOS sources, not proof of live physical billing.

The prior audit and its original failing evidence remain outside the repository in `../persona-audit-20261211`. Fixed-candidate evidence is separate in `../billing-fix-review-20261211`. All79 commercial findings retain their prior status. Physical Apple plan-change/recovery acceptance, App Review and explicit public-release approval remain outstanding. Production charging/enforcement remains disabled.
