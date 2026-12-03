import { useEffect, useState } from 'react';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Input from '../Input';
import Notice from '../Notice';
import Select from '../Select';
import Spinner from '../Spinner';
import { DealFields, MenuFields, Toggle } from './RestaurantCatalogFields';
import { getOperations, listOperationsActions, saveOperations } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

const newItem = () => ({
  id: '', name: '', price_minor: '', available: true, category: '', size: '', description: '', attributes: [],
});
const newDeal = () => ({
  id: '', name: '', price_minor: '', available: true, description: '', items: [{ item_id: '', quantity: 1 }],
});
const newSlot = () => ({ date: '', time: '', seats: '' });
const precision = [0, 2, 3].map((value) => ({ value, label: String(value) }));

function ActionList({ actions }) {
  if (!actions.length) return <p className="text-sm text-slate-500">No confirmed website requests yet.</p>;
  return <ul className="divide-y divide-slate-200">{actions.map(({ id, kind, details, status, created_at }) => (
    <li key={id} className="space-y-1 py-3 text-sm">
      <p className="font-medium">{kind === 'prepare_order' ? 'Pickup order' : 'Reservation'} · {status}</p>
      {kind === 'prepare_order' ? (
        <>
          <ul>{details.items.map((item) => (
            <li key={(item.kind || 'menu') + ':' + item.id}>
              {item.quantity} × {item.name}
              {item.included_items?.length > 0 && (
                <p className="text-xs text-slate-600">
                  Each includes {item.included_items.map((line) => `${line.quantity} × ${line.name}`).join(', ')}
                </p>
              )}
            </li>
          ))}</ul>
          <p>{details.currency} {(details.total_minor / 10 ** details.currency_decimals).toFixed(details.currency_decimals)}</p>
        </>
      ) : <p>{details.name} · {details.guests} guests · {details.date} at {details.time.slice(0, 5)} ({details.timezone})</p>}
      <p className="break-words text-xs text-slate-500">
        {id} · <time dateTime={created_at}>{new Date(created_at).toLocaleString()}</time>
      </p>
    </li>
  ))}</ul>;
}

