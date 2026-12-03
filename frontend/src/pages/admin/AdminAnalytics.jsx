import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useAdminWindow } from './AdminLayout';
import { encode, useReport } from './adminApi';
import { agentUrl, businessUrl, DirectoryFilters, RagMetrics, RagSources, useDirectory } from './AdminBusinesses';
import { BusinessScope, useBusinessFilter } from './AdminFilters';
import { colors, PerformanceMetrics, UsageMetrics } from './AdminOverview';
import { TraceTable } from './AdminRequests';
import { Badge, Empty, format, labels, Metrics, NoTelemetry, PageHeading, Pages, Report, Table, Trend } from './AdminUI';

export function AdminAgents() {
  const [business, setBusiness] = useBusinessFilter();
  const directory = useDirectory('requests');
  const scope = [business, directory.query.start, directory.query.end].join('|');
  const [comparison, setComparison] = useState({ scope, rows: [] });
  const selected = comparison.scope === scope ? comparison.rows : [];
  const report = useReport('/agents', { ...directory.query, business_id: business || undefined });
  const idFor = (row) => row.business_id + ':' + row.id;
  const isSelected = (row) => selected.some((entry) => idFor(entry) === idFor(row));
  const toggle = (row) => {
    setComparison({ scope, rows: isSelected(row) ? selected.filter((entry) => idFor(entry) !== idFor(row)) : [...selected, row] });
  };

  const columns = [
    ['Compare', (row) => <input type="checkbox" checked={isSelected(row)} disabled={selected.length === 4 && !isSelected(row)}
      aria-label={`Compare ${row.name}`} onChange={() => toggle(row)} />],
    ['Agent', (row) => <><Link className="admin-link" to={agentUrl(row.id, row.business_id)}>{row.name}</Link><small className="admin-id">{row.id}</small></>],
    ['Business', (row) => <Link className="admin-link" to={businessUrl(row.business_id)}>{row.business_name || row.business_id}</Link>],
    ['Type', (row) => labels(row.agent_type)], ['Status', (row) => <Badge value={row.status} />],
    ['Conversations', (row) => format.number(row.conversation_count)], ['AI requests', (row) => format.number(row.requests)],
    ['Input', (row) => format.number(row.input_tokens)], ['Output', (row) => format.number(row.output_tokens)],
    ['Estimated API cost', (row) => format.usd(row.estimated_cost_usd)], ['Avg latency', (row) => format.ms(row.average_latency_ms)],
    ['Error rate', (row) => format.percent(row.error_rate)], ['Last activity UTC', (row) => format.time(row.last_activity)],
  ];

  return <>
    <PageHeading title="Agent analytics" description="Compare configured agents across request volume, token usage, estimated cost, and latency." />
    <BusinessScope business={business} onChange={(value) => { setBusiness(value); directory.update({}); setComparison({ scope, rows: [] }); }} />
    <DirectoryFilters {...directory.filters} update={directory.update} agent />
    <Report report={report}>{(data) => <Table title="Agent inventory" rows={data.items} columns={columns}
      rowKey={idFor} footer={<Pages data={data} onChange={(page) => directory.update({ page })} />} />}</Report>
    {selected.length > 0 && <Table title="Selected agents" rows={selected} rowKey={idFor}
      columns={columns.filter(([name]) => ['Compare', 'Agent', 'Business', 'AI requests', 'Input', 'Output',
        'Estimated API cost', 'Avg latency', 'Error rate'].includes(name))}
      footer={<div className="admin-pages"><span>Up to four agents</span><button className="admin-control" onClick={() => setComparison({ scope, rows: [] })}>Clear selection</button></div>} />}
  </>;
}

