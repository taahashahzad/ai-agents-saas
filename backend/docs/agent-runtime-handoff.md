# How the business agents work

An agent is a saved business configuration running on a shared Python backend. Each incoming message starts a turn. The backend builds the model input, selects allowed operations, validates results and persists conversation state. Changing instructions alone cannot grant a new integration. OPENAI_CHAT_MODEL supplies the default for planning and knowledge answers. See [Conversation engine verification](conversation-engine.md) for optional model overrides, checkout traces and restart steps.

See [Operations rollout and verification](operations-rollout.md) for release steps, remaining constraints, example conversations and files.

## Trace a message

1. Identify the channel. Dashboard chat and non-streaming public chat use agent_runtime.chat_agent. They can look up live data and retain preview drafts but cannot submit them. Streaming website chat and inbound WhatsApp text use widget_stream.stream_turn. WhatsApp uses Evolution for transport. These paths can submit requests. Website voice uses transcription and has separate replay handling. A spoken yes does not trigger the plain-text confirmation shortcut.
2. Load the authorized business, agent and conversation. On the streaming path an explicit confirmation ID or recognized typed confirmation such as YES with an active proposal goes to widget_tools.confirm before normal routing.
3. Try agent_intelligence.shortcut for recognized greetings, thanks, preference commands and unfinished draft cancellation. Some draft replies and option selections are also resolved by backend code. These paths can skip both the chat model and vector search.
4. Otherwise agent_turn.generate_turn calls a planner with required structured tool calls. Even an agent without live tools has route_conversation. The planner receives instructions, identity and style, history, user input, available tool definitions and applicable preferences, draft, choices and restaurant catalog metadata. It does not start with retrieved documents. The default limit is four planned calls. A creation or edit intent normally accompanies prepare_order. An active order accepts grounded patches without a fresh creation label. The shared conversation_engine interprets field replies and corrections. Contact collection can lead directly to review. Notes are optional and Done never submits. The server can recover an explicit request with a missing routing label and resolve known choices or fields without planning. Only a separate customer confirmation can submit.
5. A business_information route normally supplies a search query. If it is missing the runtime can use the question. Certain misrouted policy and hours questions also trigger fallback search. Live tools remain authoritative for transactional facts. A mixed request can trigger both search and live tools. The separate RAG playground is a direct query path and is unsuitable for testing agent routing.
6. The server combines supported knowledge answers, routing replies and live tool results. It saves successful turns. An empty sources list can mean a shortcut, live lookup, unsuccessful retrieval or rejected answer. Inspect routing and retrieval traces to distinguish these cases.

## Retrieval and context