export default function RestaurantOperations({ businessId, canManage }) {
  const [settings, setSettings] = useState(null);
  const [actions, setActions] = useState([]);
  const [error, setError] = useState('');
  const [actionsError, setActionsError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadingActions, setLoadingActions] = useState(false);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.allSettled([getOperations(businessId, 'restaurant'), listOperationsActions(businessId, 'restaurant')])
      .then(([configuration, records]) => {
        if (!active) return;
        if (configuration.status === 'fulfilled') setSettings(configuration.value);
        else setError(getErrorMessage(configuration.reason, 'Could not load restaurant settings.'));
        if (records.status === 'fulfilled') setActions(records.value);
        else setActionsError(getErrorMessage(records.reason, 'Could not load confirmed website requests.'));
        setLoading(false);
      });
    return () => { active = false; };
  }, [businessId, attempt]);

  const set = (key) => (value) => setSettings((current) => ({ ...current, [key]: value }));
  const change = (key) => (event) => set(key)(event.target.value);
  const edit = (group, index, key, value) => setSettings((current) => ({
    ...current, [group]: current[group].map((row, position) => index === position ? { ...row, [key]: value } : row),
  }));
  const remove = (group, index) => setSettings((current) => ({
    ...current, [group]: current[group].filter((_, position) => position !== index),
  }));

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const saved = await saveOperations(businessId, 'restaurant', {
        ...settings,
        currency: settings.currency.trim().toUpperCase(),
        currency_decimals: Number(settings.currency_decimals),
        menu: settings.menu.map((item) => ({ ...item, price_minor: Number(item.price_minor) })),
        deals: (settings.deals || []).map((deal) => ({
          ...deal, price_minor: Number(deal.price_minor),
          items: deal.items.map((item) => ({ ...item, quantity: Number(item.quantity) })),
        })),
        slots: settings.slots.map((slot) => ({ ...slot, seats: Number(slot.seats) })),
      });
      setSettings(saved);
      setNotice('Restaurant operations saved.');
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save restaurant settings.'));
    } finally {
      setSaving(false);
    }
  }

  async function refreshActions() {
    setLoadingActions(true);
    setActionsError('');
    try {
      setActions(await listOperationsActions(businessId, 'restaurant'));
    } catch (err) {
      setActionsError(getErrorMessage(err, 'Could not load confirmed website requests.'));
    } finally {
      setLoadingActions(false);
    }
  }

  if (loading) return <Spinner label="Loading restaurant operations…" />;
  const disabled = !canManage || saving;
  return <div className="space-y-4">
    {notice && <Notice onDismiss={() => setNotice('')}>{notice}</Notice>}
    <ErrorAlert message={error} onRetry={!settings ? () => {
      setLoading(true);
      setError('');
      setActionsError('');
      setAttempt((count) => count + 1);
    } : undefined} />
    {settings && <Card>
      <form onSubmit={save} className="space-y-5">
        <h2 className="text-lg font-semibold">Restaurant tools</h2>
        <fieldset disabled={disabled} className="space-y-5">
          <div className="flex flex-wrap gap-4">
            <Toggle checked={settings.orders_enabled} onChange={set('orders_enabled')}>Accept pickup orders</Toggle>
            <Toggle checked={settings.reservations_enabled} onChange={set('reservations_enabled')}>Accept reservations</Toggle>
          </div>
          <p className="text-xs text-slate-600">
            Turn on each option to let website visitors submit pickup orders or reservations. Slot times use the restaurant timezone below.
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            <Input id="operations-currency" label="Currency code" value={settings.currency} onChange={change('currency')}
              maxLength={3} pattern="[A-Za-z]{3}" required />
            <Select id="operations-precision" label="Currency decimal places" value={settings.currency_decimals}
              options={precision} onChange={change('currency_decimals')} />
            <Input id="operations-timezone" label="IANA timezone" placeholder="Asia/Karachi" value={settings.timezone}
              onChange={change('timezone')} required maxLength={100} />
          </div>
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold">Menu</h3>
              <Button variant="secondary" disabled={settings.menu.length >= 100}
                onClick={() => set('menu')([...settings.menu, newItem()])}>Add item</Button>
            </div>
            <p className="text-xs text-slate-600">Enter prices in minor units. For USD, 1250 means USD 12.50.</p>
            {settings.menu.map((item, index) => <MenuFields key={index} item={item} index={index}
              onEdit={(key, value) => edit('menu', index, key, value)}
              onRemove={() => remove('menu', index)} />)}
          </section>
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold">Deals</h3>
              <Button variant="secondary" disabled={(settings.deals || []).length >= 30 || !settings.menu.length}
                onClick={() => set('deals')([...(settings.deals || []), newDeal()])}>Add deal</Button>
            </div>
            <p className="text-xs text-slate-600">Set a bundle price and choose the included menu items. Every included item must be available for the deal to be offered.</p>
            {(settings.deals || []).map((deal, index) => <DealFields key={index} deal={deal} index={index}
              menu={settings.menu} onEdit={(key, value) => edit('deals', index, key, value)}
              onRemove={() => remove('deals', index)} />)}
          </section>
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold">Reservation slots</h3>
              <Button variant="secondary" disabled={settings.slots.length >= 300}
                onClick={() => set('slots')([...settings.slots, newSlot()])}>Add slot</Button>
            </div>
            <p className="text-xs text-slate-600">Set the total seats for each local date and time. Confirmed parties count toward that capacity.</p>
            {settings.slots.map((slot, index) => <div key={index}
              className="grid items-end gap-2 rounded-lg border border-slate-200 p-3 sm:grid-cols-2 lg:grid-cols-4">
              <Input id={`slot-date-${index}`} label="Date" type="date" value={slot.date} required
                onChange={(event) => edit('slots', index, 'date', event.target.value)} />
              <Input id={`slot-time-${index}`} label="Time" type="time" value={slot.time.slice(0, 5)} required
                onChange={(event) => edit('slots', index, 'time', event.target.value)} />
              <Input id={`slot-seats-${index}`} label="Total seats" type="number" min={1} max={1000} required
                value={slot.seats} onChange={(event) => edit('slots', index, 'seats', event.target.value)} />
              <Button variant="ghost" aria-label={`Remove slot ${index + 1}`}
                onClick={() => remove('slots', index)}>Remove</Button>
            </div>)}
          </section>
        </fieldset>
        <Button type="submit" loading={saving} disabled={!canManage}>Save restaurant settings</Button>
      </form>
    </Card>}
    <Card className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-semibold">Confirmed website requests</h2>
        <Button variant="secondary" loading={loadingActions} onClick={refreshActions}>Refresh</Button>
      </div>
      {actionsError ? <ErrorAlert message={actionsError} /> : <ActionList actions={actions} />}
    </Card>
  </div>;
}
