import { useEffect, useState } from 'react';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Input from '../Input';
import Modal from '../Modal';
import Notice from '../Notice';
import Spinner from '../Spinner';
import ClinicScheduleDialog from './ClinicScheduleDialog';
import { Dates, Services } from './BookingSettingsFields';
import DoctorHoursFields from './DoctorHoursFields';
import { getOperations, saveOperations } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

export default function ClinicOperations({ businessId, canManage, onReviewRequest }) {
  const [settings, setSettings] = useState(null);
  const [editor, setEditor] = useState(null);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    getOperations(businessId, 'clinic')
      .then((value) => { if (active) setSettings(value); })
      .catch((err) => { if (active) setError(getErrorMessage(err, 'Could not load clinic settings.')); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [businessId, attempt]);

  function open(view) {
    setError('');
    setEditor(view);
  }

  function openDoctor(doctor) {
    open({
      doctor: doctor || { id: crypto.randomUUID(), name: '', description: '', duration_minutes: 30, weekly_hours: [] },
      isNew: !doctor,
    });
  }

  function backFromDoctor() {
    open(editor.isNew ? null : { scheduleId: editor.doctor.id });
  }

  async function persist(payload, message) {
    setSaving(true);
    setError('');
    setNotice('');
    try {
      setSettings(await saveOperations(businessId, 'clinic', payload));
      setNotice(message);
      return true;
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save clinic settings.'));
      return false;
    } finally {
      setSaving(false);
    }
  }

  function editDoctor(field, value) {
    setEditor((current) => ({ ...current, doctor: { ...current.doctor, [field]: value } }));
  }

  async function saveDoctor(event) {
    event.preventDefault();
    const doctor = { ...editor.doctor, duration_minutes: Number(editor.doctor.duration_minutes ?? 30) };
    if (!doctor.weekly_hours?.length) {
      setError('Choose at least one day of availability.');
      return;
    }
    const resources = editor.isNew ? [...settings.resources, doctor]
      : settings.resources.map((entry) => entry.id === doctor.id ? doctor : entry);
    if (await persist({ ...settings, resources }, editor.isNew ? 'Doctor added.' : 'Doctor updated.')) {
      if (editor.isNew) setQuery('');
      open({ scheduleId: doctor.id });
    }
  }

  async function removeDoctor() {
    const { id } = editor.doctor;
    const resources = settings.resources.filter((entry) => entry.id !== id);
    const slots = settings.slots.filter((slot) => slot.resource_id !== id);
    const enabled = settings.enabled && (slots.length > 0 || resources.some((entry) => entry.weekly_hours?.length));
    if (await persist({ ...settings, slots, resources, enabled }, 'Doctor removed.')) open(null);
  }

  if (loading) return <Spinner label="Loading clinic operations…" />;
  if (!settings) return <ErrorAlert message={error} onRetry={() => {
    setLoading(true);
    setError('');
    setAttempt((current) => current + 1);
  }} />;

  const doctor = editor?.doctor;
  const scheduledDoctor = settings.resources.find((entry) => entry.id === editor?.scheduleId);
  const search = query.trim().toLowerCase();
  const matches = settings.resources.filter(({ name, description }) =>
    [name, description].join(' ').toLowerCase().includes(search));
  return <div className="space-y-4">
    {notice && <Notice onDismiss={() => setNotice('')}>{notice}</Notice>}
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Doctors</h2>
          <p className="text-sm text-slate-500">{settings.enabled ? 'Agent appointments are on' : 'Agent appointments are off'}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => open({
            booking: { services: settings.services, holidays: settings.holidays, enabled: settings.enabled, timezone: settings.timezone },
          })}>Booking settings</Button>
          {canManage && <Button onClick={() => openDoctor()}>Add doctor</Button>}
        </div>
      </div>
      {settings.resources.length > 0 && <Input id="clinic-doctor-search" type="search" label="Search doctors"
        value={query} onChange={(event) => setQuery(event.target.value)} />}
      {matches.length === 0 && <p className="text-sm text-slate-500">
        {settings.resources.length ? 'No matching doctors.' : 'Add a doctor to set their appointment times.'}
      </p>}
      <ul className="divide-y divide-slate-200">
        {matches.map((entry) => (
          <li key={entry.id}>
            <button type="button" className="flex w-full flex-wrap items-center justify-between gap-2 rounded-md px-3 py-3 text-left hover:bg-slate-50"
              onClick={() => open({ scheduleId: entry.id })}>
              <span>
                <span className="block font-medium text-slate-900">{entry.name}</span>
                {entry.description && <span className="text-sm text-slate-600">{entry.description}</span>}
              </span>
              <span className="text-sm text-indigo-700">View schedule</span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
    {scheduledDoctor && <ClinicScheduleDialog key={scheduledDoctor.id} businessId={businessId} doctor={scheduledDoctor}
      canManage={canManage} onClose={() => open(null)} onEdit={() => openDoctor(scheduledDoctor)}
      onReviewRequest={onReviewRequest}
    />}
    {doctor && <Modal key={editor.removing ? 'remove-doctor' : doctor.id}
      title={editor.removing ? 'Remove doctor?' : editor.isNew ? 'Add doctor' : 'Edit doctor'}
      onClose={backFromDoctor} locked={saving} maxWidth="max-w-2xl">
      {editor.removing ? (
        <div className="space-y-4">
          <p className="break-words text-sm text-slate-600">Remove {doctor.name} and their available appointment times?</p>
          <ErrorAlert message={error} />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" disabled={saving} onClick={() => open({ ...editor, removing: false })}>Cancel</Button>
            <Button variant="danger" loading={saving} onClick={removeDoctor}>Remove doctor</Button>
          </div>
        </div>
      ) : (
        <form className="space-y-4" onSubmit={saveDoctor}>
          <fieldset disabled={saving || !canManage} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Input id="doctor-name" label="Doctor name" value={doctor.name} required maxLength={100} autoFocus
                onChange={(event) => editDoctor('name', event.target.value)} />
              <Input id="doctor-specialty" label="Specialty" value={doctor.description} required maxLength={160}
                onChange={(event) => editDoctor('description', event.target.value)} />
              <Input id="doctor-duration" label="Appointment length (minutes)" type="number" min={1} max={480}
                required value={doctor.duration_minutes ?? 30} onChange={(event) => editDoctor('duration_minutes', event.target.value)} />
            </div>
            <Input id="doctor-location" label="Location" value={doctor.location || ''} onChange={e => editDoctor('location', e.target.value)} />
            <Input id="doctor-buffer" type="number" min="0" max="120" label="Buffer (min)" value={doctor.buffer_minutes ?? 0}
              onChange={e => editDoctor('buffer_minutes', Number(e.target.value))} />
            <Dates label="Add a leave date" values={doctor.leave} change={days => editDoctor('leave', days)} />
            <DoctorHoursFields label="Weekly breaks" hours={doctor.breaks || []} timezone={settings.timezone}
              onChange={hours => editDoctor('breaks', hours)} />
            <DoctorHoursFields hours={doctor.weekly_hours || []} timezone={settings.timezone}
              onChange={(hours) => editDoctor('weekly_hours', hours)} />
          </fieldset>
          <ErrorAlert message={error} />
          <div className="flex flex-wrap justify-end gap-2">
            {!editor.isNew && <Button variant="ghost" className="mr-auto" disabled={saving}
              onClick={() => open({ ...editor, removing: true })}>Remove doctor</Button>}
            <Button variant="secondary" disabled={saving} onClick={backFromDoctor}>Cancel</Button>
            <Button type="submit" loading={saving}>Save doctor</Button>
          </div>
        </form>
      )}
    </Modal>}
    {editor?.booking && <Modal title="Clinic booking settings" onClose={() => open(null)} locked={saving}>
      <form className="space-y-4" onSubmit={async (event) => {
        event.preventDefault();
        if (await persist({ ...settings, ...editor.booking }, 'Clinic settings saved.')) open(null);
      }}>
        <fieldset disabled={saving || !canManage} className="space-y-4">
          <Input id="clinic-timezone" label="Timezone" placeholder="Asia/Karachi" value={editor.booking.timezone}
            required maxLength={100} onChange={(event) => setEditor({ booking: { ...editor.booking, timezone: event.target.value } })} />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={editor.booking.enabled}
              onChange={(event) => setEditor({ booking: { ...editor.booking, enabled: event.target.checked } })} />
            Accept agent appointments
          </label>
          <Services booking={editor.booking} doctors={settings.resources}
            update={changes => setEditor({ booking: { ...editor.booking, ...changes } })} />
        </fieldset>
        <ErrorAlert message={error} />
        {canManage && <Button type="submit" loading={saving}>Save changes</Button>}
      </form>
    </Modal>}
  </div>;
}
