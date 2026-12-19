# Platform administration

The frontend lives at `/admin` and calls `/api/v1/admin/*`. Firebase issues the
`platform_role=system_admin` claim. The API verifies the bearer token with revocation
checking and authorizes that exact claim on every admin request. The separate business
membership rules still apply to tenant routes. Platform access records include the actor UID,
HTTP method, route template, and Firestore server timestamp.

## Rollout

1. Install the updated backend requirements and deploy the checked-in Firestore
   configuration from `backend/` using `firebase deploy --only firestore:indexes`.
   Verify that the composite indexes and ascending `expires_at` indexes are ready.
   The index configuration works on Spark without a Firestore TTL policy. If a TTL
   policy was deployed previously, disable it separately in the Cloud console.
   An index-only deploy preserves existing remote TTL policies when the local
   specification omits `ttl`. See [Firebase CLI field handling](https://github.com/firebase/firebase-tools/blob/main/src/firestore/api.ts)
   and [Firestore TTL policy management](https://firebase.google.com/docs/firestore/ttl#disable_a_ttl_policy).
2. Deploy the backend and frontend. If needed, grant an authorized Firebase UID access by
   running `python -m scripts.set_system_admin <firebase-uid>` from `backend/` as a trusted
   operator. Sign in again to receive the claim. The script's `--revoke` option removes
   the claim and revokes the user's Firebase sessions.
3. Set up the [standalone retention job](#schedule-retention-cleanup).
4. Open `/admin`. Trigger a permitted tenant chat, RAG search, or document indexing
   operation and inspect the resulting trace. Activity appears once the writer commits it
   and the reporting cache refreshes. Historical usage from before instrumentation is
   unavailable. Configure optional alert thresholds in Platform Settings.

Use `TELEMETRY_RETENTION_DAYS` to control raw data retention from new writes. The default
is 120 days, and daily buckets expire after their last possible included request.
Existing documents keep their original `expires_at` fields. Admin audit records
retain their 180-day expiration. The independent cleanup job uses those dates.
`TELEMETRY_ENABLED=false` pauses new telemetry and leaves reporting available for
previously recorded data. Scheduled cleanup still processes expired records.

## Schedule retention cleanup

Run once daily using a server account with Firestore read and delete access. The
command uses the same Firebase project and credential configuration as the API.
From PowerShell on this checkout, run:

```powershell
Set-Location -LiteralPath 'C:\ai-agents-saas\backend'
.\.venv\Scripts\python.exe -m scripts.cleanup_expired_telemetry
```

The job scans indexed `expires_at` values strictly before its UTC start time. It
processes request traces, provider usage events, daily rollups, admin audit logs,
RAG evaluations, request feedback, website sessions, and widget rate-limit windows.
Each record expires independently. Conditional deletes protect records updated
after the query. Documents with missing or invalid expiration timestamps are kept.

Set `TELEMETRY_CLEANUP_BATCH_SIZE` (default 200, range 1–500) and
`TELEMETRY_CLEANUP_MAX_DELETIONS` (default 2,000, range 1–20,000) in the job's
environment or backend `.env`. The per-run cap also bounds the number of candidate
documents examined. Reads and deletes count toward the project's shared
[Firestore quotas](https://firebase.google.com/docs/firestore/pricing#free-quota),
so leave headroom for application traffic before raising the cap or frequency.

### Windows Task Scheduler

This creates a daily 3 a.m. local task and appends the job's output to
`backend\telemetry-cleanup.log`. Run the task under an account that can read the
backend and its Firebase credentials. Keep the log on a restricted path and rotate it
according to your host's logging policy.

```powershell
$backend = 'C:\ai-agents-saas\backend'
$command = "& '.\.venv\Scripts\python.exe' -m scripts.cleanup_expired_telemetry *>> '.\telemetry-cleanup.log'; exit `$LASTEXITCODE"
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -EncodedCommand $encoded" -WorkingDirectory $backend
$trigger = New-ScheduledTaskTrigger -Daily -At 3am
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable
Register-ScheduledTask -TaskName 'Agentify retention cleanup' -Action $action -Trigger $trigger -Settings $settings
```

### Production scheduling and monitoring

Use one scheduled job in your existing backend host or OS scheduler. Set its
working directory to `backend/`, give it the backend's Firebase configuration,
and run `python -m scripts.cleanup_expired_telemetry` with the backend Python
environment. Configure the scheduler to prevent overlapping runs and collect
stdout and stderr. The job runs independently of FastAPI and requires no Firebase
Cloud Functions or Cloud Scheduler.

Check the log for per-collection and total counts of examined, deleted, skipped,
and failed records, plus query errors. Exit code 1 indicates a job or Firestore
failure, and exit code 2 indicates invalid limits. An expired backlog remains
stored if the job misses several days. Widget expiration is still enforced and
admin reports still work. Repeated runs drain the backlog within the configured
cap. If a run reaches its cap regularly, check usage before adjusting the schedule
or budget.

## Metrics and rates

Agent decision metrics show classified and completed turns, grounded-answer
fallbacks, preparation errors, and duplicate confirmation attempts. A turn
completes when its reply is persisted. This metric does not measure business
conversion. Request details show bounded routing and tool decisions and stage
durations. These events contain intent labels and outcomes without customer
text, transcripts, phone numbers, or tool arguments.

Reports use inclusive UTC dates, with up to 90 dates per query. Inventory counts
reflect current records. The created-business count and telemetry totals follow the
selected window. Platform AI request counts cover an agent chat, widget chat turn, or
RAG query. Provider-call counts include each model call, plus individual query and
document embedding batches. Cached tokens are a subset of generation input tokens.
Cached query vectors incur zero additional provider calls.

Unreported token usage remains null in raw provider events. A trace can have valid
provider usage even when downstream processing fails. Streaming captures the
usage-only completion chunk when received. A disconnected stream may end before
the provider sends its usage. The request response time includes streaming and
delivery work observed by ASGI. Generation time includes stream consumption and
is reported separately from first-token time. Median and P95 use fixed histogram
upper bounds. Retrieved context tokens use a local tokenizer as soon as the encoding
is loaded. For restricted deployment networks, prewarm the tokenizer at build time
or provision a populated `TIKTOKEN_CACHE_DIR` for the configured model. This metric
measures retrieved context alone. The provider's input-token field remains the
authoritative value for billing.

The built-in rate catalog has an effective date of 2026-12-01 and includes the existing
default chat and supported embedding models. It uses the standard per-million-token
rates from the [GPT-4o mini](https://developers.openai.com/api/docs/models/gpt-4o-mini),
[text-embedding-3-small](https://developers.openai.com/api/docs/models/text-embedding-3-small),
and [text-embedding-3-large](https://developers.openai.com/api/docs/models/text-embedding-3-large)
model references. To set rates for a different deployment or a future price change, add
a version to `TELEMETRY_PRICING_JSON` and restart the API. Keys are `provider` (defaults
to `openai`), `model` (the model returned by the provider), ISO date `effective`,
`input`, `output`, `cached` and/or `embedding`. Example override for deployments
where the listed input and output rates apply:

```json
[{"model":"gpt-4o-mini","effective":"2026-12-01","input":"0.15","output":"0.60","cached":"0.075"}]
```

Operations preserve the exact applied rate snapshot and estimated cost in nano-USD.
Changing a rate applies to new operation records. Older records retain their original
price version. Unavailable usage and missing rates are counted separately, and reported
cost totals sum known priced operations. These estimates represent provider token
costs. Use provider billing for invoices, credits, discounts, or other fees.

Qdrant similarity describes the index's score for returned chunks. Optional
`record_feedback` and `record_evaluation` functions in `app.services.observability.feedback`
allow future server-side producers to attach a vote or normalized quality observations
to an existing tenant-scoped request. The existing widget has no feedback control.
The rating and evaluation panels show recorded observations only. Direct Firebase
sign-in failures occur client-side and are outside backend telemetry. Backend ID-token
verification failures are included.

## Storage and performance

- `platform_request_traces` stores one random server request ID per tracked call,
  bounded operation stages, and retrieval metadata. `platform_usage_events` stores
  separate provider operations linked to that ID. Neither includes customer messages,
  responses, full documents, session credentials, or exception messages.
- `platform_telemetry_daily` stores sharded daily rollups for the platform, tenant,
  agent, model, operation, conversation, error, and source. The trace's create
  precondition prevents a replay from incrementing counters again. Normal traces,
  provider operations and counters commit atomically. For unusually large indexing
  jobs, raw events are written in deterministic batches before the atomic trace and
  summary commit. A failure mid-job can leave raw events temporarily without a
  trace. The retention job removes them after expiration, and an in-process replay uses the same IDs.
- An in-process bounded writer queue keeps Firestore latency off the response path.
  The API logs failed or dropped writes and shows per-process counts in Settings.
  A process crash or saturated queue can lose telemetry. A durable queue is the
  upgrade path for workloads requiring stronger telemetry delivery guarantees.
- Logs use Firestore cursor pagination. Dashboard charts use rollups rather than
  raw history, and short-lived per-process caches consolidate repeated dashboard reads.
  Inventory search and ranking use cached catalog reads and Firestore count queries on
  displayed pages. Large rollup queries return an explicit report-size error. Narrow
  the date range or filter to a tenant to reduce reads. Evaluate a dedicated analytics
  store before very large multi-tenant datasets require platform-wide long-range queries.
- Alerts are evaluated in the chosen date window and business scope. They are visible
  in the admin panel without an external notification service.

## Local verification

From `backend/`, run `python -m pytest -q`. From `frontend/`, run
`npm run build`. The admin and telemetry tests use fake Firebase, Firestore, OpenAI,
and Qdrant responses. Before production rollout, verify a real streamed request in a
staging project after index creation and compare its operation records to provider
usage. Check writer health and compare staging latency before and after enabling
telemetry under representative traffic.
