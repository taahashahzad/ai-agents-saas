import { useCallback, useEffect, useState } from 'react';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Input from '../Input';
import Notice from '../Notice';
import Select from '../Select';
import Spinner from '../Spinner';
import { getOperations, listOperationsActions, saveOperations } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

export default function BookingOperations({ businessId, canManage, labels }) {
  const [settings, setSettings] = useState(null);
  const [actions, setActions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadingActions, setLoadingActions] = useState(false);
  const [error, setError] = useState('');
  const [actionsError, setActionsError] = useState('');
  const [notice, setNotice] = useState('');
  const [attempt, setAttempt] = useState(0);
  const category = labels.category;

  useEffect(() => {
    let active = true;
    Promise.allSettled([getOperations(businessId, category), listOperationsActions(businessId, category)])
      .then(([config, records]) => {
        if (!active) return;
        if (config.status === 'fulfilled') setSettings(config.value);
        else setError(getErrorMessage(config.reason, 'Could not load booking settings.'));
        if (records.status === 'fulfilled') setActions(records.value);
        else setActionsError(getErrorMessage(records.reason, 'Could not load confirmed bookings.'));
        setLoading(false);
      });
    return () => { active = false; };
  }, [businessId, category, attempt]);

  const refreshActions = useCallback(async () => {
    setLoadingActions(true);
    setActionsError('');
    try {
      setActions(await listOperationsActions(businessId, category));
    } catch (err) {
      setActionsError(getErrorMessage(err, 'Could not load confirmed bookings.'));
    } finally {
      setLoadingActions(false);
    }
  }, [businessId, category]);

  const set = (key, value) => setSettings((current) => ({ ...current, [key]: value }));
  const edit = (group, index, key, value) => setSettings((current) => ({
    ...current,
    [group]: current[group].map((row, i) => i === index ? { ...row, [key]: value } : row),
  }));
  const remove = (group, index) => setSettings((current) => ({
    ...current, [group]: current[group].filter((_, i) => i !== index),
  }));

  async function save(event) {
    event.preventDefault();
    setError('');
    setNotice('');
    setSaving(true);
    try {
      setSettings(await saveOperations(businessId, category, {
        ...settings, slots: settings.slots.map((slot) => ({ ...slot, capacity: Number(slot.capacity) })),
      }));
      setNotice('Booking settings saved.');
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save booking settings.'));
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <Spinner label="Loading booking settings…" />;
  const resourceOptions = (settings?.resources || []).filter((resource) => resource.name.trim()).map((resource) => ({
    value: resource.id, label: resource.name,
  }));
  return (
    <div className="space-y-4">
      {notice && <Notice onDismiss={() => setNotice('')}>{notice}</Notice>}
      <ErrorAlert message={error} onRetry={!settings ? () => {
        setError('');
        setActionsError('');
        setLoading(true);
        setAttempt((value) => value + 1);
      } : undefined} />
      {settings && <Card>
        <form onSubmit={save} className="space-y-5">
          <h2 className="text-lg font-semibold">{labels.title}</h2>
          <fieldset disabled={!canManage || saving} className="space-y-5">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={settings.enabled}
                onChange={(event) => set('enabled', event.target.checked)} />
              {labels.enableLabel}
            </label>
            <Input id={category + '-timezone'} label="Timezone" placeholder="Asia/Karachi"
              value={settings.timezone} required maxLength={100}
              onChange={(event) => set('timezone', event.target.value)} />
            <section className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-semibold">{labels.resources}</h3>
                <Button variant="secondary" disabled={settings.resources.length >= 50}
                  onClick={() => set('resources', [...settings.resources, {
                    id: crypto.randomUUID(), name: '', description: '',
                  }])}>{labels.addResource}</Button>
              </div>
              {settings.resources.map((resource, index) => (
                <div key={resource.id} className="grid items-end gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-[1fr_1fr_auto]">
                  <Input id={resource.id + '-name'} label={labels.resource + ' name'} value={resource.name}
                    required maxLength={100} onChange={(event) => edit('resources', index, 'name', event.target.value)} />
                  <Input id={resource.id + '-description'} label={labels.description} value={resource.description}
                    maxLength={160} onChange={(event) => edit('resources', index, 'description', event.target.value)} />
                  <Button variant="ghost" disabled={settings.slots.some((slot) => slot.resource_id === resource.id)}
                    onClick={() => remove('resources', index)}>Remove</Button>
                </div>
              ))}
            </section>
            <section className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-semibold">{labels.slots}</h3>
                <Button variant="secondary" disabled={!resourceOptions.length || settings.slots.length >= 300}
                  onClick={() => set('slots', [...settings.slots, {
                    resource_id: resourceOptions.length === 1 ? resourceOptions[0].value : '',
                    date: '', time: '', capacity: 1,
                  }])}>Add time</Button>
              </div>
              {settings.slots.map((slot, index) => (
                <div key={index} className="grid items-end gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Select id={category + '-resource-' + index} label={labels.resource}
                    value={slot.resource_id} required placeholder={'Choose a ' + labels.resource.toLowerCase()}
                    options={resourceOptions} onChange={(event) => edit('slots', index, 'resource_id', event.target.value)} />
                  <Input id={category + '-date-' + index} label="Date" type="date" value={slot.date}
                    required onChange={(event) => edit('slots', index, 'date', event.target.value)} />
                  <Input id={category + '-time-' + index} label="Local time" type="time" value={slot.time.slice(0, 5)}
                    required onChange={(event) => edit('slots', index, 'time', event.target.value)} />
                  {labels.capacity && <Input id={category + '-capacity-' + index} label={labels.capacity}
                    type="number" min={1} max={100} required value={slot.capacity}
                    onChange={(event) => edit('slots', index, 'capacity', event.target.value)} />}
                  <Button variant="ghost" onClick={() => remove('slots', index)}>Remove time</Button>
                </div>
              ))}
            </section>
          </fieldset>
          <Button type="submit" loading={saving} disabled={!canManage}>Save booking settings</Button>
        </form>
      </Card>}
      <Card className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold">{labels.records}</h2>
          <Button variant="secondary" loading={loadingActions} onClick={refreshActions}>Refresh</Button>
        </div>
        {actionsError && <ErrorAlert message={actionsError} />}
        {!actionsError && !actions.length && <p className="text-sm text-slate-500">No confirmed bookings yet.</p>}
        {actions.length > 0 && <ul className="divide-y divide-slate-200">
          {actions.map(({ id, details }) => <li key={id} className="space-y-1 py-3 text-sm">
            <p className="font-medium">{details.name} · {details.resource_name}</p>
            <p>{details.date} at {details.time} ({details.timezone})</p>
            <p className="break-words text-xs text-slate-500">Reference {id}</p>
          </li>)}
        </ul>}
      </Card>
    </div>
  );
}
