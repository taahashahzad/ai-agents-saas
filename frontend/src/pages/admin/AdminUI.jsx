import { useId, useState } from 'react';
import { Link } from 'react-router-dom';
import ErrorAlert from '../../components/ErrorAlert';
import { TableSkeleton } from '../../components/Skeleton';

const digits = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 6 });
export const format = {
  number: (value) => value == null ? '—' : digits.format(value),
  usd: (value) => value == null ? '—' : value > 0 && value < 0.000001 ? '<$0.000001' : currency.format(value),
  ms: (value) => value == null ? '—' : `${digits.format(value)} ms`,
  percent: (value) => value == null ? '—' : `${digits.format(value * 100)}%`,
  date: (value) => value ? value.slice(0, 10) : '—',
  time: (value) => value ? `${value.slice(0, 10)} ${value.slice(11, 19)}` : '—',
};
export const labels = (value) => value ? value.split('_').join(' ') : '—';

export function PageHeading({ title, description, breadcrumb, children }) {
  return <header className="admin-heading">
    <div>{breadcrumb && <Link className="admin-link admin-breadcrumb" to={breadcrumb[0]}>{breadcrumb[1]}</Link>}
      <h1>{title}</h1><p>{description}</p></div>
    {children}
  </header>;
}

export function Report({ report, children }) {
  if (report.error) return <ErrorAlert message={report.error} onRetry={report.retry} />;
  if (!report.data) return <TableSkeleton rows={5} />;
  return children(report.data);
}

export function Empty({ children }) {
  return <div className="admin-empty">{children}</div>;
}

export function NoTelemetry() {
  return <Empty>No telemetry recorded for these dates. Monitoring starts when instrumentation is deployed and captures activity.</Empty>;
}

export function Metrics({ items }) {
  return <div className="admin-metrics">
    {items.map(([label, value, detail]) => <div className="admin-panel admin-metric" key={label}>
      <span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}
    </div>)}
  </div>;
}

export function Table({ title, columns, rows, rowKey, empty = 'No matching records.', footer }) {
  return <section className="admin-panel admin-table-panel">
    {title && <h2>{title}</h2>}
    {rows.length ? <div className="admin-table-scroll" tabIndex={0} role="region" aria-label={title || 'Results'}>
      <table aria-label={title || 'Results'}><thead><tr>
        {columns.map(([label]) => <th scope="col" key={label}>{label}</th>)}
      </tr></thead><tbody>
        {rows.map((row, index) => <tr key={rowKey ? rowKey(row) : index}>
          {columns.map(([label, cell]) => <td key={label}>{cell(row)}</td>)}
        </tr>)}
      </tbody></table>
    </div> : <Empty>{empty}</Empty>}
    {footer}
  </section>;
}

export function Pages({ data, onChange }) {
  const pages = Math.ceil(data.total / data.limit);
  if (pages <= 1) return null;
  return <div className="admin-pages">
    <span>Page {data.page} of {pages} · {format.number(data.total)} results</span>
    <button className="admin-control" disabled={data.page <= 1} onClick={() => onChange(data.page - 1)}>Previous</button>
    <button className="admin-control" disabled={data.page >= pages} onClick={() => onChange(data.page + 1)}>Next</button>
  </div>;
}

export function Badge({ value }) {
  const tone = ['active', 'successful', 'pass'].includes(value) ? 'good'
    : ['failed', 'archived'].includes(value) ? 'bad' : 'neutral';
  return <span className={`admin-badge admin-badge-${tone}`}>{labels(value)}</span>;
}

export function Trend({ title, data, series, formatter = format.number, empty = 'No recorded data for this metric.' }) {
  const id = useId();
  const [selected, setSelected] = useState(null);
  const w = 600, h = 162, inset = 18;
  const measured = series.flatMap(({ key }) => data.map((row) => row[key])).filter((value) => value != null);
  const max = Math.max(...measured, 0.000000001);
  const active = Math.min(selected ?? data.length - 1, data.length - 1);
  const x = (index) => data.length > 1 ? inset + index * (w - inset * 2) / (data.length - 1) : w / 2;
  const y = (value) => h - inset - value / max * (h - inset * 2);

  return <section className="admin-panel admin-chart" aria-labelledby={id}>
    <h2 id={id}>{title}</h2>
    {!measured.length ? <Empty>{empty}</Empty> : <>
      <div className="admin-chart-values">
        {series.map(({ key, label, color }) => <span key={key}>
          <i style={{ backgroundColor: color }} />{label} <strong>{formatter(data[active][key])}</strong>
        </span>)}
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} aria-hidden="true" preserveAspectRatio="none">
        {[0, .25, .5, .75, 1].map((mark) => <line key={mark} x1={inset} x2={w - inset}
          y1={y(max * mark)} y2={y(max * mark)} stroke="#e1e8ef" strokeDasharray={mark ? '4 5' : undefined} />)}
        <line x1={x(active)} x2={x(active)} y1={inset} y2={h - inset} stroke="#a3b4c7" strokeDasharray="3 4" />
        {series.map(({ key, color }) => {
          let drawing = false;
          const d = data.map((row, index) => {
            if (row[key] == null) { drawing = false; return ''; }
            const point = `${drawing ? 'L' : 'M'}${x(index)},${y(row[key])}`;
            drawing = true;
            return point;
          }).join(' ');
          return <g key={key}>
            <path d={d} fill="none" stroke={color} strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
            {data[active][key] != null && <circle cx={x(active)} cy={y(data[active][key])} r="4" fill={color} />}
          </g>;
        })}
      </svg>
      {data.length > 1 && <input className="admin-chart-range" type="range" min="0" max={data.length - 1}
        aria-label={`Explore dates in ${title}`} aria-valuetext={data[active].date}
        value={active} onChange={(event) => setSelected(Number(event.target.value))} />}
      <div className="admin-chart-dates"><span>{data[0].date}</span><strong>{data[active].date}</strong><span>{data.at(-1).date}</span></div>
    </>}
  </section>;
}

export function Ranking({ title, rows, name, value, formatter = format.number }) {
  const max = Math.max(1, ...rows.map(value));
  return <section className="admin-panel admin-ranking"><h2>{title}</h2>
    {!rows.length ? <Empty>No recorded data for these dates.</Empty> : <ol>
      {rows.map((row, index) => <li key={index}>
        <div><span>{name(row)}</span><strong>{formatter(value(row))}</strong></div>
        <div className="admin-ranking-track" aria-hidden="true"><i style={{ width: `${value(row) / max * 100}%` }} /></div>
      </li>)}
    </ol>}
  </section>;
}
