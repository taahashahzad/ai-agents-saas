# Agentify billing sandbox

Only Polar sandbox is wired. No production payment URL or live credential fallback is configured. The existing application stays usable without credentials. Plan comparisons reflect proposed limits. Sandbox transactions never enable or revoke production features.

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

Before any live rollout, test paid checkout and cancellation end to end, validate regional eligibility, confirm webhook delivery, add payment failure and refund handling, enforce entitlements and monthly metering, and review access rules. Add-ons, usage alerts and revenue reports remain outside this first sandbox integration.
