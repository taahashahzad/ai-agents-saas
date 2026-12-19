# Conversation engine verification

## Why checkout stalled

I reproduced the failure through the Evolution webhook handler with synthetic inbound events and isolated persistence. The original production planner payloads were unavailable. These observations describe reproducible failure modes. They cannot establish exactly what the original production model returned.

The English string “Would you like to place an order, or are you checking prices and availability?” came from agent_intelligence.order_or_lookup_question. Its caller in agent_turn.generate_turn handled a rejected prepare_order when there was no remaining call, usable lookup, status request or response. Both streaming chat and the shared preview route could reach this branch. A planner returning a valid field patch alongside a neutral custom label could fail the creation/edit check. The previous continuation exception depended on an empty set of declared labels. The server threw away the patch before validation and persistence. The next turn still expected the same field.

In a scripted replay I held the instance, agent and sender constant and used distinct inbound IDs. Each request loaded the same conversation. The table summarizes the planner result and the observable transition.

| Input | Injected plan | Before | Revised behavior |
| --- | --- | --- | --- |
| Hlo | Empty order plus custom | Generic order question | Greeting shortcut |
| I want to order 2 small fajita. | Two items plus product inquiry | Lookup, no cart | Validated cart, fulfillment question |
| Order. | Empty patch | Asked for items again | Keeps cart |
| Delivery please | Items and delivery | Requested name | Requests name |
| Umair. | Name plus custom | Generic question, no name written | Saves name, asks address |
| Abusive reply | Order edit using abuse as name | Accepted invalid data | Acknowledges frustration, keeps draft |
| House 3 Burewala. | Address plus custom | Generic question | Saves address, offers sender number |
| Phone followed by Done | Phone then empty patch plus custom | Notes barrier then generic question | Review then short reminder, no submission |

Explicitly labelled retries of the name and address worked on the old path. Those retries allowed later fields to be tested in the same conversation. A permissive edit label could also admit abuse. The old greeting shortcut missed Hlo. The reply after a rejected patch was selected before execution, so a stale database, a history cutoff, duplicate delivery or a successful save followed by faulty wording was unnecessary to reproduce the failure. The old channel ignored quote IDs and event time. Neither was needed to trigger the loop.

## Current execution path

1. The adapter authorizes the business, agent, deployment and conversation. WhatsApp derives the conversation from instance, agent and sender, then leases it and deduplicates external message IDs. It checks supplied event times and quoted stanza IDs against saved metadata. Quoted text cannot supply contact information or authorization.
2. The runtime loads tool_state, previous question, typed draft, choices and preferences. Safe shortcuts handle greetings, frustration, previously offered choices and explicit confirmations. The shared interpreter loads bounded history when reasoning is needed. Dashboard and non-streaming preview have separate state and cannot commit.
3. The prompt asks for patches to the pending workflow, verbatim customer fields, corrections, independent business questions and explicit uncertainty. RouteRequest adds interaction and field_value. A field_reply can carry a pending name or address. Multi-field replies use the typed tool. The server checks names and addresses against the message, rejects unsupported fulfillment assumptions and attaches contact information separately. A catalog inquiry alone cannot authorize checkout. A static information turn can use scoped retrieval without overwriting the draft.
4. Tool validation and calculations run against current business data. Reservation period filters morning before noon, afternoon until 17:00 and evening thereafter in local time. The user selects a concrete time. Clinic earliest selection prefers a previously offered slot. Capacity is rechecked on submission.
5. Live staging saves the draft, revision, purpose, last operation, canonical question, expected field and retry information before optional response generation. The actual reply is stored with the transcript. Repeated missing fields can receive a hint or staff contact. Optional synthesis asks for a single brief question using updated field names, recent context and agent style. Invalid output or timeout falls back to the validated question. Backend text supplies amounts, reviews, status and receipts.
6. An affirmative reply to a sender-number offer supplies contact only. A delivered review and a separate explicit confirmation are required on WhatsApp. Voice requires the confirmation control. The transaction rechecks the active proposal, expiry, ownership, contact, enabled tools and price or capacity. Receipts keep the full ID. Short references resolve through a bounded conversation map of up to 50 entries and still require receipt authorization.

Inspect context_loaded, intent, plan_rejected, semantic_action, workflow_saved, response_fallback and response_selected alongside provider timings. Use synthetic replays for raw planner arguments. Avoid logging customer messages, addresses or numbers in production.

## Controlled model comparison