export function AdminAgentDetail() {
  const range = useAdminWindow();
  const { agentId } = useParams();
  const [business] = useBusinessFilter();
  const report = useReport(business ? '/agents/' + encode(agentId) + '/analytics' : null, { ...range, business_id: business });

  return <>
    <PageHeading title={report.data?.agent.name || 'Agent details'} description="Usage and performance for this agent."
      breadcrumb={['/admin/agents' + (business ? '?business_id=' + encode(business) : ''), 'Agent analytics']} />
    {!business ? <Empty>Open an agent from the inventory to select the business.</Empty> : <Report report={report}>{(data) => <>
      <section className="admin-panel admin-detail-panel"><h2>Agent profile</h2>
        <dl className="admin-detail-list">
          <div><dt>Agent ID</dt><dd><code>{data.agent.id}</code></dd></div>
          <div><dt>Business</dt><dd><Link className="admin-link" to={businessUrl(business)}>{business}</Link></dd></div>
          <div><dt>Type</dt><dd>{labels(data.agent.agent_type)}</dd></div>
          <div><dt>Status</dt><dd><Badge value={data.agent.status} /></dd></div>
        </dl>
      </section>
      {!data.has_telemetry ? <NoTelemetry /> : <>
        <UsageMetrics totals={data.totals} /><PerformanceMetrics totals={data.totals} />
        <Trend title="Agent requests" data={data.daily} series={[{ key: 'requests', label: 'Requests', color: colors[0] }]} />
      </>}
    </>}</Report>}
  </>;
}

export function AdminRag() {
  const range = useAdminWindow();
  const [business, setBusiness] = useBusinessFilter();
  const report = useReport('/rag/overview', { ...range, business_id: business || undefined });
  const key = [range.start, range.end, business].join('|');

  return <>
    <PageHeading title="RAG analytics" description="Inspect retrieval latency, empty results, knowledge usage, and evaluation coverage." />
    <BusinessScope business={business} onChange={setBusiness} />
    <Report report={report}>{(data) => <>
      {!data.has_telemetry && <NoTelemetry />}
      <RagMetrics totals={data.totals} indexingFailures={data.indexing_failures} />
      <div className="admin-chart-grid">
        <Trend title="Retrieval volume" data={data.daily} series={[
          { key: 'retrievals', label: 'Retrievals', color: colors[0] },
          { key: 'empty_retrievals', label: 'Zero results', color: colors[2] },
        ]} />
        <Trend title="Qdrant retrieval latency" data={data.daily} formatter={format.ms} series={[
          { key: 'average_retrieval_ms', label: 'Average', color: colors[0] },
          { key: 'p95_retrieval_ms', label: 'P95', color: colors[1] },
        ]} />
      </div>
      <RagSources data={data} />
      <div className="admin-chart-grid">
        <Table title="Retrievals by business" rows={data.by_business} rowKey={(row) => row.key} columns={[
          ['Business', (row) => <Link className="admin-link" to={businessUrl(row.key)}>{row.key}</Link>],
          ['Retrievals', (row) => format.number(row.retrievals)], ['Zero results', (row) => format.percent(row.empty_retrieval_rate)],
        ]} />
        <Table title="Retrievals by agent" rows={data.by_agent} rowKey={(row) => row.business_id + ':' + row.key} columns={[
          ['Agent', (row) => <Link className="admin-link" to={agentUrl(row.key, row.business_id)}>{row.key}</Link>],
          ['Retrievals', (row) => format.number(row.retrievals)], ['Zero results', (row) => format.percent(row.empty_retrieval_rate)],
        ]} />
      </div>
      <section className="admin-panel admin-detail-panel"><h2>Feedback and evaluation</h2>
        <p>Similarity describes vector distance in the index. Retrieval and answer quality require a labeled evaluation dataset.</p>
        <p>Feedback in range · {data.feedback.up} thumbs up · {data.feedback.down} thumbs down</p>
        {!data.evaluation_count ? <p>No evaluation observations have been recorded.</p> :
          <dl className="admin-detail-list">{Object.entries(data.evaluation).map(([metric, value]) => (
            <div key={metric}><dt>{labels(metric)}</dt><dd>{format.percent(value)}</dd></div>
          ))}</dl>}
      </section>
    </>}</Report>
    <TraceTable key={key} title="Retrieval request traces" endpoint="/rag/requests" business={business} range={range} />
  </>;
}

