import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useAdminWindow } from './AdminLayout';
import { encode, useDebouncedSearch, useReport } from './adminApi';
import { PerformanceMetrics, Trends, UsageMetrics } from './AdminOverview';
import { Badge, format, labels, Metrics, NoTelemetry, PageHeading, Pages, Report, Table } from './AdminUI';

export const businessUrl = (id) => '/admin/businesses/' + encode(id);
export const agentUrl = (id, business) => '/admin/agents/' + encode(id) + '?business_id=' + encode(business);

export function DirectoryFilters({ search, status, sort, update, agent = false }) {
  return <div className="admin-toolbar">
    <label>Search<input className="admin-control" type="search" value={search}
      placeholder={agent ? 'Agent, ID, or business' : 'Business name or ID'} onChange={(e) => update({ search: e.target.value })} /></label>
    <label>Status<select className="admin-control" value={status} onChange={(e) => update({ status: e.target.value })}>
      <option value="">All statuses</option><option value="active">Active</option>
      {agent && <><option value="draft">Draft</option><option value="inactive">Inactive</option></>}
      {!agent && <option value="archived">Archived</option>}
    </select></label>
    <label>Sort by<select className="admin-control" value={sort} onChange={(e) => update({ sort: e.target.value })}>
      <option value="name">Name</option><option value="created_at">Newest created</option><option value="requests">Most AI requests</option>
      <option value="estimated_cost_usd">Highest estimated cost</option><option value="total_tokens">Most tokens</option>
      <option value="average_latency_ms">Highest average latency</option><option value="last_activity">Most recent activity</option>
    </select></label>
  </div>;
}

export function useDirectory(defaultSort = 'name') {
  const range = useAdminWindow();
  const rangeKey = range.start + range.end;
  const [filters, setFilters] = useState({ page: 1, search: '', status: '', sort: defaultSort, rangeKey });
  const search = useDebouncedSearch(filters.search.trim());
  const page = filters.rangeKey === rangeKey ? filters.page : 1;
  const update = (values) => setFilters((previous) => ({ ...previous, page: 1, rangeKey, ...values }));
  return {
    filters, page, update,
    query: { ...range, page, limit: 20, search,
      status: filters.status || undefined, sort: filters.sort },
  };
}

function Person({ person }) {
  return <><strong className="font-semibold">{person.name || person.email || person.uid || '—'}</strong>
    {person.name && person.email && <small className="admin-id">{person.email}</small>}</>;
}

const businessColumns = [
  ['Business', (row) => <><Link className="admin-link" to={businessUrl(row.id)}>{row.name}</Link><small className="admin-id">{row.id}</small></>],
  ['Owner', (row) => <Person person={row.owner} />], ['Created UTC', (row) => format.date(row.created_at)],
  ['Status', (row) => <Badge value={row.status} />], ['Agents', (row) => format.number(row.agent_count)],
  ['Conversations', (row) => format.number(row.conversation_count)], ['AI requests', (row) => format.number(row.requests)],
  ['Tokens', (row) => format.number(row.total_tokens)], ['Estimated cost', (row) => format.usd(row.estimated_cost_usd)],
  ['Avg response', (row) => format.ms(row.average_latency_ms)], ['Last activity UTC', (row) => format.time(row.last_activity)],
];

export function AdminBusinesses() {
  const directory = useDirectory();
  const report = useReport('/businesses', directory.query);
  return <>
    <PageHeading title="Businesses" description="Compare every registered business by activity, token consumption, and estimated provider cost." />
    <DirectoryFilters {...directory.filters} update={directory.update} />
    <Report report={report}>{(data) => <Table title="Business inventory" columns={businessColumns} rows={data.items}
      rowKey={(row) => row.id} footer={<Pages data={data} onChange={(page) => directory.update({ page })} />} />}</Report>
  </>;
}

export function RagMetrics({ totals, indexingFailures }) {
  return <Metrics items={[
    ['Retrievals', format.number(totals.retrievals), `${format.number(totals.retrieval_failures)} failed`],
    ['Average chunks', format.number(totals.average_chunks), 'Completed retrievals'],
    ['Zero-result rate', format.percent(totals.empty_retrieval_rate), 'Completed retrievals'],
    ['Average retrieval', format.ms(totals.average_retrieval_ms)],
    ['Median retrieval', format.ms(totals.median_retrieval_ms), 'Histogram upper bound'],
    ['P95 retrieval', format.ms(totals.p95_retrieval_ms), 'Histogram upper bound'],
    ['Indexing failures', format.number(indexingFailures)],
  ]} />;
}

