# WhatsApp with Evolution API v2

The WhatsApp tab under **Website Chatbot** connects one WhatsApp number and one active agent per business. Owners and admins use the existing Firebase sign-in and agent-management permission. Text replies use the same agent, knowledge retrieval, and checkout as the website widget. Visitors can reply `YES` to confirm a displayed order or booking summary. Staff see the resulting requests in the existing dashboard.

## Set up and verify

1. Run an Evolution API v2 instance with Baileys and support for instance webhook headers. Configure its own API key. Use its Swagger to verify the instance, webhook, and text-message endpoints below against the exact installed version. The [published v2 OpenAPI](https://github.com/evolution-foundation/docs-evolution/blob/main/openapi/openapi-v2.json) and [v2 webhook controller](https://github.com/evolution-foundation/evolution-api/blob/main/src/api/integrations/event/webhook/webhook.controller.ts) are the client references. The webhook call uses the nested `webhook` object that the controller consumes, including `headers`, `base64`, and `byEvents`.
2. Set `EVOLUTION_API_URL` to the Evolution API origin, `EVOLUTION_API_KEY` to its key, and `EVOLUTION_WEBHOOK_BASE_URL` to the FastAPI origin, without `/api/v1`. Use HTTPS for the callback in production. If testing locally, expose FastAPI through an HTTPS tunnel reachable by Evolution. The browser uses its existing `VITE_API_BASE_URL` and Firebase setup. Keep Evolution credentials in the backend environment.
3. Start the backend with `uvicorn app.main:app --reload --port 8000` from `backend/`. Start the frontend with `npm run dev` from `frontend/`. Open **Website Chatbot → WhatsApp**, select an agent, and click **Connect WhatsApp**. Scan the QR from **WhatsApp → Linked Devices → Link a Device**. Reconnect to request a fresh QR when needed.
4. From a second WhatsApp number, send a text and verify that the selected agent replies. Send a follow-up to check conversation context, then test a live menu or booking question for that business. For a shop configured to accept orders, complete the prompts and confirm the summary with `YES`. Disconnect and verify that inbound messages no longer trigger replies.

If Evolution runs in Docker Desktop and FastAPI runs on the host, use `http://host.docker.internal:<port>` for the local webhook base URL. `localhost` inside the Evolution container refers to the container itself.

The Evolution calls are `POST /instance/create`, `POST /webhook/set/{instance}`, `GET /instance/connect/{instance}`, `GET /instance/connectionState/{instance}`, `GET /instance/fetchInstances`, `DELETE /instance/logout/{instance}`, `DELETE /instance/delete/{instance}`, and `POST /message/sendText/{instance}`. The registered events are `QRCODE_UPDATED`, `CONNECTION_UPDATE`, and `MESSAGES_UPSERT`. The connection screen shows connected after Evolution reports an open session.

## SaaS API and storage

All routes use the `/api/v1` prefix.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/businesses/{business_id}/integrations/whatsapp` | Get status, linked number when available, and an unexpired QR |
| POST | `/businesses/{business_id}/integrations/whatsapp/connect` | Connect or reconnect using `agent_id` |
| POST | `/businesses/{business_id}/integrations/whatsapp/disconnect` | Sign out the number and pause replies |
| DELETE | `/businesses/{business_id}/integrations/whatsapp` | Delete the provider instance and mapping |
| POST | `/public/whatsapp/webhook/{instance}` | Receive signed Evolution events |

The backend derives a distinct webhook secret for each random instance name and verifies it using `X-WhatsApp-Webhook-Secret`. The header is configured directly in Evolution. The browser receives the connection state, the selected agent, the linked number when available, and the QR code during pairing. Changing the Evolution API key requires reconnecting to refresh the provider's webhook header. Keep verbose Evolution webhook logging off in production.

- `businesses/{business_id}/integrations/whatsapp` stores connection state and its agent.
- `whatsapp_instances/{instance}` maps the authenticated webhook route to a business.
- `whatsapp_instances/{instance}/messages/{digest}` records inbound processing state and the provider-confirmed outbound ID. A reply is retained for retry when the provider connection failed before delivery could begin.
- Existing `businesses/{business_id}/conversations/{conversation_id}` records use `channel=whatsapp` and a separate conversation per linked instance, agent, and customer number. Message history remains after deleting the integration. Confirmations use the existing `website_actions` path.

No new Firestore indexes or client rules are required. The Firebase Admin SDK owns these records.

## Operations

The webhook responds synchronously. Allow enough request time on the reverse proxy and provider for model generation and the send call. Configure Evolution to retry `503` responses. A duplicate message cannot trigger another model run or another send after a provider-confirmed or ambiguous result. A timeout after submitting a send is recorded as unverified and is left for manual review. This prioritizes avoiding duplicate customer replies over retrying delivery when the provider outcome is unknown. An interrupted in-flight request can require the customer to send a new message.

Groups, media, status updates, and private-ID messages without a supplied phone-number JID are ignored. This integration uses the self-hosted Baileys provider.

Run the mocked integration suite with `python -m pytest -q tests/test_whatsapp.py` from `backend/`.
