import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useAdminWindow } from './AdminLayout';
import { encode, useReport } from './adminApi';
import { agentUrl, businessUrl } from './AdminBusinesses';
import { BusinessScope, useBusinessFilter } from './AdminFilters';
import { Badge, Empty, format, labels, PageHeading, Pages, Report, Table } from './AdminUI';

export const requestUrl = (id, business) => '/admin/requests/' + encode(id)
  + (business ? '?business_id=' + encode(business) : '');

function ErrorsLabel({ errors = [] }) {
  return errors.length ? errors.map((error) => labels(error.category)).join(', ') : '—';
}

const traceColumns = [
  ['Request ID', (row) => <Link className="admin-link" to={requestUrl(row.request_id, row.business_id)}><code>{row.request_id}</code></Link>],
  ['Received UTC', (row) => format.time(row.occurred_at)], ['Channel', (row) => labels(row.channel)],
  ['Business', (row) => row.business_id ? <Link className="admin-link" to={businessUrl(row.business_id)}>{row.business_id}</Link> : '—'],
  ['Agent', (row) => row.agent_id ? <Link className="admin-link" to={agentUrl(row.agent_id, row.business_id)}>{row.agent_id}</Link> : '—'],
  ['Result', (row) => <Badge value={row.success ? 'successful' : 'failed'} />], ['Latency', (row) => format.ms(row.latency_ms)],
  ['Tokens', (row) => row.provider_call_count > row.totals.usage_missing ? format.number(row.totals.total_tokens) : '—'],
  ['Estimated API cost', (row) => format.usd(row.totals.estimated_cost_usd)],
  ['Errors', (row) => <ErrorsLabel errors={row.errors} />],
];

export function TraceTable({ endpoint = '/requests', business, range, errorsOnly = false, title = 'Request traces' }) {
  const [history, setHistory] = useState([null]);
  const report = useReport(endpoint, { ...range, business_id: business || undefined, cursor: history.at(-1) || undefined,
    limit: 20, errors_only: errorsOnly || undefined });
  return <Report report={report}>{(data) => <Table title={title} columns={traceColumns} rows={data.items}
    rowKey={(row) => row.request_id} empty="No matching traces in this date range."
    footer={history.length > 1 || data.next_cursor ? <div className="admin-pages">
      <span>Page {history.length}</span>
      <button className="admin-control" disabled={history.length <= 1} onClick={() => setHistory(history.slice(0, -1))}>Previous</button>
      <button className="admin-control" disabled={!data.next_cursor} onClick={() => setHistory([...history, data.next_cursor])}>Next</button>
    </div> : null} />}</Report>;
}

export function AdminRequests() {
  const range = useAdminWindow();
  const [business, setBusiness] = useBusinessFilter();
  const [params, setParams] = useSearchParams();
  const errorsOnly = params.get('errors_only') === 'true';
  const [query, setQuery] = useState('');
  const navigate = useNavigate();
  const key = [business, range.start, range.end, errorsOnly].join('|');

  function setErrorsOnly(checked) {
    const next = new URLSearchParams(params);
    if (checked) next.set('errors_only', 'true');
    else next.delete('errors_only');
    setParams(next);
  }

  function search(event) {
    event.preventDefault();
    navigate(requestUrl(query.trim().toLowerCase(), business));
  }

  return <>
    <PageHeading title="Request logs" description="Follow AI, widget, and indexing requests by their server-generated request ID." />
    <BusinessScope business={business} onChange={setBusiness} />
    <form className="admin-toolbar" onSubmit={search}>
      <label>Trace ID<input className="admin-control" type="search" required pattern="[0-9a-fA-F]{32}"
        title="A 32-character hexadecimal request ID" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <button className="admin-control" type="submit">Open trace</button>
    </form>
    <label className="admin-notice"><input type="checkbox" checked={errorsOnly}
      onChange={(event) => setErrorsOnly(event.target.checked)} /> Show requests with errors only</label>
    <TraceTable key={key} range={range} business={business} errorsOnly={errorsOnly} />
  </>;
}

const usageColumns = [
  ['Provider / model', (row) => <>{row.provider}<small className="admin-id">{row.model}</small></>],
  ['Provider reference', (row) => <code>{row.provider_request_id || row.provider_completion_id || '—'}</code>],
  ['Operation', (row) => labels(row.operation)], ['Input', (row) => format.number(row.input_tokens)],
  ['Output', (row) => format.number(row.output_tokens)], ['Cached input', (row) => format.number(row.cached_input_tokens)],
  ['Total', (row) => format.number(row.total_tokens)], ['Duration', (row) => format.ms(row.duration_ms)],
  ['First token', (row) => format.ms(row.first_token_ms)],
  ['Estimated API cost', (row) => format.usd(row.estimated_cost_nanos == null ? null : row.estimated_cost_nanos / 1e9)],
  ['Rate effective UTC', (row) => format.date(row.pricing?.effective)],
  ['Result', (row) => <Badge value={row.success ? 'successful' : 'failed'} />],
  ['Category', (row) => labels(row.error_category)],
];