export function RagSources({ data }) {
  return <div className="admin-chart-grid">
    <Table title="Similarity score distribution" rows={data.totals.similarity_distribution.filter((row) => row.count > 0)}
      rowKey={(row) => row.from} empty="No similarity scores in this range."
      columns={[['Score range', (row) => `${row.from.toFixed(1)} to ${row.to.toFixed(1)}`],
        ['Chunks', (row) => format.number(row.count)]]} />
    <Table title="Most retrieved knowledge sources" rows={data.sources} rowKey={(row) => row.business_id + ':' + row.key}
      empty="No document or knowledge entry IDs recorded."
      columns={[['Source ID', (row) => <><code>{row.key}</code><small className="admin-id">{row.business_id}</small></>],
        ['Chunks retrieved', (row) => format.number(row.hits)]]} />
  </div>;
}

export function AdminBusinessDetail() {
  const { businessId } = useParams();
  const range = useAdminWindow();
  const [page, setPage] = useState(1);
  const base = '/businesses/' + encode(businessId);
  const info = useReport(base, { page });
  const report = useReport(base + '/analytics', range);
  const agents = useReport('/agents', { ...range, business_id: businessId, limit: 100 });
  const agentNames = Object.fromEntries((agents.data?.items || []).map((row) => [row.id, row.name]));
  const scoped = '?business_id=' + encode(businessId);

  return <>
    <PageHeading title={info.data?.name || 'Business details'} breadcrumb={['/admin/businesses', 'All businesses']}
      description="Business inventory and activity scoped to this business." />
    <Report report={info}>{(business) => <>
      <section className="admin-panel admin-detail-panel"><h2>Business profile</h2><dl className="admin-detail-list">
        <div><dt>Business ID</dt><dd><code>{business.id}</code></dd></div>
        <div><dt>Owner</dt><dd><Person person={business.owner} /></dd></div>
        <div><dt>Type</dt><dd>{labels(business.business_type)}</dd></div>
        <div><dt>Status</dt><dd><Badge value={business.status} /></dd></div>
        <div><dt>Created UTC</dt><dd>{format.date(business.created_at)}</dd></div>
        <div><dt>Agent and conversation inventory</dt><dd>{business.agent_count} agents · {business.conversation_count} conversations</dd></div>
      </dl></section>
      <div className="admin-toolbar">
        <Link className="admin-control" to={'/admin/usage' + scoped}>Usage & costs</Link>
        <Link className="admin-control" to={'/admin/agents' + scoped}>Agents</Link>
        <Link className="admin-control" to={'/admin/rag' + scoped}>RAG analytics</Link>
        <Link className="admin-control" to={'/admin/requests' + scoped}>Request logs</Link>
      </div>
      <Table title="Members" rows={business.members.items} rowKey={(row) => row.uid} columns={[
        ['Member', (row) => <>{row.email || row.uid}<small className="admin-id">{row.uid}</small></>],
        ['Role', (row) => <Badge value={row.role} />], ['Joined UTC', (row) => format.date(row.joined_at)],
      ]} footer={<Pages data={business.members} onChange={setPage} />} />
    </>}</Report>
    <Report report={report}>{(data) => data.has_telemetry ? <>
      <h2 className="admin-section-title">AI usage and performance</h2>
      <UsageMetrics totals={data.totals} />
      <Metrics items={[
        ['Observed conversations', format.number(data.observed_conversations), 'Distinct conversations in the selected dates'],
        ['Estimated API cost per conversation', format.usd(data.cost_per_conversation_usd), 'Provider calls linked to conversations'],
        ['Most used agent', data.top_agent ? agentNames[data.top_agent.key] || data.top_agent.key : '—'],
      ]} />
      <PerformanceMetrics totals={data.totals} />
      <Trends data={data} />
      <Table title="Usage by agent" rows={data.agents} rowKey={(row) => row.key} columns={[
        ['Agent', (row) => <Link className="admin-link" to={agentUrl(row.key, businessId)}>{agentNames[row.key] || row.key}</Link>],
        ['Requests', (row) => format.number(row.requests)], ['Tokens', (row) => format.number(row.total_tokens)],
        ['Estimated API cost', (row) => format.usd(row.estimated_cost_usd)], ['Failed', (row) => format.number(row.failures)],
      ]} />
      <h2 className="admin-section-title">Knowledge retrieval</h2>
      <RagMetrics totals={data.totals} indexingFailures={data.indexing_failures} />
      <RagSources data={data} />
      <p className="admin-notice">Feedback in range · {data.feedback.up} thumbs up · {data.feedback.down} thumbs down</p>
    </> : <NoTelemetry />}</Report>
  </>;
}
