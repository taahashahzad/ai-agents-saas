import { useCallback, useEffect, useRef, useState } from 'react';
import Button from '../Button';
import ErrorAlert from '../ErrorAlert';
import Modal from '../Modal';
import Spinner from '../Spinner';
import { getDoctorSchedule, updateDoctorSlot } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

const dateLabel = new Intl.DateTimeFormat(undefined, {
  weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC',
});
const statusLabels = {
  available: 'Available', booked: 'Booked online', manual: 'Booked', pending: 'Awaiting clinic confirmation',
  blocked: 'Overlaps a booking', past: 'Past',
};

export default function ClinicScheduleDialog({ businessId, doctor, canManage, onEdit, onClose, onReviewRequest }) {
  const [schedule, setSchedule] = useState(null);
  const [selectedDate, setSelectedDate] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState('');
  const requestId = useRef(0);

  const refresh = useCallback(async () => {
    const id = ++requestId.current;
    try {
      const next = await getDoctorSchedule(businessId, doctor.id);
      if (id !== requestId.current) return;
      setSchedule(next);
      setLoadError('');
    } catch (err) {
      if (id === requestId.current) setLoadError(getErrorMessage(err, 'Could not load the doctor’s schedule.'));
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [businessId, doctor.id]);

  useEffect(() => {
    refresh();
    const interval = window.setInterval(refresh, 60_000);
    window.addEventListener('focus', refresh);
    return () => {
      requestId.current += 1;
      window.clearInterval(interval);
      window.removeEventListener('focus', refresh);
    };
  }, [refresh]);

  const refreshAt = schedule?.refresh_at;
  useEffect(() => {
    if (!refreshAt) return undefined;
    const rollover = window.setTimeout(refresh, Math.max(0, Date.parse(refreshAt) - Date.now()));
    return () => window.clearTimeout(rollover);
  }, [refreshAt, refresh]);

  const day = schedule?.days.find((entry) => entry.date === selectedDate) || schedule?.days[0];

  async function markSlot(slot) {
    setBusy(slot.time);
    setActionError('');
    try {
      await updateDoctorSlot(businessId, doctor.id, { date: day.date, time: slot.time, booked: slot.status !== 'manual' });
    } catch (err) {
      setActionError(getErrorMessage(err, 'Could not update this appointment time.'));
    } finally {
      await refresh();
      setBusy('');
    }
  }

  return <Modal title={doctor.name} description="Next seven days" maxWidth="max-w-2xl" locked={Boolean(busy)}
    onClose={onClose} headerActions={canManage && (
      <Button variant="secondary" disabled={Boolean(busy)} onClick={onEdit}>Edit doctor</Button>
    )}>
    <div className="space-y-4">
      <ErrorAlert message={loadError} onRetry={refresh} />
      <ErrorAlert message={actionError} />
      {loading && <Spinner label="Loading appointments…" />}
      {schedule && day && <>
        <p className="text-sm text-slate-500">
          {doctor.duration_minutes ? `${doctor.duration_minutes} minutes per appointment · ` : ''}{schedule.timezone}
        </p>
        {!doctor.weekly_hours?.length && <p className="text-sm text-slate-600">
          Set weekly hours to generate new appointment times automatically.
        </p>}
        <div className="flex gap-2 overflow-x-auto p-1" role="group" aria-label="Appointment date">
          {schedule.days.map((entry) => (
            <Button key={entry.date} variant={entry.date === day.date ? 'primary' : 'secondary'}
              aria-pressed={entry.date === day.date} className="shrink-0 whitespace-nowrap" disabled={Boolean(busy)}
              onClick={() => { setSelectedDate(entry.date); setActionError(''); }}>
              {dateLabel.format(new Date(entry.date + 'T00:00:00Z'))}
            </Button>
          ))}
        </div>
        <p className="text-sm text-slate-500">
          {day.slots.length ? `${day.slots.filter((slot) => slot.status === 'available').length} available`
            : 'No appointment times for this day.'}
        </p>
        <ul className="divide-y divide-slate-200">
          {day.slots.map((slot) => (
            <li key={slot.time} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <div>
                <p className="text-sm font-medium tabular-nums text-slate-900">{slot.time}{slot.end && ` – ${slot.end}`}</p>
                <p className="text-xs text-slate-500">{statusLabels[slot.status]}</p>
              </div>
              {slot.request_id && onReviewRequest && (
                <Button variant="secondary" disabled={Boolean(busy)} onClick={() => onReviewRequest(slot.request_id)}>
                  Review request
                </Button>
              )}
              {canManage && ['available', 'manual', 'past'].includes(slot.status) && (
                <Button variant="secondary" disabled={Boolean(busy)} loading={busy === slot.time}
                  aria-label={`Mark ${slot.time} ${slot.status === 'manual' ? 'available' : 'booked'}`}
                  onClick={() => markSlot(slot)}>
                  {slot.status === 'manual' ? 'Mark available' : 'Mark booked'}
                </Button>
              )}
            </li>
          ))}
        </ul>
      </>}
    </div>
  </Modal>;
}
