import { useState } from 'react';
import { Link } from 'react-router-dom';
import api from '../../api';
import ErrorAlert from '../../components/ErrorAlert';
import { getErrorMessage } from '../../utils/errors';
import { useAdminWindow } from './AdminLayout';
import { adminApi, useReport } from './adminApi';
import { agentUrl, businessUrl } from './AdminBusinesses';
import { BusinessScope, useBusinessFilter } from './AdminFilters';
import { colors, PerformanceMetrics } from './AdminOverview';
import { Empty, format, labels, Metrics, NoTelemetry, PageHeading, Report, Table, Trend } from './AdminUI';

const thresholdFields = [
  ['cost_usd', 'Estimated API cost (USD)', '0.01', format.usd],
  ['requests', 'AI request count', '1', format.number],
  ['error_rate', 'Error rate (%)', '0.01', format.percent],
  ['latency_ms', 'P95 response time (ms)', '1', format.ms],
  ['tokens', 'Token count', '1', format.number],
];
const thresholdByKey = Object.fromEntries(thresholdFields.map((field) => [field[0], field]));

export function AdminPerformance() {
  const range = useAdminWindow();
  const [business, setBusiness] = useBusinessFilter();
  const report = useReport('/performance', { ...range, business_id: business || undefined });
  return <>
    <PageHeading title="Performance" description="Track response latency and compare embedding, retrieval, and model-generation timings." />
    <BusinessScope business={business} onChange={setBusiness} />
    <Report report={report}>{(data) => !data.has_telemetry ? <NoTelemetry /> : <>
      <PerformanceMetrics totals={data.totals} />
      <div className="admin-chart-grid">
        <Trend title="End-to-end response latency" data={data.daily} formatter={format.ms} series={[
          { key: 'average_latency_ms', label: 'Average', color: colors[0] },
          { key: 'median_latency_ms', label: 'Median', color: colors[1] },
          { key: 'p95_latency_ms', label: 'P95', color: colors[2] },
        ]} />
        <Trend title="Stage latency" data={data.daily} formatter={format.ms} series={[
          { key: 'average_retrieval_ms', label: 'Retrieval', color: colors[0] },
          { key: 'average_embedding_ms', label: 'Embedding', color: colors[1] },
          { key: 'average_generation_ms', label: 'Generation', color: colors[2] },
        ]} />
        <Trend title="Time to first model token" data={data.daily} formatter={format.ms} series={[
          { key: 'average_first_token_ms', label: 'Average', color: colors[0] },
        ]} />
        <Trend title="AI request failure rate" data={data.daily} formatter={format.percent} series={[
          { key: 'error_rate', label: 'Failure rate', color: colors[2] },
        ]} />
      </div>
    </>}</Report>
  </>;
}

const errorColumns = [
  ['Category', (row) => labels(row.category)], ['Operation', (row) => labels(row.operation)],
  ['Business', (row) => row.business_id ? <Link className="admin-link" to={businessUrl(row.business_id)}>{row.business_id}</Link> : 'Unattributed'],
  ['Occurrences', (row) => format.number(row.count)],
];
const errorAgentColumns = [...errorColumns.slice(0, 3),
  ['Agent', (row) => <Link className="admin-link" to={agentUrl(row.agent_id, row.business_id)}>{row.agent_id}</Link>], errorColumns[3]];

export function AdminErrors() {
  const range = useAdminWindow();
  const [business, setBusiness] = useBusinessFilter();
  const params = { ...range, business_id: business || undefined };
  const errors = useReport('/errors', params);
  const alerts = useReport('/alerts', params);
  const logged = new URLSearchParams({ errors_only: 'true', ...(business ? { business_id: business } : {}) });

  return <>
    <PageHeading title="Errors & alerts" description="Identify failure patterns and review threshold breaches in the selected dates.">
      <Link className="admin-control" to="/admin/settings">Configure alerts</Link>
    </PageHeading>
    <BusinessScope business={business} onChange={setBusiness} />
    <Report report={alerts}>{(data) => <Table title="Threshold breaches" rows={data.alerts} rowKey={(row) => row.metric}
      empty={Object.values(data.thresholds).some((value) => value != null)
        ? 'No configured thresholds were exceeded in this range.' : 'No alert thresholds have been configured.'}
      columns={[
        ['Metric', (row) => thresholdByKey[row.metric][1]],
        ['Observed', (row) => thresholdByKey[row.metric][3](row.value)],
        ['Threshold', (row) => thresholdByKey[row.metric][3](row.threshold)],
      ]} />}</Report>
    <Report report={errors}>{(data) => <>
      <Trend title="Error events over time" data={data.daily} series={[{ key: 'errors', label: 'Errors', color: colors[2] }]} />
      <div><Link className="admin-link" to={'/admin/requests?' + logged.toString()}>Open requests with errors</Link></div>
      <Table title="Errors by business and operation" rows={data.groups} columns={errorColumns} />
      <Table title="Errors by agent" rows={data.by_agent} columns={errorAgentColumns} />
    </>}</Report>
  </>;
}