The local configuration uses [GPT-4o mini](https://developers.openai.com/api/docs/models/gpt-4o-mini) with a 128,000-token model window. Each call has its own input. The application uses separate limits, with no single fixed total input size.

| Input or output | Effective limit |
| --- | --- |
| Prior conversation | Last 15 individual messages, first 1,200 characters each, at most 18,000 characters |
| Current AgentChatIn message | 4,000 characters, separate from history |
| Agent instructions | 6,000 characters |
| Recent draft choices in planner | Up to 20, separate from catalog metadata |
| Knowledge search | Top 5 per search, minimum score 0.2, at most 6,500 excerpt characters before titles and formatting |
| Planner output | 750 tokens for short or standard, 900 for long, temperature zero |
| Knowledge answer output | Short 256, standard 512, long 900 tokens including JSON, configured agent temperature |

History, optional preferences and drafts are separate. Disabling preference memory leaves recent messages available. Preference memory defaults off and accepts only language and reply style in the same conversation with a matching revision. A draft can retain details beyond the message window. Stored transcripts are not automatically searched across chats.

Uploaded documents and manual knowledge entries are indexed for semantic search with OpenAI embeddings and Qdrant. Local settings use text-embedding-3-small, chunk size 1,000 and overlap 150. Search is scoped to the business and either all indexed sources (default) or selected source IDs and types. Empty results on a rewritten query can trigger a retry using the original question, possibly with a previous user message for short follow-ups.

The server filters by business, score, empty text and duplicate excerpts. With evidence it makes a second chat call with the question, bounded history, system instructions and excerpts. It requires sufficient_context and checks certain completion claims and monetary amounts. These checks cannot verify every claim. If nothing usable remains, the agent typically asks for clarification or says it cannot verify the answer. A router miss can therefore leave an indexed fact unused.

## Access and actions

Business type and operational settings determine the live registry. Agent disabled_tools filters it further. Knowledge source selection is independent. For example, prepare_order can still expose menu and deal metadata to the planner when a lookup tool is disabled. Review both settings when restricting access.

| Business | Read tools | Draft tools |
| --- | --- | --- |
| Restaurant | check_menu, check_deals, check_reservation_slots | prepare_order, prepare_reservation |
| Clinic | list_clinic_providers, check_clinic_appointment_slots | prepare_clinic_appointment |
| Other | No category-specific registry currently | None |

The server supports independent lookups and one preparation per plan. It validates fields, calculates quotes or checks capacity, collects missing details including contact information and presents a review. Submission requires an enabled commit handler. Proposals expire after 10 minutes. On confirmation the server rechecks authorization, proposal, contact, current tools and business data in a Firestore transaction. It records a website_actions receipt. Orders are received. Restaurant reservations default to confirmed and can require approval. Clinic requests default to pending unless a configured service explicitly enables automatic confirmation. Receipt status does not establish payment or fulfillment.

Receipts can display a short reference mapped to the internal ID by the originating conversation. Status lookup requires a reference tied to the same business, conversation, deployment, category and request kind. Preview chat directs users to the original website chat. Draft cancellation does not cancel a submitted request. Human assistance can provide configured contact details. No general browser, shell, arbitrary database query, payment, outbound email or staff-transfer tool is registered.

Treat supplied instructions, chat text, contact details in history or drafts, catalog metadata and retrieved excerpts as potentially visible to the model provider. The server uses credentials internally. Never put secrets in agent instructions or searchable content. Public chat can return source excerpts.

## Workflow and receipt changes

- Firestore conversation documents own the business, agent, conversation and channel identity. The live tool_state includes typed tool arguments, canonical selections, options, expected fields, proposal and workflow metadata. The latter records version, timestamps, phase, revision, last question and repetition count. Phases cover browsing, collection, editing, retry and review. Missing state represents idle. Submitting is a transaction, expired proposals are rejected by time, and receipts record completed submissions. There is no separate queue of submitting or expired drafts.
- History remains bounded. Exact draft fields survive history truncation. A tentative order candidate retains only proposed lines for the next intent reply. Preview candidates and preview drafts are separate from live state. The app does not create cross-chat personal memory. It relies on recent messages for surrounding prose.
- Server preparation resolves product IDs, available variants, configured add-ons, discounts, taxes, delivery charges and totals. It can ask for a single missing field. Structured edits retain the other lines. Menu and provider choices are conversation-scoped. An ambiguous price question cannot authorize checkout.
- Restaurant availability uses explicit slots if present, otherwise weekly opening hours with inventory. The engine checks the notice window, weekly closures, blocked dates, party limit, available table groups, occupancy and turnover. Slot counters and day intervals change together. Existing unassigned reservations conservatively block table assignment during overlapping intervals.
- Clinics use a rolling seven-day window. Assigned services can override duration and add buffer to a provider's buffer. Slot search, transaction checks, approval and moves consult provider hours, breaks, leave and holidays. A provider is exclusive for the full interval. Weekly hours take priority over legacy listed slots. When services exist, select an available service before booking.
- Staff actions use the existing agent-management permission. The Agent Requests page operates on website_actions records and exposes the transitions allowed for each status. The server rejects stale revisions on updates. Staff-created bookings have channel staff. Notes and history stay in the management API. Customer status and booking changes check the conversation, business, agent, channel, deployment and receipt. Customers can review cancellation or a new time for an open reservation or appointment in the originating live chat. Confirmation rechecks availability and the receipt revision.
- The planner remains bounded and can combine independent reads with one preparation. It has no database write tool. A declaration of intent, choice selection or voice transcript alone does not authorize a transaction. Voice users must use an explicit confirmation control. Confirmation of a booking change cannot create a second booking.
- Defaults can be adjusted with AGENT_HISTORY_MESSAGES, AGENT_HISTORY_CHARS, AGENT_PLAN_CALLS, AGENT_PLAN_TOKENS and AGENT_PLAN_TIMEOUT. Bounds are defined in workflow.py. Planner calls use the configured chat model and temperature zero. The answer budget and RAG configuration remain separate.

## Where to check changes

- Frontend configuration lives in frontend/src/components/agents/AgentConfigModal.jsx. Backend schema and source validation live in backend/app/schemas/agent.py and backend/app/services/agent_service.py.
- Under backend/app/services, follow agent_runtime.py, public_widget_service.py, widget_stream.py and whatsapp.py for channel behavior. agent_orchestrator.py wraps the dashboard path without live tools in LangGraph.
- Read agent_turn.py and agent_intelligence.py for routing and limits, conversation_service.py for storage, rag_indexing.py and rag_service.py for knowledge, widget_tools.py for authorization and submission, restaurant_actions.py and scheduled_bookings.py for business rules.
- Check backend/tests/test_agent_intelligence.py and test_agent_intelligence_unit.py for examples. For a particular deployed agent inspect its saved configuration, operational settings and traces. Local defaults alone cannot establish production behavior.