Same eight user messages, synthetic restaurant, mock Evolution transport and isolated database. The planner used live OpenAI calls. The revised runs enabled optional question synthesis with the same model. Each row represents one conversation. Times include the local handler and network. Costs are uncached estimates from [GPT-4o mini pricing](https://developers.openai.com/api/docs/models/gpt-4o-mini) and [GPT-4.1 pricing](https://developers.openai.com/api/docs/models/gpt-4.1) at $0.15/$0.60 and $2/$8 per million input/output tokens respectively.

| Version | Model | Calls | Input / output tokens | Seconds | Estimated USD | Generic questions | Completed |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Before | GPT-4o mini | 7 | 21167 / 399 | 41.58 | 0.00341 | 4 | 0/1 |
| Before | GPT-4.1 | 7 | 21167 / 264 | 22.19 | 0.04445 | 4 | 0/1 |
| Revised | GPT-4o mini | 4 | 9725 / 163 | 9.49 | 0.00156 | 0 | 1/1 |
| Revised | GPT-4.1 | 4 | 9727 / 122 | 6.17 | 0.02043 | 0 | 1/1 |

### Transcript comparison

Condensed for readability. Both models followed the same sequence. The revised address question below is from GPT-4.1. Mini asked “What is the delivery address?” instead.

| Customer | Before | Revised |
| --- | --- | --- |
| Hlo | Hello there! | Hello there! |
| I want to order 2 small fajita. | Cart and fulfillment question | Cart · 2 × Fajita Pizza · Small. Would you like pickup or delivery? |
| Delivery please | Cart and name question | What name should I put on the delivery? |
| Umair. | Cart and address question | Could you please provide the delivery address? |
| House 3 Burewala. | Order or prices? | May I use this WhatsApp number as your contact number, or would you prefer another? |
| Use my WhatsApp number | Order or prices? | Review for Umair at House 3 Burewala, two small pizzas at PKR 700 each, PKR 0 delivery, PKR 1400 total, sender number, reply YES |
| Done | Order or prices? | No extra notes. Reply YES to confirm the details above. |
| Yes, please confirm | Order or prices? | Delivery order placed, itemized receipt with short reference |

For each model, observable intent handling advanced correctly on 4/8 turns before and 8/8 after. The expected operations for cart creation, fulfillment, name, address, contact and commit succeeded on 3/6 before and 6/6 after. Product, quantity, fulfillment, name, address and phone were reflected in 4/6 expected fields before and 6/6 after. These are end-to-end transcript scores including shortcuts. Raw model-only classification accuracy was not measured. The revised replies avoided repeating the cart at name and address collection. A single run does not predict general reliability, latency or multilingual performance. The stronger model cost about 13 times more for the revised replay. Keep the existing default pending broader evaluation.

## Regression results

The full offline run returned 302 passed, two opt-in evaluations skipped and three warnings in 47.49 seconds. After adding an Urdu-script consent and confirmation case, the conversation engine module returned six passed in 2.65 seconds. The separate paid evaluation returned two passed in 16.64 seconds. No customer transaction was executed.

The webhook tests exercise greeting and intent errors, delivery, address and name correction, abuse, contact consent, quoted replies, duplicate submission, stale quotes, optional notes, interrupted checkout and history rollover. The streaming tests include synthesis timeout after save, approximate-time reservation, cart changes, Urdu and Roman Urdu, expired proposals, clinic selection, approval and capacity contention. Preview and tenant isolation are covered by the broader backend suite.

## Files and rollout

- Under app/services, conversation_engine.py, agent_turn.py, agent_intelligence.py and workflow.py implement interpretation, routing, response composition and metadata. agent_runtime.py and widget_stream.py integrate preview and live channels. rag_service.py selects the knowledge model.
- whatsapp.py handles transport. widget_tools.py and booking_changes.py handle reviews, references and authorized changes. restaurant_actions.py and app/schemas/restaurant.py implement time periods.
- Under tests, test_conversation_engine.py and test_live_conversation.py add replays. test_whatsapp.py, test_widget_stream.py, test_agent_intelligence.py, test_category_operations.py and test_workflows.py cover changed review, reference and supplied-name behavior. See also docs/agent-runtime-handoff.md.

From backend in PowerShell, run the offline suite and start the local API with the existing environment.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

The optional synthetic comparison incurs OpenAI charges. With the API key configured, run it separately.

```powershell
$env:RUN_CONVERSATION_EVAL = "1"
try { .\.venv\Scripts\python.exe -m pytest -q -s tests/test_live_conversation.py }
finally { Remove-Item Env:RUN_CONVERSATION_EVAL }
```

Deploy the backend as a unit and restart all API workers handling public chat and Evolution callbacks. Keep OPENAI_CHAT_MODEL unchanged. OPENAI_PLANNER_MODEL and OPENAI_KNOWLEDGE_MODEL independently override it. OPENAI_RESPONSE_MODEL is optional and disabled by default. Enabling it sends additional conversation context to the model and can add latency and cost. No frontend build or database migration is required for these changes. Verify with a test business and a fresh review after restart. Check Agent Requests for a single record and confirm preview creates none. Roll back workers together if necessary. Older code may require a fresh draft or full receipt reference.

The transport tests simulate Evolution and Firestore. Database rehydration simulates losing in-memory references, without restarting a deployed process. Old quotes are conservatively rejected. Missing timestamps and equal-second events cannot establish complete ordering. Provider acceptance cannot prove that a customer read a review. Unusual spellings, transliterations and unsupported languages may require clarification. The optional question filter is heuristic. The live comparison covers delivery only. Reservation and clinic flows use deterministic model doubles.