function TraceSummary({ data }) {
  return <section className="admin-panel admin-detail-panel"><h2>Request metadata</h2>
    <dl className="admin-detail-list">
      <div><dt>Request ID</dt><dd><code>{data.request_id}</code></dd></div>
      <div><dt>Received UTC</dt><dd>{format.time(data.occurred_at)}</dd></div>
      <div><dt>Channel</dt><dd>{labels(data.channel)}</dd></div>
      <div><dt>Result</dt><dd><Badge value={data.success ? 'successful' : 'failed'} /></dd></div>
      <div><dt>HTTP status</dt><dd>{data.http_status ?? '—'}</dd></div>
      <div><dt>Business</dt><dd>{data.business_id ? <Link className="admin-link" to={businessUrl(data.business_id)}>{data.business_id}</Link> : '—'}</dd></div>
      <div><dt>Agent</dt><dd>{data.agent_id ? <Link className="admin-link" to={agentUrl(data.agent_id, data.business_id)}>{data.agent_id}</Link> : '—'}</dd></div>
      <div><dt>Conversation ID</dt><dd><code>{data.conversation_id || '—'}</code></dd></div>
      <div><dt>Deployment ID</dt><dd><code>{data.deployment_id || '—'}</code></dd></div>
      <div><dt>Total request latency</dt><dd>{format.ms(data.latency_ms)}</dd></div>
      <div><dt>Estimated provider API cost</dt><dd>{format.usd(data.totals.estimated_cost_usd)}</dd></div>
      <div><dt>Retrieved context tokens</dt><dd>{format.number(data.context_tokens)}</dd></div>
      <div><dt>Answer used retrieved context</dt><dd>{data.answer_used_context == null ? 'Unavailable' : data.answer_used_context ? 'Yes' : 'No'}</dd></div>
      <div><dt>Errors</dt><dd><ErrorsLabel errors={data.errors} /></dd></div>
      <div><dt>Feedback</dt><dd>{data.feedback.up} up · {data.feedback.down} down</dd></div>
    </dl>
  </section>;
}

function TraceRag({ retrievals }) {
  if (!retrievals.length) return <Empty>No retrieval was recorded for this request.</Empty>;
  return <>
    <Table title="Retrieval operations" rows={retrievals} columns={[
      ['Embedding model', (row) => row.embedding_model], ['Top-k', (row) => format.number(row.top_k)],
      ['Chunks', (row) => format.number(row.chunk_count)], ['Embedding', (row) => format.ms(row.embedding_ms)],
      ['Qdrant', (row) => format.ms(row.retrieval_ms)], ['Filter', (row) => row.filter_ok == null ? 'Unavailable' : row.filter_ok ? 'Passed' : 'Rejected results'],
      ['Result', (row) => <Badge value={row.complete ? 'successful' : 'failed'} />],
    ]} />
    <Table title="Retrieved chunks" rows={retrievals.flatMap((row) => row.hits)} columns={[
      ['Chunk ID', (row) => <code>{row.chunk_id || '—'}</code>],
      ['Document or knowledge ID', (row) => <code>{row.document_id || row.knowledge_entry_id || '—'}</code>],
      ['Similarity', (row) => row.score?.toFixed(4) || '—'],
    ]} />
  </>;
}

export function AdminRequestDetail() {
  const { requestId } = useParams();
  const [params] = useSearchParams();
  const [page, setPage] = useState(1);
  const business = params.get('business_id');
  const report = useReport('/requests/' + encode(requestId), { business_id: business || undefined, page });
  return <>
    <PageHeading title="Request trace" description="Execution stages and provider metadata for one request."
      breadcrumb={['/admin/requests' + (business ? '?business_id=' + encode(business) : ''), 'Request logs']} />
    <Report report={report}>{(data) => <>
      <TraceSummary data={data} />
      <section className="admin-panel admin-detail-panel"><h2>Execution timeline</h2>
        <ol className="admin-steps">
          {data.stages.map((stage, index) => <li key={index}>
            <strong>{labels(stage.name)}</strong><Badge value={stage.success ? 'successful' : 'failed'} />
            <span>{format.ms(stage.duration_ms)} · +{format.ms(stage.offset_ms)}
              {stage.error_category && ' · ' + labels(stage.error_category)}</span>
          </li>)}
        </ol>
      </section>
      {!!data.intelligence?.length && <Table title="Agent decisions" rows={data.intelligence} columns={[
        ['Decision', (row) => labels(row.decision)],
        ['Intent or tool', (row) => row.intents?.map(labels).join(', ') || (row.tool ? labels(row.tool) : '—')],
        ['Result', (row) => row.reason ? labels(row.reason) : row.success == null ? '—' : row.success ? 'Successful' : 'Failed'],
        ['Time', (row) => format.ms(row.duration_ms)],
      ]} />}
      <Table title="Provider operations" columns={usageColumns} rows={data.usage.items} rowKey={(row) => row.usage_id}
        footer={<Pages data={data.usage} onChange={setPage} />} />
      <TraceRag retrievals={data.retrievals} />
    </>}</Report>
  </>;
}
