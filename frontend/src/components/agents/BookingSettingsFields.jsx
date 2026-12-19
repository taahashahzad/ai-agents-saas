import Button from '../Button';
import { Toggle } from './RestaurantCatalogFields';
import DoctorHoursFields from './DoctorHoursFields';

const field = 'block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm';

export function Dates({ label, values = [], change }) {
  return <div className="space-y-2">
    <label className="block text-sm">{label}
      <input type="date" className={field} value="" onChange={e => {
        if (e.target.value) change([...new Set([...values, e.target.value])].sort());
      }} />
    </label>
    <div className="flex flex-wrap gap-1">{values.map(day =>
      <button type="button" className="rounded bg-slate-100 p-2 text-xs" key={day}
        onClick={() => change(values.filter(v => v !== day))}>{day} ×</button>)}</div>
  </div>;
}

function Rows({ title, rows, add, change, children }) {
  return <div className="space-y-3">
    {rows.map((row, i) => <div key={row.id || i} className="space-y-2 rounded-lg border p-3">
      {children(row, value => change(rows.map((v, j) => j === i ? value : v)))}
      <Button type="button" variant="ghost" onClick={() => change(rows.filter((_, j) => i !== j))}>Remove {title}</Button>
    </div>)}
    <Button type="button" variant="secondary" onClick={() => change([...rows, add()])}>Add {title}</Button>
  </div>;
}

function Choices({ options, values, change }) {
  return <div className="flex flex-wrap gap-3">{options.map(item =>
    <Toggle key={item.id} checked={values.includes(item.id)}
      onChange={v => change(v ? [...values, item.id] : values.filter(k => k !== item.id))}>{item.name}</Toggle>)}</div>;
}

function Fields({ row, update, specs }) {
  return <div className="grid gap-2 sm:grid-cols-2">{specs.map(([key, label, type = 'text', optional = false]) =>
    <label className="text-sm" key={key}>{label}
      <input className={field} type={type} required={!optional} min={type === 'number' ? 0 : undefined}
        value={row[key] ?? ''} onChange={e => update({ ...row, [key]: type === 'number'
          ? (e.target.value === '' ? null : Number(e.target.value)) : e.target.value })} />
    </label>)}</div>;
}

export function Services({ booking, doctors, update }) {
  return <>
    <Dates label="Add a clinic holiday" values={booking.holidays} change={holidays => update({ holidays })} />
    <h3 className="font-semibold">Services</h3>
    <p className="text-xs text-slate-600">When services are configured, every new appointment needs a service and an assigned doctor.</p>
    <Rows title="service" rows={booking.services || []} change={services => update({ services })}
      add={() => ({ id: crypto.randomUUID(), name: '', providers: [], duration_minutes: 30, buffer_minutes: 0,
        currency: 'PKR', approval: true, available: true })}>
      {(row, edit) => <>
        <Fields row={row} update={edit} specs={[
          ['name', 'Service'], ['description', 'Description', 'text', true], ['duration_minutes', 'Duration (min)', 'number'],
          ['buffer_minutes', 'Extra buffer (min)', 'number'], ['price_minor', 'Price in hundredths', 'number', true],
          ['currency', 'Currency code'], ['instructions', 'Preparation instructions', 'text', true],
        ]} />
        <p className="text-sm font-medium">Assigned doctors</p>
        <Choices options={doctors} values={row.providers} change={providers => edit({ ...row, providers })} />
        <Toggle checked={row.available} onChange={available => edit({ ...row, available })}>Available</Toggle>
        <Toggle checked={row.approval} onChange={approval => edit({ ...row, approval })}>Require clinic approval</Toggle>
      </>}
    </Rows>
  </>;
}

export function RestaurantRules({ draft, update }) {
  const change = (key) => value => update({ ...draft, [key]: value });
  return <>
    <Toggle checked={draft.dine_in_enabled} onChange={change('dine_in_enabled')}>Offer dine-in orders</Toggle>
    <Toggle checked={draft.scheduling_enabled} onChange={change('scheduling_enabled')}>Allow scheduled orders</Toggle>
    <Toggle checked={draft.manual_approval} onChange={change('manual_approval')}>Require reservation approval</Toggle>
    <Fields row={draft} update={update} specs={[
      ['minimum_minor', 'Minimum order (minor units)', 'number'], ['preparation_minutes', 'Preparation (min)', 'number'],
      ['tax_bps', 'Tax (100 = 1%)', 'number'], ['discount_bps', 'Discount (100 = 1%)', 'number'],
      ['duration_minutes', 'Reservation (min)', 'number'], ['buffer_minutes', 'Turnover (min)', 'number'],
      ['interval_minutes', 'Slot interval (min)', 'number'], ['max_party', 'Maximum party size', 'number'],
      ['advance_minutes', 'Minimum notice (min)', 'number'], ['advance_days', 'Days ahead', 'number'],
      ['cancellation_hours', 'Change deadline (hours before)', 'number'],
    ]} />
    <label className="block text-sm">Delivery zones (one per line, leave empty for unrestricted delivery)
      <textarea className={field} defaultValue={draft.delivery_zones.join('\n')}
        onChange={e => change('delivery_zones')(e.target.value.split('\n').map(s => s.trim()).filter(Boolean))} />
    </label>
    <Dates label="Add a closed date" values={draft.blocked_dates} change={change('blocked_dates')} />
    <DoctorHoursFields label="Opening hours" hours={draft.weekly_hours} timezone={draft.timezone} onChange={change('weekly_hours')} />
    <DoctorHoursFields label="Weekly closures" hours={draft.closures} timezone={draft.timezone} onChange={change('closures')} />
    <h3 className="font-semibold">Tables</h3>
    <p className="text-xs text-slate-600">Set tables and hours to generate slots. Individually configured slots take precedence.</p>
    <Rows title="table" rows={draft.tables} change={change('tables')}
      add={() => ({ id: crypto.randomUUID(), name: '', seats: 4, area: 'indoor', location: 'Main' })}>
      {(row, edit) => <>
        <Fields row={row} update={edit} specs={[['name', 'Table name'], ['location', 'Location'], ['seats', 'Seats', 'number']]} />
        <select className={field} aria-label="Seating" value={row.area} onChange={e => edit({ ...row, area: e.target.value })}>
          <option value="indoor">Indoor</option><option value="outdoor">Outdoor</option>
        </select>
      </>}
    </Rows>
    <Rows title="table combination" rows={draft.combinations} change={change('combinations')} add={() => []}>
      {(group, edit) => <Choices options={draft.tables} values={group} change={edit} />}
    </Rows>
  </>;
}