export function AdminUsage() {
  const range = useAdminWindow();
  const [business, setBusiness] = useBusinessFilter();
  const [group, setGroup] = useState('model');
  const scope = [business, range.start, range.end, group].join('|');
  const [pagination, setPagination] = useState({ scope, page: 1 });
  const page = pagination.scope === scope ? pagination.page : 1;
  const params = { ...range, business_id: business || undefined };
  const report = useReport('/usage', params);
  const groups = useReport('/usage/by-' + group, { ...params, page });
  const columns = [
    [group === 'model' ? 'Model' : labels(group), (row) => row.name || labels(row.key)],
    ['Provider calls', (row) => format.number(row.provider_calls)],
    ...(['business', 'agent'].includes(group) ? [['AI requests', (row) => format.number(row.requests)]] : []),
    ['Input', (row) => format.number(row.input_tokens)], ['Output', (row) => format.number(row.output_tokens)],
    ['Cached input', (row) => format.number(row.cached_input_tokens)], ['Embedding', (row) => format.number(row.embedding_tokens)],
    ['Estimated API cost', (row) => format.usd(row.estimated_cost_usd)], ['Missing usage', (row) => format.number(row.usage_missing)],
  ];
  return <>
    <PageHeading title="AI usage & costs" description="Compare actual provider usage and estimated costs by model, operation, business, agent, and period." />
    <BusinessScope business={business} onChange={setBusiness} />
    <Report report={report}>{(data) => !data.has_telemetry ? <NoTelemetry /> : <>
      <UsageMetrics totals={data.totals} />
      <Metrics items={[
        ['Generation API cost', format.usd(data.totals.generation_cost_usd)],
        ['Embedding API cost', format.usd(data.totals.embedding_cost_usd)],
        ['Total recorded tokens', format.number(data.totals.total_tokens), 'Cached tokens are already included in input'],
      ]} />
      <div className="admin-chart-grid">
        <Trend title="Daily provider cost" data={data.daily} formatter={format.usd} series={[
          { key: 'generation_cost_usd', label: 'Generation', color: colors[0] },
          { key: 'embedding_cost_usd', label: 'Embeddings', color: colors[1] },
        ]} />
        <Trend title="Daily tokens by operation family" data={data.daily} series={[
          { key: 'input_tokens', label: 'Input', color: colors[0] },
          { key: 'output_tokens', label: 'Output', color: colors[1] },
          { key: 'embedding_tokens', label: 'Embedding', color: colors[2] },
        ]} />
      </div>
      <Table title="Monthly usage in the selected range" rows={data.monthly} rowKey={(row) => row.month} columns={[
        ['Month UTC', (row) => row.month], ['Requests', (row) => format.number(row.requests)],
        ['Tokens', (row) => format.number(row.total_tokens)], ['Generation API cost', (row) => format.usd(row.generation_cost_usd)],
        ['Embedding API cost', (row) => format.usd(row.embedding_cost_usd)], ['Estimated total', (row) => format.usd(row.estimated_cost_usd)],
      ]} />
    </>}</Report>
    <label className="admin-toolbar">Group by<select className="admin-control" value={group}
      onChange={(event) => setGroup(event.target.value)}>
      <option value="model">Model</option><option value="operation">Operation</option>
      <option value="business">Business</option><option value="agent">Agent</option>
    </select></label>
    <Report report={groups}>{(data) => <Table title="Usage breakdown" rows={data.items} columns={columns}
      rowKey={(row) => (row.business_id || '') + row.key}
      footer={<Pages data={data} onChange={(next) => setPagination({ scope, page: next })} />} />}</Report>
  </>;
}
