# Knowledge Base and RAG API Contract

All routes below are under `/api/v1` and require a Firebase ID token in the
`Authorization: Bearer <token>` header. The server derives the business context
and permissions from the verified token and membership; clients must not send a
trusted `business_id` in a request body.

## Business Knowledge Base

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/businesses/{business_id}/documents` | Knowledge viewer | List documents |
| POST | `/businesses/{business_id}/documents` | Knowledge manager | Upload multipart field `file`; text is extracted and indexed if RAG is configured |
| GET | `/businesses/{business_id}/documents/{document_id}` | Knowledge viewer | Get document and extraction/indexing status |
| GET | `/businesses/{business_id}/documents/{document_id}/download` | Knowledge viewer | Download original file |
| POST | `/businesses/{business_id}/documents/{document_id}/retry` | Knowledge manager | Retry extraction; automatically reindexes on success when RAG is configured |
| POST | `/businesses/{business_id}/documents/{document_id}/index` | Knowledge manager | Index or retry indexing an extracted document |
| POST | `/businesses/{business_id}/documents/{document_id}/reindex` | Knowledge manager | Rebuild vectors from the current extracted text |
| GET | `/businesses/{business_id}/documents/{document_id}/index-status` | Knowledge viewer | Read extraction and indexing status |
| DELETE | `/businesses/{business_id}/documents/{document_id}` | Knowledge manager | Delete document, extracted text, and vectors |
| GET | `/businesses/{business_id}/knowledge` | Knowledge viewer | List structured knowledge entries |
| POST | `/businesses/{business_id}/knowledge` | Knowledge manager | Create entry; automatically indexes when RAG is configured |
| PATCH | `/businesses/{business_id}/knowledge/{entry_id}` | Knowledge manager | Update entry and synchronize its vectors |
| POST | `/businesses/{business_id}/knowledge/{entry_id}/index` | Knowledge manager | Index or retry indexing an entry |
| DELETE | `/businesses/{business_id}/knowledge/{entry_id}` | Knowledge manager | Delete entry and its vectors |

Document extraction status (`status`) and RAG indexing status
(`indexing_status`) are independent. Indexing status is `pending`, `processing`,
`indexed`, or `failed`. A processed document's response also includes
`indexed_chunk_count`, `indexed_at`, `indexing_error`, and `embedding_model`.
Structured entries expose equivalent indexing fields. Storage paths and vector
database credentials are never returned.

## RAG query

`POST /businesses/{business_id}/rag/query` requires the knowledge-view
permission. The owner/admin/member membership check is the authorization
boundary; the backend applies the verified business ID as a mandatory Qdrant
filter before returning passages.

Request:

```json
{
  "question": "What time does the restaurant open?",
  "top_k": 5
}
```

`question` is required (2-4000 characters); `top_k` is optional (1-20).

Response:

```json
{
  "answer": "The restaurant opens at 9 AM.",
  "sufficient_context": true,
  "sources": [
    {
      "source_type": "document",
      "business_id": "verified-business-id",
      "chunk_id": "document:document-id:0",
      "chunk_index": 0,
      "excerpt": "Opening hours: 9 AM to 6 PM.",
      "score": 0.83,
      "document_id": "document-id",
      "knowledge_entry_id": null,
      "document_name": "hours.txt",
      "title": null,
      "page_number": null
    }
  ]
}
```

When no passages meet the configured score threshold, the response has an empty
`sources` list, `sufficient_context: false`, and a no-information answer.
Retrieved passages are treated as untrusted reference data, not instructions.

## Configuration and deployment

Set these variables on the backend only; do not expose them to the browser:

| Variable | Default | Notes |
|---|---|---|
| `OPENAI_API_KEY` | unset | Required to enable RAG |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | Supports `text-embedding-3-small` or `text-embedding-3-large`; vectors use 1536 dimensions |
| `OPENAI_CHAT_MODEL` | `gpt-4o-mini` | Chat completion model |
| `QDRANT_URL` | unset | Required to enable RAG |
| `QDRANT_API_KEY` | unset | Optional for local Qdrant; use a key for hosted Qdrant |
| `QDRANT_COLLECTION` | `business_knowledge` | Shared collection; payload indexes are created by the service |
| `RAG_CHUNK_SIZE` | `1000` | Character chunk size |
| `RAG_CHUNK_OVERLAP` | `150` | Must be smaller than chunk size |
| `RAG_TOP_K` | `5` | Default number of retrieved chunks (1-20) |
| `RAG_MIN_SCORE` | `0.2` | Cosine-score cutoff (0-1) |

Create a Qdrant collection only if needed; the application creates it on first
use with 1536-dimensional cosine vectors. All app-managed points include
business/source identifiers and the API's search filters by business before
context reaches the language model. If the RAG credentials are absent, Phase 3
document and knowledge operations continue to work; indexing remains pending
and query/index endpoints return `503 rag_not_configured`.

The UI's **RAG Playground** uses the active business ID, displays the answer
with its retrieved excerpts, and clears its state when the active business
changes.

## Agents and conversations

Every route in this section requires Firebase authentication and the business
`agents:manage` permission (currently business owners and admins). A business
member without that permission receives `403`. The `business_id` in a URL is
only a lookup scope: backend authorization uses the caller's verified
membership. Agent and conversation IDs from another business return `404`.

Agents are stored at
`businesses/{business_id}/agents/{agent_id}`. Conversations are stored at
`businesses/{business_id}/conversations/{conversation_id}`, with messages in
the conversation's `messages` subcollection. Deleting an agent also deletes
its conversations and messages.

| Method | Path | Purpose |
|---|---|---|
| POST | `/businesses/{business_id}/agents` | Create an active agent |
| GET | `/businesses/{business_id}/agents` | List this business's agents |
| GET | `/businesses/{business_id}/agents/{agent_id}` | Get an agent configuration |
| PATCH | `/businesses/{business_id}/agents/{agent_id}` | Update configuration |
| PATCH | `/businesses/{business_id}/agents/{agent_id}/status` | Activate or deactivate |
| DELETE | `/businesses/{business_id}/agents/{agent_id}` | Delete agent, conversations/messages, and linked website deployments |
| POST | `/businesses/{business_id}/agents/{agent_id}/chat` | Test an active agent and persist a chat turn |
| GET | `/businesses/{business_id}/agents/{agent_id}/conversations` | List recent conversations for that agent |
| GET | `/businesses/{business_id}/conversations/{conversation_id}` | Get a conversation and up to 100 recent messages |
| DELETE | `/businesses/{business_id}/conversations/{conversation_id}` | Delete that conversation and its messages |

### Create agent

Request:

```json
{
  "name": "Restaurant Assistant",
  "description": "Answers questions about the restaurant.",
  "agent_type": "Restaurant Assistant",
  "instructions": "Answer politely using the restaurant's knowledge base.",
  "personality": "Friendly",
  "greeting": "Hello! How can I help?",
  "language": "English",
  "model": "default",
  "temperature": 0.2,
  "response_length": "standard",
  "knowledge_scope": "selected",
  "knowledge_sources": [
    { "source_type": "document", "source_id": "document-id" },
    { "source_type": "knowledge", "source_id": "entry-id" }
  ]
}
```

`name` (1-100 chars), `agent_type` (1-80), and `instructions` (1-6000) are
required. `description` is at most 1000 chars, `personality` 1-80,
`greeting` at most 1000, and `language` 2-60. Temperature is 0-1;
`response_length` is `short`, `standard`, or `long`. The client may send
`model: "default"` or the currently configured backend chat model only. The
backend chooses the model from `OPENAI_CHAT_MODEL`, never from an arbitrary
client-supplied identifier. Agent type is a label, not a separate runtime.
`knowledge_scope` defaults to `all` for existing behavior, or can be `selected`
to restrict retrieval to the listed `{source_type, source_id}` pairs. Source
types are `document` and `knowledge`; selected sources must exist in the same
business, and a selected scope requires at least one source.

Response is `201 AgentOut`:

```json
{
  "agent_id": "generated-id",
  "business_id": "business-id",
  "name": "Restaurant Assistant",
  "description": "Answers questions about the restaurant.",
  "agent_type": "Restaurant Assistant",
  "instructions": "Answer politely using the restaurant's knowledge base.",
  "personality": "Friendly",
  "greeting": "Hello! How can I help?",
  "language": "English",
  "model": "gpt-4o-mini",
  "temperature": 0.2,
  "response_length": "standard",
  "knowledge_scope": "selected",
  "knowledge_sources": [
    { "source_type": "document", "source_id": "document-id" }
  ],
  "status": "active",
  "created_by": "verified-firebase-uid",
  "created_at": "2026-01-01T00:00:00Z",
  "updated_at": "2026-01-01T00:00:00Z"
}
```

PATCH configuration accepts a non-empty subset of the create fields. Status is
changed separately with `{"status":"active"}` or `{"status":"inactive"}`.
Inactive agents cannot be chatted with until activated.

### Chat and conversation responses

Send a message; omit `conversation_id` to start a new conversation:

```json
{
  "message": "What time do you open?",
  "conversation_id": "existing-conversation-id"
}
```

`message` is 1-4000 characters. The business scope is resolved from the
verified agent record, not from message input. The backend runs a linear
LangGraph flow: validate agent → call the registered business-knowledge
search tool → generate a grounded answer → validate and persist the turn.
History sent to the model is capped at eight messages; history retrieval
returns at most 100 recent messages. Only the fixed read-only knowledge search
tool is registered—there is no arbitrary code, shell, database, or HTTP tool.

`200 AgentChatOut`:

```json
{
  "conversation_id": "generated-or-existing-id",
  "user_message": {
    "message_id": "generated-message-id",
    "conversation_id": "generated-or-existing-id",
    "role": "user",
    "content": "What time do you open?",
    "sources": [],
    "created_at": "2026-01-01T00:00:00Z"
  },
  "assistant_message": {
    "message_id": "generated-message-id",
    "conversation_id": "generated-or-existing-id",
    "role": "assistant",
    "content": "We open at 9 AM.",
    "sources": [],
    "created_at": "2026-01-01T00:00:00.000001Z"
  }
}
```

`GET .../agents/{agent_id}/conversations` returns an array of
`ConversationOut` (up to 100, newest first), with `conversation_id`,
`business_id`, `agent_id`, `status`, timestamps, and a short last-message
preview. `GET .../conversations/{conversation_id}` returns
`{"conversation": ConversationOut, "messages": ConversationMessageOut[]}`.
Message sources use the same `RagSource` shape as the RAG query endpoint.
Delete operations return `204`.

Other relevant errors: `404 agent_not_found` / `conversation_not_found`,
`409 agent_inactive` / `business_archived`, `422 unsupported_agent_model` or
validation errors, and `503 agent_runtime_unavailable` for provider failures.

## Website deployments and public widget

Deployment management routes require Firebase authentication and
`agents:manage` permission. Their records are stored in the top-level
`website_deployments/{deployment_id}` collection and include the owning
`business_id`. A deployment can only attach to an agent in that same business.
Archived businesses cannot mutate deployments.

| Method | Path | Purpose |
|---|---|---|
| POST | `/businesses/{business_id}/website-deployments` | Create deployment |
| GET | `/businesses/{business_id}/website-deployments` | List deployments |
| GET | `/businesses/{business_id}/website-deployments/{deployment_id}` | Get deployment |
| PATCH | `/businesses/{business_id}/website-deployments/{deployment_id}` | Update settings |
| PATCH | `/businesses/{business_id}/website-deployments/{deployment_id}/status` | Activate/deactivate |
| DELETE | `/businesses/{business_id}/website-deployments/{deployment_id}` | Delete deployment |
| GET, PUT | `/businesses/{business_id}/website-deployments/operations/restaurant` | Read or replace the restaurant's tool settings |
| GET, PUT | `/businesses/{business_id}/website-deployments/operations/clinic` | Read or replace the clinic's doctor schedules |
| GET | `/businesses/{business_id}/website-deployments/operations/clinic/doctors/{doctor_id}/schedule` | Read the doctor's seven local dates and appointment statuses |
| PATCH | `/businesses/{business_id}/website-deployments/operations/clinic/doctors/{doctor_id}/schedule` | Mark an appointment booked or release a manual booking with `date`, `time`, and `booked` |
| PATCH | `/businesses/{business_id}/website-deployments/operations/clinic/actions/{action_id}/confirm` | Confirm a pending clinic request and mark its held time as booked |
| GET | `/businesses/{business_id}/website-deployments/operations/{category}/actions` | Read confirmed requests for the business category |
| DELETE | `/businesses/{business_id}/website-deployments/operations/{category}/actions/{action_id}` | Delete a confirmed request and release any booking capacity |

Creation example:

```json
{
  "agent_id": "existing-business-agent-id",
  "allowed_domains": ["example.com", "shop.example.com"],
  "widget_title": "Chat with us",
  "welcome_message": "Hello! How can I help?",
  "primary_color": "#4F46E5",
  "secondary_color": "#0F766E",
  "business_logo_url": "https://example.com/logo.png",
  "agent_avatar_url": "",
  "theme": "light",
  "suggested_questions": ["What is on the menu?", "Can I reserve a table?"],
  "widget_position": "bottom_right",
  "language": "English"
}
```

Allowed domains are exact host names (no scheme, path, wildcard, or port);
public chat initialization accepts HTTPS origins only.
The dashboard generates the embed code using its current SaaS origin and the
deployment ID returned by the API:

```html
<script src="https://YOUR_SAAS_DOMAIN/widget.js" data-deployment-id="PUBLIC_DEPLOYMENT_ID" async></script>
```

The displayed production code contains real values; the placeholders above
are illustrative only. Paste it before the website's closing `</body>` tag.
`frontend/public/widget.js` creates a shadow DOM launcher and lazily loads the
separate React entry at `/widget.html` on the first open. Publish that file
with the normal Vite build. Keep the SPA fallback for the legacy `/widget`
URL. The generated embed can include the initial launcher color and position.
Opening the chat updates both from the saved configuration.

The visitor API is intentionally unauthenticated by Firebase:

| Method | Path | Purpose |
|---|---|---|
| POST | `/public/widget/{deployment_id}/sessions` | Validate allowed origin and create a scoped 30-minute session |
| POST | `/public/widget/chat` | Send a message using only the deployment/session-resolved tenant and agent |
| POST | `/public/widget/chat/stream` | Stream an agent turn or confirm a prepared action |

Initialization request:

```json
{"site_origin": "https://example.com"}
```

The response contains a random `session_token`, its expiry, and public
branding, business display name, welcome message, position, and language. The token
is stored server-side as a SHA-256 hash in
`website_chat_sessions/{token_hash}`. The chat request contains that token,
the same site origin, and a 1-4000 character message; it cannot supply a
business ID, agent ID, conversation ID, or tool choice. Successful messages
are persisted in the existing business conversation path with
`channel: "website"` and the deployment ID. The public response includes the
answer and public source excerpts.

The streaming route accepts the same request and returns
`application/x-ndjson`. The response sends zero or more
`{"type":"delta","text":"..."}` lines followed by a terminal
`{"type":"done","answer":"...","sources":[],"confirmation":null,"options":[]}` line.
Use the terminal answer to replace any provisional text. Failures before
streaming use the usual HTTP error shape. Stream failures end with
`{"type":"error","code":"...","message":"..."}`.

Menu and deal replies display names, prices, and variants as chat text. Visitors
order or clarify variants by writing their choice in the conversation. Clinic
appointment replies can still include selectable times. To select a time, send
its `choice_id` with the current session token, origin, and message.

For a prepared action, `confirmation` contains an `id` and a customer-visible
`summary`. After the visitor explicitly confirms the summary, send the same
token and origin with a message and `confirmation_id`. The server validates
the proposal against the tenant and conversation, rechecks operations data,
and commits the action, receipt, and chat reply together. A confirmed ID can be retried
in its original session and returns the same result. Sending a new message in
that conversation replaces the unconfirmed proposal. Proposals expire after
10 minutes, and new chats have separate sessions and drafts.

Restaurant owners and admins configure menu items, prices in minor currency
units, categories, sizes, descriptions, custom fields, bundle deals, local
reservation slots with seat capacity, and the IANA timezone
in **Website Chatbot → Restaurant operations**. Enabling either capability
applies to the restaurant's active website deployments. Firestore paths are
`businesses/{business_id}/operations/restaurant` for settings,
`businesses/{business_id}/operations/slot-{date}T{time}` for booked seat counts,
and `businesses/{business_id}/website_actions/{id}` for receipts. The conversation
document holds the current draft. Existing deployments gain branding defaults
and keep their existing documents. These additions require no new Firestore
indexes or client rules. Pickup and optional delivery orders are recorded for
staff fulfillment. Enable delivery and set its fee in **Order and booking settings**.
Delivery checkout collects a name and address. Payments, external POS systems, and external booking calendars
would require separate integrations.

Deals have a fixed price and refer to existing menu items and quantities.
They are offered and confirmed only while the deal and all included items
are available. Existing menus can gain categories, sizes, and descriptions
as needed because those fields default to blank.

**Clinic operations** manages doctor names, specialties, appointment length, and
weekly clinic hours. The clinic schedule lives at
`businesses/{business_id}/operations/clinic`. Weekdays run from Monday (0) to
Sunday (6), with a local start and end time for each working day. The server
divides those hours into full appointments and projects today and the next six
days in the clinic timezone. Doctors with existing dated slots can still use
them within that window until weekly hours are configured.

Staff can mark a time booked or release a manual booking. When a visitor
submits a clinic appointment request, its time is held and appears as awaiting
clinic confirmation on the doctor's schedule. Staff review the request from
that schedule or from **Website requests**, then confirm it to mark the slot
booked. Deleting a pending request releases its hold.

The server selects tools from the stored business category for each turn and
rechecks it at confirmation. Owners and admins can manage the matching
operations page for their business. The website request list includes the visitor's
contact number and any additional details. Clinics see pending and confirmed
appointment requests. Restaurants see confirmed orders and table reservations.
The website agent requests a contact number and asks for any additional logistics
before it displays the confirmation. Visitors can reply "none" to the logistics question.

The dashboard playground and JSON chat route can look up saved menu items and
available slots and preview an order or reservation. The streaming website
widget submits a previewed action after visitor confirmation.

### Agent routing and conversation preferences

Agent create/update accepts optional `intelligence` settings:
`memory_enabled`, `disabled_tools`, and `human_contact`. Settings can remove
tools from the existing business registry. Website confirmations recheck
the current registry, so disabling an action invalidates an unfinished preview.

Chats can combine independent read tools in one turn. Each turn can stage
one verified order, reservation, or appointment request. Price and availability
tools use live operation settings. The agent searches business knowledge only
for questions that require it. The widget can check the most recent recorded
order or booking in the same conversation, or a reference from that conversation.
Status replies describe the saved record. Staff handle fulfillment updates and submitted changes.

The agent reads the 15 most recent Firestore messages in chronological order.
The conversation record keeps the existing validated action draft and a
`missing_fields` list. Optional `conversation_memory` stores a language and reply
style only in that conversation. Visitors can ask the agent to forget those
preferences. Disabling the setting prevents old preferences from being loaded
again when memory is re-enabled. The existing conversation deletion removes
that conversation's preferences and messages. Anonymous widget sessions have
no customer profile linkage.

### Widget voice messages

Widget sessions expose `voice_input_enabled`, `voice_max_duration_seconds`,
and `voice_max_bytes`. Voice input requires the backend flag and the deployed
agent's setting. Agent create/update accepts a `voice` object with
`input_enabled` and transcription `language` (`auto`, `en`, or `ur`).
Existing agents default to voice input off.

| Method | Path under `/api/v1/public/widget` | Request and response |
| --- | --- | --- |
| POST | `/voice/transcribe` | Multipart fields `session_token`, `site_origin`, `voice_message_id` (32 lowercase hex characters), and `audio`. Returns `transcript` and `duration_seconds`. Retry the same file with the same ID. |
| POST | `/chat/stream` | For a voice turn, add the same `voice_message_id` and supply the returned transcript in `message`. The regular NDJSON stream handles the turn. A completed voice turn replays its final event on retry. |

An in-progress retry returns a conflict. Voice turn IDs are bound to a single
widget conversation and cannot be combined with `confirmation_id` or
`choice_id`. Transcription has per-session and per-IP rate limits.

The iframe's browser referrer is checked against the exact allowlist on
initialization and on every message. This check is an embedding restriction,
not authentication; tokens are random and short-lived, the backend resolves
tenant ownership from Firestore, and public requests are transactionally
rate-limited by deployment, session, and client IP. Proxy deployments must
configure trusted proxy handling for accurate client IP limits. The backend
enforces session expiration, and the [standalone cleanup job](PLATFORM_ADMIN.md#schedule-retention-cleanup)
removes expired session and rate-limit records. Set a server-only `WIDGET_RATE_LIMIT_SECRET` of at
least 32 random characters; the public widget endpoints return
`503 widget_not_configured` when it is absent.

The website embed uses the existing Firebase/Firestore and server-side
OpenAI/Qdrant configuration. The SPA origin belongs in `CORS_ORIGINS` when
it differs from the API origin. Set `VITE_API_BASE_URL` to the API at build
time. Configure the reverse proxy to forward NDJSON chunks as they arrive.
Logs report session configuration and total time, authorization, embeddings,
vector search, RAG retrieval, model first token and generation, tool
execution, and total turn time. The browser records launcher mount,
iframe mount, configuration, first response text, and total response using
`performance.getEntriesByType("measure")` in the host or widget frame.

## Error behavior

Errors use the standard response shape:

```json
{"error":{"code":"rag_unavailable","message":"Knowledge search is temporarily unavailable."}}
```

Expect `401` for missing/invalid authentication, `403` for missing business
permissions, `404` for inaccessible or missing resources, `409` when a document
is not yet processed, `422` for invalid request values, and `503` when RAG is
unconfigured or an embedding/vector/answer provider is unavailable.
