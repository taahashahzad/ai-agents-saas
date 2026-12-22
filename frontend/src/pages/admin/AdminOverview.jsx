import { Link } from 'react-router-dom';
import { useAdminWindow } from './AdminLayout';
import { useReport } from './adminApi';
import { format, Metrics, NoTelemetry, PageHeading, Ranking, Report, Trend } from './AdminUI';

export const colors = ['#087f75', '#5249cf', '#ce6058'];

export function UsageMetrics({ totals }) {
  return <Metrics items={[
    ['AI requests', format.number(totals.requests), `${format.number(totals.successes)} successful · ${format.number(totals.failures)} failed`],
    ['Estimated provider API cost', format.usd(totals.estimated_cost_usd), 'Known provider usage and model rates'],
    ['Input tokens', format.number(totals.generation_usage_calls ? totals.input_tokens : null), 'Generation input, including cached tokens'],
    ['Output tokens', format.number(totals.generation_usage_calls ? totals.output_tokens : null), 'Generation output'],
    ['Cached input tokens', format.number(totals.cached_input_tokens), 'Reported subset of input tokens'],
    ['Embedding tokens', format.number(totals.embedding_usage_calls ? totals.embedding_tokens : null), 'Query and document embeddings'],
    ['Estimated cost per AI request', format.usd(totals.cost_per_request_usd), 'Excludes indexing costs'],
    ['Provider calls', format.number(totals.provider_calls), `${totals.usage_missing} missing usage · ${totals.unpriced_calls} missing pricing`],
  ]} />;
}

export function PerformanceMetrics({ totals }) {
  return <Metrics items={[
    ['Average response', format.ms(totals.average_latency_ms)],
    ['Median response', format.ms(totals.median_latency_ms), 'Histogram upper bound'],
    ['P95 response', format.ms(totals.p95_latency_ms), 'Histogram upper bound'],
    ['Error rate', format.percent(totals.error_rate)],
    ['Average time to first token', format.ms(totals.average_first_token_ms), 'Streaming model responses'],
    ['Average RAG retrieval', format.ms(totals.average_retrieval_ms)],
    ['Average embedding', format.ms(totals.average_embedding_ms)],
    ['Average model generation', format.ms(totals.average_generation_ms)],
  ]} />;
}

export function Trends({ data }) {
  return <div className="admin-chart-grid">
    <Trend title="AI requests over time" data={data.daily} series={[{ key: 'requests', label: 'Requests', color: colors[0] }]} />
    <Trend title="Estimated provider API cost" data={data.daily} formatter={format.usd}
      series={[{ key: 'estimated_cost_usd', label: 'Cost', color: colors[1] }]} />
    <Trend title="Generation token usage" data={data.daily}
      series={[{ key: 'input_tokens', label: 'Input', color: colors[0] }, { key: 'output_tokens', label: 'Output', color: colors[1] }]} />
    <Trend title="Request latency" data={data.daily} formatter={format.ms}
      series={[{ key: 'average_latency_ms', label: 'Average', color: colors[0] }, { key: 'p95_latency_ms', label: 'P95', color: colors[1] }]} />
    <Trend title="Successful and failed requests" data={data.daily}
      series={[{ key: 'successes', label: 'Successful', color: colors[0] }, { key: 'failures', label: 'Failed', color: colors[2] }]} />
  </div>;
}

function Revenue() {
  const report = useReport('/revenue');
  return <Report report={report}>{data => <section className="space-y-3">
    <h2 className="admin-section-title">Subscription revenue ? {data.mode === 'live' ? 'Live' : 'Sandbox'}</h2>
    <p className="text-sm text-slate-600">Current synced subscriptions across all dates. Estimated at list price before discounts, refunds, fees and tax. Scheduled cancellations are excluded from recurring revenue.</p>
    {!Object.keys(data.currencies).length && <p className="admin-empty">No active paid subscriptions synced yet.</p>}
    {Object.entries(data.currencies).map(([currency, row]) => {
      const money = new Intl.NumberFormat(undefined, { style: 'currency', currency, currencyDisplay: 'code' });
      return <Metrics key={currency} items={[
        ['Active subscriptions', row.active, Object.entries(row.plans).map(([plan, count]) => count + ' ' + plan).join(' / ')],
        ['Ending at renewal', row.canceling],
        ['Estimated MRR', money.format(row.annual_minor / 1200)],
        ['Estimated ARR', money.format(row.annual_minor / 100)],
      ]} />;
    })}
  </section>}</Report>;
}

export default function AdminOverview() {
  const window = useAdminWindow();
  const report = useReport('/overview', window);
  return <>
    <PageHeading title="Platform overview" description="Track businesses, AI usage, API spending, and request health." />
    <Revenue />
    <Report report={report}>{(data) => <>
      <section className="admin-overview-band">
        <div><h2>Business activity</h2><p>Current business counts with new registrations in your selected range.</p></div>
        <Link className="admin-control" to="/admin/businesses">View businesses</Link>
      </section>
      <Metrics items={[
        ['Registered businesses', format.number(data.business_counts.businesses)],
        ['Active businesses', format.number(data.business_counts.active_businesses)],
        ['Archived businesses', format.number(data.business_counts.archived_businesses)],
        ['Created in range', format.number(data.business_counts.created_businesses)],
        ['User profiles', format.number(data.business_counts.users)],
        ['Business memberships', format.number(data.business_counts.memberships)],
        ['Businesses with active agents', format.number(data.business_counts.businesses_with_active_agents)],
      ]} />
      {!data.has_telemetry ? <NoTelemetry /> : <>
        <h2 className="admin-section-title">Usage and spend</h2><UsageMetrics totals={data.totals} />
        <h2 className="admin-section-title">Performance</h2><PerformanceMetrics totals={data.totals} />
        {!!(data.totals.intelligence?.classified_turns || data.totals.intelligence?.duplicate_confirmations) && <>
          <h2 className="admin-section-title">Agent decisions</h2>
          <Metrics items={[
            ['Classified turns', format.number(data.totals.intelligence.classified_turns)],
            ['Completed turns', format.number(data.totals.intelligence.completed_turns), format.percent(data.totals.intelligence.turn_completion_rate)],
            ['Grounding fallbacks', format.number(data.totals.intelligence.grounding_fallbacks), format.percent(data.totals.intelligence.grounding_fallback_rate)],
            ['Tool errors', format.number(data.totals.intelligence.failed_tool_preparations)],
            ['Duplicate confirmations prevented', format.number(data.totals.intelligence.duplicate_confirmations)],
          ]} />
          <Ranking title="Detected intents" rows={Object.entries(data.totals.intelligence.intents).sort((a, b) => b[1] - a[1])}
            name={([intent]) => intent.replaceAll('_', ' ')} value={([, count]) => count} />
        </>}
        <Trends data={data} />
        <div className="admin-chart-grid">
          <Ranking title="Provider calls by model" rows={data.by_model.slice(0, 8)} name={(row) => row.key} value={(row) => row.provider_calls} />
          <Ranking title="AI requests by business" rows={data.by_business.filter((row) => row.requests).slice(0, 8)}
            name={(row) => row.name || row.key} value={(row) => row.requests} />
        </div>
      </>}
    </>}</Report>
  </>;
}
