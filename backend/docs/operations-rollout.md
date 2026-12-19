# Agent operations release notes

## Incident and reproduction

The pre-change test replayed a three-item small pizza menu through the Evolution webhook harness, then supplied a structured prepare_order for menu:fajita with quantity 2 and no route_conversation intent. Both the explicit order and the subsequent “Order” returned the same order-versus-price question. The original helper normally injected the missing label automatically. The regression deliberately bypasses that convenience.

The runtime discarded an otherwise usable preparation before product matching. A menu response only rendered names and prices, so the next reply lacked structured choices or a pending selection. The fix preserves menu choices, recovers explicit preparation intent and retains a tentative selection for an ambiguous follow-up. The reported production trace was unavailable. This is a reproduced failure mechanism, not a claim about the exact production model output.

## Deployment

1. Back up the previous application builds, business settings and Firestore data. Use an isolated staging project first. Run from backend with its Python environment active. The existing Firebase initialization uses the configured project. Verify that project before invoking any migration command.
2. Run `python -m pytest -q`. In frontend run `node --test tests/recording.test.js tests/operations.test.js` and `npm run build`. Use the existing Python dependencies and frontend lockfile. Component tests use the local esbuild installation. No model upgrade, new credentials or composite indexes are required.
3. Pause booking writes during cutover. Drain outstanding ten-minute proposals or ask users to review again. Avoid simultaneous old and new application writers. Deploy the updated backend before the frontend. Existing settings load with defaults. Existing strict schema readers may reject newly saved settings.
4. For each restaurant with existing reservations, verify the intended legacy occupancy duration and turnover. From backend run `python -m scripts.backfill_reservation_days BUSINESS_ID`. This reports missing intervals. After reviewing the count and staging results, the operator can run the same command with `--apply`. Repeat the dry run and verify zero missing intervals before enabling overlapping slots or table booking. The script adds missing day entries, skips existing entries and leaves receipts and slot counters intact. Old receipts without durations use the restaurant's current duration and buffer. Review historic exceptions, midnight crossings and unassigned tables manually.
5. Deploy the frontend assets including the widget. Review Business Operations for each business. Restaurant delivery zones match address text and do not validate geography. An empty zone list allows unrestricted delivery. Tax and discount use basis points. The discount applies before tax and the delivery fee is added afterward. Service prices use hundredths of the configured currency. Set agent permissions separately from business availability. Keep online booking off until settings are verified.
6. Smoke-test a website and WhatsApp order, an unavailable time, pending approval, a move and cancellation, and an archived business. Verify that dashboard preview and spoken yes cannot submit. Monitor operational telemetry before expanding deployment.

## Data and monitoring

The business-scoped conversations, operations and website_actions collections remain authoritative. Tables use operations/tables-YYYY-MM-DD plus legacy slot counters. Clinic moves update slot, provider-day and pending records together. New requests use version 2. Legacy records start at revision zero. Staff management updates store a bounded receipt history and event subdocuments. Hard deletion can leave event subdocuments for retention review. Prefer cancellation for normal use. Audit events omit staff note text. Treat receipts, notes, conversation messages and tool drafts as private data.

Use platform traces and daily counters to inspect model call count, tokens, retrieval and tool latency, intent failures, repeated questions, workflow starts and action confirmation outcomes. Review duplicate confirmations separately when interpreting success counts. These are event counters, not a unique-customer funnel. No customer input or contact details are required for these new counters.

## Rollback

Stop new writes, preserve receipts and capacity documents added since cutover and export the affected settings. Roll back frontend assets first. Keep a compatible backend until new bookings, pending approvals and active intervals have been reconciled. Before returning to the older strict schemas, restore compatible settings and disable new scheduling modes. The previous backend cannot enforce the new overlap, status or service rules. Do not resume old writers against unreconciled data. Do not delete new receipts or restore an old database snapshot over intervening customer changes. Recheck slot counts, day occupancy, pending records and contact the affected businesses about any unresolved requests.

## Example conversations

These are abbreviated illustrations with fictional data. Actual references come from committed receipts.

**Pickup order**