function ThresholdForm({ thresholds, onSaved }) {
  const [values, setValues] = useState(() => Object.fromEntries(
    thresholdFields.map(([key]) => [key, thresholds[key] == null ? ''
      : key === 'error_rate' ? Number((thresholds[key] * 100).toFixed(6)) : thresholds[key]]),
  ));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setSaved(false);
    try {
      const body = Object.fromEntries(Object.entries(values).map(([key, value]) => [key,
        value === '' ? null : key === 'error_rate' ? Number(value) / 100 : Number(value)]));
      const { data } = await api.put(adminApi + '/settings/alerts', body);
      onSaved(data.thresholds);
      setSaved(true);
    } catch (failure) {
      setError(getErrorMessage(failure));
    } finally {
      setSaving(false);
    }
  }

  return <>
    <ErrorAlert message={error} />
    <form onSubmit={save} className="admin-settings-form">
      {thresholdFields.map(([key, label, step]) => <label key={key}>{label}
        <input className="admin-control" type="number" min={step} step={step}
          max={key === 'error_rate' ? '100' : undefined}
          placeholder="Disabled" value={values[key]} onChange={(event) => {
            setValues({ ...values, [key]: event.target.value });
            setSaved(false);
          }} />
      </label>)}
      <div className="admin-form-actions">
        <button type="submit" className="admin-control admin-primary" disabled={saving}>{saving ? 'Saving…' : 'Save alert thresholds'}</button>
        {saved && <span className="admin-notice" role="status">Thresholds saved.</span>}
      </div>
    </form>
  </>;
}

export function AdminSettings() {
  const report = useReport('/settings');
  const [thresholds, setThresholds] = useState(null);
  return <>
    <PageHeading title="Platform settings" description="Manage alert thresholds and review retention, reporting, and effective-dated provider pricing." />
    <Report report={report}>{(data) => <>
      <Metrics items={[
        ['Telemetry', data.telemetry_enabled ? 'Enabled' : 'Disabled'],
        ['Telemetry retention', `${data.retention_days} days`, 'Expired records are removed by the standalone cleanup job'],
        ['Reporting timezone', data.reporting_timezone],
        ['Writer queue', format.number(data.writer?.pending), 'Pending in this API process'],
        ['Writer drops and failures', format.number(data.writer ? data.writer.dropped + data.writer.failed : null), 'Since this API process started'],
      ]} />
      <section className="admin-panel admin-detail-panel">
        <h2>Alert thresholds</h2><p>Thresholds apply to totals in the date range and business scope selected in Errors & alerts. Leave a field blank to disable it.</p>
        <ThresholdForm thresholds={thresholds || data.thresholds} onSaved={setThresholds} />
      </section>
      {!data.pricing_available ? <Empty>Provider pricing configuration could not be loaded.</Empty> : <Table title="Provider rates per million tokens in USD"
        rows={data.pricing} rowKey={(row) => row.provider + row.model + row.effective} columns={[
          ['Provider', (row) => row.provider], ['Model', (row) => row.model], ['Effective UTC', (row) => format.date(row.effective)],
          ['Input', (row) => format.usd(row.input)], ['Cached input', (row) => format.usd(row.cached)],
          ['Output', (row) => format.usd(row.output)], ['Embedding', (row) => format.usd(row.embedding)],
        ]} />}
    </>}</Report>
  </>;
}
