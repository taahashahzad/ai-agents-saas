import { useState } from 'react';
import Button from '../Button';
import Modal from '../Modal';
import ErrorAlert from '../ErrorAlert';

const field = 'rounded-lg border border-slate-300 px-3 py-2 text-sm min-w-0';
const today = new Date();
const dayKey = day => [day.getFullYear(), day.getMonth() + 1, day.getDate()].map(n => String(n).padStart(2, '0')).join('-');

export function Calendar({ rows, view, open, dates, tables }) {
  const [anchor, setAnchor] = useState(dayKey(today));
  const start = new Date(anchor + 'T12:00');
  if (view === 'Month') start.setDate(1);
  if (view === 'Week') start.setDate(start.getDate() - (start.getDay() + 6) % 7);
  const days = view === 'Day' ? 1 : view === 'Week' ? 7 : new Date(start.getFullYear(), start.getMonth() + 1, 0).getDate();
  function move(delta) {
    if (view === 'Month') start.setMonth(start.getMonth() + delta);
    else start.setDate(start.getDate() + days * delta);
    setAnchor(dayKey(start));
  }
  return <section className="space-y-3">
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="secondary" onClick={() => move(-1)}>Previous</Button>
      <input aria-label="Calendar date" className={field} type="date" value={anchor} onChange={e => e.target.value && setAnchor(e.target.value)} />
      <Button variant="secondary" onClick={() => move(1)}>Next</Button>
    </div>
    <p className="text-xs text-slate-500">Booking times use the business timezone. {tables.length > 0 &&
      tables.map(t => t.name + ' (' + t.seats + ' seats)').join(' · ')}</p>
    <div className={days === 1 ? '' : 'grid gap-1 sm:grid-cols-3 xl:grid-cols-7'}>
      {Array.from({ length: days }, (_, i) => {
        const day = new Date(start);
        day.setDate(start.getDate() + i);
        const key = dayKey(day);
        const items = rows.filter(r => dates(r) === key).sort((a,b) => (a.details.time || '').localeCompare(b.details.time || ''));
        return <div className="min-h-24 space-y-1 rounded-lg border p-2" key={key}>
          <h4 className="text-xs font-semibold">{day.toLocaleDateString(undefined, { weekday:'short', day:'numeric', month:'short' })}</h4>
          {items.map(r => <button key={r.id} type="button" onClick={() => open(r.id)}
            className="block w-full break-words rounded bg-indigo-50 p-1 text-left text-xs text-indigo-900 hover:bg-indigo-100">
            {(r.details.time || r.details.requested_time)?.slice(0,5)} {r.details.name || 'Order'} · {r.details.resource_name || (r.details.guests ? r.details.guests + ' guests' : r.details.fulfillment)} · {r.status.replace('_',' ')}
          </button>)}
        </div>;
      })}
    </div>
  </section>;
}

export function ManualBooking({ settings, clinic, save, close, busy, error }) {
  const [id] = useState(() => crypto.randomUUID().replaceAll('-', ''));
  const [service, setService] = useState('');
  const providers = settings.services?.find(s => s.id === service)?.providers;
  return <Modal title={clinic ? 'New appointment' : 'New reservation'} onClose={close} locked={busy}>
    <form className="grid gap-3" onSubmit={e => {
      e.preventDefault();
      const booking = Object.fromEntries(new FormData(e.currentTarget));
      if (!clinic) booking.guests = Number(booking.guests);
      save({ id, booking });
    }}>
      <p className="text-sm">Times in {settings.timezone}. Current availability and approval rules apply.</p>
      <input className={field} name="name" aria-label="Customer name" placeholder="Customer name" required maxLength={100} />
      <input className={field} name="contact_number" aria-label="Contact number" placeholder="Contact number" required />
      {clinic && settings.services.length > 0 && <select className={field} aria-label="Service" name="service"
        required value={service} onChange={e => setService(e.target.value)}>
        <option value="">Select service</option>
        {settings.services.filter(s => s.available).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>}
      {clinic ? <select name="resource" className={field} aria-label="Doctor" required>
        {settings.resources.filter(r => !providers || providers.includes(r.id)).map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select> : <input className={field} name="guests" aria-label="Guests" placeholder="Guests" type="number" min="1" required />}
      <input className={field} type="date" name="date" aria-label="Date" required />
      <input className={field} type="time" name="time" aria-label="Time" required />
      <input className={field} name="notes" aria-label="Logistics" placeholder="Logistics only" maxLength={500} />
      <ErrorAlert message={error} />
      <Button type="submit" loading={busy}>Create booking</Button>
    </form>
  </Modal>;
}

export function StaffActions({ request, save, busy, labels, clinic }) {
  return <fieldset disabled={busy} className="space-y-3 border-t pt-3">
    <div className="flex flex-wrap gap-2">{request.transitions.filter(status => !clinic || status !== 'confirmed').map(status =>
      <Button key={status} variant={status === 'cancelled' ? 'danger' : 'secondary'} onClick={() => {
        if (['cancelled','no_show','completed'].includes(status) && !window.confirm('Set status to ' + labels[status] + '?')) return;
        save({ status });
      }}>{status === 'cancelled' ? 'Cancel request' : labels[status]}</Button>)}</div>
    {request.details.date && ['pending','confirmed'].includes(request.status) && <form className="flex flex-wrap gap-2"
      onSubmit={e => { e.preventDefault(); save(Object.fromEntries(new FormData(e.currentTarget))); }}>
      <input className={field} type="date" name="day" aria-label="New date" defaultValue={request.details.date} required />
      <input className={field} type="time" name="at" aria-label="New time" defaultValue={request.details.time.slice(0,5)} required />
      <Button type="submit" variant="secondary">Reschedule</Button>
    </form>}
    <form className="flex gap-2" onSubmit={e => {
      e.preventDefault();
      save({ note: new FormData(e.currentTarget).get('note') });
    }}>
      <input className={field + ' flex-1'} name="note" aria-label="Staff note" placeholder="Private staff note" maxLength={500} required />
      <Button type="submit" variant="secondary">Add note</Button>
    </form>
  </fieldset>;
}
