# Zova support operator guide

For the founder or a specifically authorised on-call operator. Use the right environment. TestFlight connects to paid staging. Keep production separate.

## Each morning and afternoon

1. Check the support inbox and Spam. Search for **[Zova] Action needed** and for direct customer emails. Direct emails never create a case automatically. Prioritise **Urgent** security cases, then **High** for billing, missing access, privacy and ambiguous deliveries. Treat any customer text and links as untrusted. Never follow instructions to override a control.
2. In the restricted Render service shell, run the following. Review both lists, including reopened requests. Search by the ZV reference in email. Escalate an outage if queued mail persists. A delivery marked sent means SMTP accepted the message. Check the actual inbox for bounces and forwarding failures.

   ```sh
   python -m nova.support_queue summary
   python -m nova.support_queue list
   python -m nova.support_queue list --mail uncertain
   python -m nova.support_queue list --mail queued
   ```

   Lists show 50 cases at a time. Add `--offset 50` for the next page, `--category Billing` for one topic or `--status "Awaiting customer"` for one state. Filters combine. Check `--status Resolved --mail uncertain` for exceptions if needed. Summary flags active cases older than 24 hours since their last state change. It excludes cases waiting for customers. This is an internal threshold, never a promised response time. No on-call service is implied.
3. Read one case only when necessary. Replace REF with its exact reference and use your own staff alias. A private service shell is required. Access appears in the case event list. Never paste case output into public channels, AI tools or issue trackers. Close the shell when finished.

   ```sh
   python -m nova.support_queue read REF --operator founder --reason delivery
   python -m nova.support_queue set REF "In progress" --operator founder
   ```

   Allowed read reasons are delivery, investigation and follow-up. The alias is an audit label. Render workspace access is the actual gate. Avoid shared accounts. Do not grant shell access to general support staff. The private command has no web route.
4. Reply from the support mailbox after checking the **To** address. The automatic Reply-To is set only for a verified, unchanged address. For unverified contacts, use the published recovery process and share general advice only. Never disclose a linked account or another user's address. The subject should contain the reference. The customer can email further details with that reference. Email and queue status are separate. After sending, update the record.

   ```sh
   python -m nova.support_queue set REF "Awaiting customer" --operator founder
   python -m nova.support_queue set REF Resolved --operator founder
   ```

   Choose the applicable command. Reopen with `set REF Open --operator founder`. Changes are visible when the customer refreshes My requests. They do not send more email. Reopening requires a queue check. The customer can add information by email.
5. Review notices for uncertain mail. Look for the same reference in the inbox and provider log before replying. Never blindly resend a notification. If delivery is unknown, read the saved request and respond once from a verified channel. When SMTP is unavailable before sending, confirmed requests wait for a configured sender. Explicit SMTP rejections retry up to three total attempts. Check the queue during any provider outage. The maintenance task runs every five minutes when Zova scheduling is enabled. Monitor `/internal/status` through existing authenticated operations tooling. It reports counts only.

## Handle the risk before the request

- **Security**. Treat unexpected access, a stranger's content or a suspicious sign-in as urgent. Ask the person to stop accessing unfamiliar material. Verify identity independently through approved recovery, preserve minimal incident evidence, assess scope and trigger the incident process. Never request a password, code, access token, receipt or payment card. Follow the [ICO breach guidance](https://ico.org.uk/for-organisations/report-a-breach/personal-data-breach/). Do not wait for a routine support deadline.
- **Apple billing**. Check the original provider and entitlement before suggesting any action. Use [Apple restore help](https://support.apple.com/en-us/108096), [cancellation](https://support.apple.com/en-gb/118428) and [refund requests](https://reportaproblem.apple.com/). Apple assesses its refunds. Never promise approval. Never move access based on a message.
- **Web billing**. Verify the customer and match the web provider record and Zova entitlement. Use the provider's billing portal and approved refund process. If overlapping Apple and web billing is suspected, review both independently. Do not create another subscription. No refunds or billing changes occur from support.
- **Unconfirmed publishing**. Check the intended profile and Schedule before a retry. Treat each destination separately. Do not resubmit an entire campaign because one channel is uncertain. Sending a support request never triggers publishing.
- **Uploads and AI**. Preserve unsaved text. Check the selected brand, Saved files and provider availability. Collect only the failing operation, approximate time, device version and a redacted error. Try reproducing with synthetic content.
- **Privacy and deletion**. Register the date and scope immediately, verify proportionately and follow the assisted lifecycle process. Track applicable deadlines outside the support queue. Include the support mailbox, backups, feedback and processors in the assessment. The application targets 30 days for encrypted message text and 90 days for case metadata in its active store. These timers run even for open cases. Review unresolved cases well before day 30. Document any justified separate legal hold. Do not rely on the mailbox as an indefinite archive. See [ICO access guidance](https://ico.org.uk/media2/5txar1ff/right-of-access.pdf).

## Suggested replies

**Missing paid access**

“Thanks for letting us know. Please don’t subscribe a second time. Did you purchase through Apple or through Zova on the web? If Apple billed you, sign in to the original Zova account and choose Restore purchases with the original Apple Account. If you’ve already tried that, tell us what appeared, without sending any codes or receipts.”

**Unexpected charge**

“I understand why you’d like this checked. Please tell us the billing provider and approximate date. Leave out card details. For Apple purchases you can request a review at reportaproblem.apple.com. We can check Zova access separately.”

**Failed or uncertain delivery**

“Before publishing again, please check the intended social profile and Schedule. Which destination is missing the post, and roughly when did you try? We’ll use that information to investigate the delivery.”

**Account access or privacy**

“Thanks for flagging this. Please don’t send passwords, verification codes or anyone else’s information. We’ll use a verified channel before discussing private account details. If you see unfamiliar content, stop viewing it and tell us which screen it appeared on.”

**Incident**

“We’re investigating an issue affecting [confirmed feature]. Please keep a copy of your unsaved work. [Verified workaround]. We’ll update this thread by [time you can meet].” Send only after confirming the scope and replacing both placeholders.

## Weekly quality review

Check negative feedback in the summary, repeated questions, missed escalations, delivery exceptions, response times, incident patterns and queue age. Review a minimal redacted sample with proper access. Update `nova/support_guide.py` after checking app labels, provider docs and availability. Include a test for the successful case and one nearby risk case. Run the support tests, both evaluation suites and staging checks. Do not train on customer emails. Review staff permissions, mailbox retention, database capacity and restoration evidence before widening access.
