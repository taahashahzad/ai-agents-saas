# Agentify billing sandbox

Polar defaults to sandbox. Leave POLAR_MODE unset or set it to sandbox for testing. Sandbox and live use separate tokens, signing secrets, product IDs, checkout records and usage. APP_ENV does not select the payment environment.

## First test

1. Use a separate test Firebase account with a verified email. Create a [Polar sandbox](https://sandbox.polar.sh/) organization. Use a separate test organization for this application.
2. Create one fixed recurring product for each combination you want to test. Start with Starter monthly USD at $15. Use a single recurring interval and one full price per product, without trials. Free stays inside Agentify. Copy the product ID, not the price ID. To test a coupon, create a discount with a code in the same sandbox organization and include the selected product. Resume an older checkout from Billing to enable the code field.
3. Create a sandbox organization token with access to create and read checkouts, read customer state and create customer sessions. Keep it server-side.
4. Configure a JSON webhook for `customer.state_changed` at the backend path `/api/v1/billing/webhook`. For local testing forward that path only from a reachable HTTPS endpoint or use the Polar CLI webhook listener. Use the new Standard Webhooks signing scheme and its matching secret. [Polar webhook delivery guide](https://polar.sh/docs/integrate/webhooks/delivery)
5. Set these keys in the local ignored `backend/.env` and restart FastAPI. The origin is the frontend origin without a path. Replace placeholders locally and never share tokens in chat.

```dotenv
POLAR_SANDBOX_TOKEN=replace_with_sandbox_organization_token
POLAR_SANDBOX_WEBHOOK_SECRET=whsec_replace_with_signing_secret
POLAR_SANDBOX_ORIGIN=http://localhost:5173
POLAR_SANDBOX_PRODUCTS='{"starter_month_usd":"replace_with_sandbox_product_id"}'
```

6. Sign in, open **Billing and usage**, select USD and Monthly, then choose **Test checkout**. Use Polar's sandbox payment details. The return page fetches customer state. Refresh if processing is still in progress. Open the customer portal to check invoices and test cancellation. Confirm the cancellation date and subsequent return to Free. A second checkout for the same account should resume an open session or be refused while a subscription is active.

## Product mapping

Each JSON key uses the pattern `plan_interval_currency`. Add more keys to the same JSON object. Product IDs must be distinct. Missing keys disable those checkout choices. Confirm the desired fixed currency and amount are available for the organization in Polar before enabling that choice. A currency selector alone does not establish eligibility for regional pricing.

| Plan | month_usd | year_usd | month_pkr | year_pkr |
|---|---:|---:|---:|---:|
| starter | 15 | 150 | 2999 | 29990 |
| pro | 39 | 390 | 7999 | 79990 |
| business | 99 | 990 | 19999 | 199990 |

For example, `pro_year_pkr` maps to the product for Rs. 79,990 annually. Amounts in the comparison table are whole currency units. The server validates checkout responses in minor units. Check that your organization supports PKR product creation and settlement before offering this option. Never substitute a USD product for a PKR key.

## Data and boundaries

The verified Firebase UID is the external customer ID. Billing is per owner, independent of the currently selected business. Usage counts active owned businesses, their agents and website deployments, and distinct team members including the owner. The frontend pricing snapshot is checked against the backend catalog by the billing tests.

Firestore collections `polar_sandbox_accounts` and `polar_sandbox_checkouts` are server-only. Deny direct client reads and writes. Signed events trigger a fresh read from Polar. Repeated or stale deliveries do not increment usage or grant extra credits. Open checkout IDs are reserved per owner until expiry. Portal tokens and hosted checkout URLs are not persisted.

## Limits and upgrades

- The billing page and admin Overview use the backend's active environment. Sandbox metering starts automatically with a configured token, webhook secret and origin. Set BILLING_METER_USAGE=true to test usage without Polar. To test enforcement set BILLING_ENFORCE_LIMITS=true on a test backend. Leave it false to observe usage without blocking requests. Live mode always enforces.
- Monthly AI replies and voice minutes reset at 00:00 UTC on the first day of each calendar month, including annual subscriptions. Usage belongs to the business owner and stays with the same month through plan changes. Reservations expire after 15 minutes if a process stops. The playground counts. Website replies count at successful persistence, WhatsApp at provider acceptance, and voice at successful transcription. Data is stored in the months subcollection of each account.
- Creation limits cover active owned businesses, agents, saved website deployments, distinct members including the owner, uploaded document bytes and WhatsApp integration records. Disconnected integrations occupy a slot until deleted. A downgrade keeps records and blocks additions beyond capacity. Free accounts cannot use WhatsApp replies, voice minutes or new booking tools when enforcement is active.
- In Polar's customer portal enable subscription plan changes and cancellation. Configure available products and proration for the organization. Test the charge preview, upgrade, scheduled downgrade, cancellation, and renewal. The app follows active customer state from signed customer.state_changed events and refreshes on opening Billing. Use Refresh status after returning from the portal.
- Platform admins see current active and canceling subscriptions, counts by plan and estimated list-price MRR and ARR for each currency separately. This snapshot excludes subscriptions set to cancel from recurring totals. It is independent of the telemetry date filter and does not report cash receipts.

## Production checklist

1. Use separate production and staging backends. Restrict all polar_live_* and polar_sandbox_* Firestore documents and their subcollections to the backend. Use a dedicated Polar organization for Agentify so unrelated subscriptions cannot block reconciliation.
2. Configure a live organization token and live product mapping with the same key pattern as sandbox. Use only prices you intend to offer. Any configured currency is selectable by all buyers. If PKR is region-restricted, leave those products unavailable until eligibility checks are in place, including in the portal.
3. Set POLAR_LIVE_TOKEN, POLAR_LIVE_PRODUCTS, POLAR_LIVE_ORIGIN (the HTTPS frontend origin) and POLAR_LIVE_WEBHOOK_SECRET on the server. Use the live endpoint's Standard Webhooks secret. Subscribe to customer.state_changed at https://YOUR_BACKEND/api/v1/billing/webhook. Avoid sharing credentials between services or environments.
4. Verify checkout, delivery, plan changes, cancellation and limits in sandbox first. Review all existing accounts because live enforcement treats owners without a synced live subscription as Free. Sandbox data does not migrate.
5. Only when ready to take real payments, set POLAR_MODE=live and restart all backend workers together. Keep the frontend and backend releases in sync. Live checkout can move real money. Check webhook deliveries and subscription status. Switching back to sandbox does not cancel any real subscriptions or stop renewals.

Additional credit purchases, invoice-level financial reconciliation, regional price eligibility and automated refund follow-up remain separate work.
