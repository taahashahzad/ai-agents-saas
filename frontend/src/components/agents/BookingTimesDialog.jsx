import Input from '../Input';
import OperationsListDialog from './OperationsListDialog';

const slotKey = (slot) => `${slot.date}T${slot.time.slice(0, 5)}`;

export default function BookingTimesDialog({ slots, timezone, ...dialogProps }) {
  const sorted = [...slots].sort((first, second) => slotKey(first).localeCompare(slotKey(second)));
  return <OperationsListDialog {...dialogProps}
    title="Table bookings" itemLabel="slot"
    emptyMessage="No table booking slots yet."
    entries={sorted} getKey={slotKey} canAdd={slots.length < 300}
    summarize={(slot) => ({
      name: `${slot.date} at ${slot.time.slice(0, 5)}`,
      value: `${slot.seats} seats`,
    })}
    createItem={() => ({ date: '', time: '', seats: '' })}
    renderFields={(slot, edit) => <div className="space-y-3">
      <p className="text-sm text-slate-500">Times use {timezone}.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Input id="booking-slot-date" label="Date" type="date" required value={slot.date} autoFocus={dialogProps.canManage}
          onChange={(event) => edit('date', event.target.value)} />
        <Input id="booking-slot-time" label="Start time" type="time" required value={slot.time.slice(0, 5)}
          onChange={(event) => edit('time', event.target.value)} />
        <Input id="booking-slot-seats" label="Total seats" type="number" min={1} max={1000}
          required value={slot.seats} onChange={(event) => edit('seats', event.target.value)} />
      </div>
    </div>}
  />;
}