- Customer — I want pizza in small.
- Agent — Chicken Tikka PKR 660, Fajita PKR 700, Vegetable PKR 550.
- Customer — I want to order 2 small fajita.
- Agent — Cart · 2 × Fajita Pizza · Small. What contact number should we use?
- Customer — 03001234567
- Agent — Any additional details?
- Customer — None
- Agent — 2 × Fajita Pizza · Small at PKR 700 each. Pickup. Total PKR 1,400. Review and confirm.
- Customer — Place the order.
- Agent — Pickup order placed. Reference [receipt ID].

**Table reservation with automatic approval**

- Customer — Book a table for four tomorrow at 8 PM.
- Agent — What name should I put on the reservation?
- Customer — Ali
- Agent — What contact number should we use?
- Customer — 03001234567
- Agent — Any additional details?
- Customer — None
- Agent — Ali, four guests, [local date] at 20:00, 60 minutes. Please confirm.
- Customer — Yes
- Agent — Reservation confirmed. Reference [receipt ID].

**Appointment requiring approval**

- Customer — Earliest cleaning with any available doctor for Ali.
- Agent — What contact number should we use?
- Customer — 03001234567
- Agent — Any additional logistics?
- Customer — None
- Agent — Dr. Sam, cleaning, [local date] at 11:00, 45 minutes. Send for clinic approval?
- Customer — Confirm
- Agent — Appointment request sent. Awaiting clinic approval. Reference [receipt ID].

In the same live conversation try “Move my booking to Friday at 3 PM” or “Cancel my reservation” followed by review and confirmation. An explicit reference can follow the booking noun. Without a reference the most recent booking is used. A previously submitted order requires staff action.

## Test results for this workspace

| Check | Result |
| --- | --- |
| Backend pytest suite | 297 passed, 3 warnings |
| Frontend Node tests including server-rendered components | 5 passed |
| Vite production build | Passed |
| Git whitespace check | Passed |

The concurrency tests start two writers against the same free interval, synchronize their first reads and use an isolated optimistic transaction double. Both restaurant and clinic cases produced one conflict, one retry and one booking. The original WhatsApp regression first failed with both repeated questions and now reaches a single PKR 1,400 receipt despite repeated webhook delivery.

## Verification boundaries

The suite uses scripted model responses, fake Firestore and simulated Evolution traffic. It does not establish live model accuracy, real WhatsApp delivery, actual browser interactions or cloud contention behavior. Frontend component tests exercise static rendering. The appointment registry currently supports clinics, one simultaneous appointment per provider and one location label per provider. Room-level resource sharing, arbitrary service industries, multi-capacity providers and automatic provider reassignment on a move are outside this implementation. The calendar shows dated records and table inventory, not a live seat map. Notifications refresh while the page is visible. No external push delivery was added.

Free-form multilingual conversation depends on planner quality. Customer self-service changes use a limited set of explicit English phrases with some relative-date aliases. The agent may ask for a structured date or staff help. One active transactional draft is supported at a time. General chat summaries and long-term personal profiles are not generated. A changed order price rejects the old confirmation and asks for a fresh review. A table or service change may require a new selection. Rate limits and WhatsApp deduplication continue to use existing channel controls.

## File inventory

Paths are relative to the repository root. The list covers this upgrade only.

**New**

- backend/app/services/booking_changes.py, request_management.py and workflow.py
- backend/scripts/backfill_reservation_days.py
- backend/tests/test_workflows.py
- backend/docs/operations-rollout.md
- frontend/src/components/agents/BookingSettingsFields.jsx and RequestTools.jsx
- frontend/tests/operations.test.js

**Modified**

- backend/app/api/routes/website_deployments.py
- backend/app/schemas/booking.py and restaurant.py
- backend/app/services/agent_intelligence.py, agent_runtime.py, agent_tools.py, agent_turn.py, clinic_schedule.py, conversation_service.py, restaurant_actions.py, restaurant_catalog.py, scheduled_bookings.py, widget_stream.py and widget_tools.py
- backend/app/services/observability/store.py
- backend/tests/test_whatsapp.py and test_widget_voice.py
- backend/docs/agent-runtime-handoff.md
- frontend/src/components/agents/AgentConfigModal.jsx, AgentPlayground.jsx, AgentRequests.jsx, ClinicOperations.jsx, DoctorHoursFields.jsx, RestaurantCatalog.jsx, RestaurantCatalogFields.jsx and RestaurantOperations.jsx
- frontend/src/services/websiteDeploymentService.js
