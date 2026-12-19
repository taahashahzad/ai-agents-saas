import { useEffect, useState } from 'react';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Input from '../Input';
import Modal from '../Modal';
import Notice from '../Notice';
import Select from '../Select';
import Spinner from '../Spinner';
import { Toggle } from './RestaurantCatalogFields';
import BookingTimesDialog from './BookingTimesDialog';
import RestaurantCatalog from './RestaurantCatalog';
import { RestaurantRules } from './BookingSettingsFields';
import { getOperations, saveOperations } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

const precision = [0, 2, 3].map((value) => ({ value, label: String(value) }));

function savePrice({ priceInput, ...row }, decimals) {
  return { ...row, price_minor: priceInput === undefined ? row.price_minor : Math.round(Number(priceInput) * 10 ** decimals) };
}

export default function RestaurantOperations({ businessId, canManage }) {
  const [settings, setSettings] = useState(null);
  const [draft, setDraft] = useState(null);
  const [section, setSection] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    getOperations(businessId, 'restaurant')
      .then((value) => { if (active) setSettings(value); })
      .catch((err) => { if (active) setError(getErrorMessage(err, 'Could not load restaurant settings.')); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [businessId, attempt]);

  const set = (key) => (value) => setDraft((current) => ({ ...current, [key]: value }));
  const change = (key) => (event) => set(key)(event.target.value);
  async function saveSettings(changes, message) {
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const saved = await saveOperations(businessId, 'restaurant', {
        ...changes,
        currency: changes.currency.trim().toUpperCase(),
        currency_decimals: Number(changes.currency_decimals),
        menu: changes.menu.map((item) => savePrice(item, changes.currency_decimals)),
        deals: changes.deals.map((deal) => ({
          ...savePrice(deal, changes.currency_decimals),
          items: deal.items.map((item) => ({ ...item, quantity: Number(item.quantity) })),
        })),
        slots: changes.slots.map((slot) => ({ ...slot, seats: Number(slot.seats) })),
      });
      setSettings(saved);
      setNotice(message);
      return true;
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save restaurant settings.'));
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function save(event) {
    event.preventDefault();
    const { deliveryFee, ...changes } = draft;
    const delivery_fee_minor = Math.round(Number(deliveryFee) * 10 ** changes.currency_decimals);
    if (await saveSettings({ ...changes, delivery_fee_minor }, 'Restaurant operations saved.')) setSection(null);
  }

  function closeSection() {
    setSection(null);
    setError('');
  }

  if (loading) return <Spinner label="Loading restaurant operations…" />;
  const disabled = !canManage || saving;
  return <div className="space-y-4">
    {notice && <Notice onDismiss={() => setNotice('')}>{notice}</Notice>}
    <ErrorAlert message={section ? '' : error} onRetry={!settings ? () => {
      setLoading(true);
      setError('');
      setAttempt((count) => count + 1);
    } : undefined} />
    {settings && <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {[
        ['menu', 'Menu', `${settings.menu.length} items`],
        ['deals', 'Deals', `${settings.deals.length} deals`],
        ['slots', 'Table bookings', `${settings.slots.length} time slots`],
        ['settings', 'Order and booking settings', 'Currency, timezone and availability'],
      ].map(([id, title, description]) => (
        <Card key={id} padded={false}>
          <button type="button" className="w-full rounded-lg p-4 text-left hover:bg-slate-50"
            onClick={() => {
              setDraft({ ...settings, deliveryFee: (settings.delivery_fee_minor || 0) / 10 ** settings.currency_decimals });
              setSection({ id, title });
              setError('');
            }}>
            <span className="block font-semibold text-slate-900">{title}</span>
            <span className="mt-1 block text-sm text-slate-500">{description}</span>
          </button>
        </Card>
      ))}
    </div>}
    {(section?.id === 'menu' || section?.id === 'deals') && (
      <RestaurantCatalog settings={settings} section={section.id} canManage={canManage} saving={saving} error={error}
        onClearError={() => setError('')} onClose={closeSection}
        onSave={(entries, message) => saveSettings({ ...settings, [section.id]: entries }, message)} />
    )}
    {section?.id === 'slots' && (
      <BookingTimesDialog slots={settings.slots} timezone={settings.timezone}
        canManage={canManage} saving={saving} error={error} onClearError={() => setError('')} onClose={closeSection}
        onSave={(slots, message) => saveSettings({ ...settings, slots }, message)} />
    )}
    {section?.id === 'settings' && <Modal title={section.title} locked={saving} onClose={closeSection}>
      <form onSubmit={save} className="space-y-5">
        <fieldset disabled={disabled} className="space-y-5">
          <div className="flex flex-wrap gap-4">
            <Toggle checked={draft.orders_enabled} onChange={set('orders_enabled')}>Accept pickup orders</Toggle>
            {draft.orders_enabled && <Toggle checked={Boolean(draft.delivery_enabled)} onChange={set('delivery_enabled')}>Offer delivery</Toggle>}
            <Toggle checked={draft.reservations_enabled} onChange={set('reservations_enabled')}>Accept reservations</Toggle>
          </div>
          <RestaurantRules draft={draft} update={setDraft} />
          <p className="text-xs text-slate-600">
            Slot times use the restaurant timezone below.
          </p>
          {draft.orders_enabled && draft.delivery_enabled && <Input id="operations-delivery-fee" label={`Delivery fee (${draft.currency})`}
            type="number" min="0" step={10 ** -Number(draft.currency_decimals)} value={draft.deliveryFee}
            onChange={change('deliveryFee')} required />}
          <div className="grid gap-3 sm:grid-cols-3">
            <Input id="operations-currency" label="Currency code" value={draft.currency} onChange={change('currency')}
              maxLength={3} pattern="[A-Za-z]{3}" required />
            <Select id="operations-precision" label="Currency decimal places" value={draft.currency_decimals}
              options={precision} onChange={change('currency_decimals')} />
            <Input id="operations-timezone" label="IANA timezone" placeholder="Asia/Karachi" value={draft.timezone}
              onChange={change('timezone')} required maxLength={100} />
          </div>
        </fieldset>
        <ErrorAlert message={error} />
        {canManage && <Button type="submit" loading={saving}>Save changes</Button>}
      </form>
    </Modal>}
  </div>;
}
