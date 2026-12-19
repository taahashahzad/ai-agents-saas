import { useCallback, useEffect, useRef, useState } from 'react';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Modal from '../Modal';
import Spinner from '../Spinner';
import { Calendar, ManualBooking, StaffActions } from './RequestTools';
import { getOperations, saveRequest, confirmClinicRequest, deleteOperationsAction, listOperationsActions } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

const labels = {
  prepare_order: 'Pickup order',
  prepare_reservation: 'Table reservation',
  prepare_clinic_appointment: 'Clinic appointment',
};

const statusLabels = { cancelled: 'Cancelled', checked_in: 'Checked in', seated: 'Seated', no_show: 'No-show',
  in_progress: 'In progress', completed: 'Completed', preparing: 'Preparing', ready: 'Ready', pending: 'Awaiting confirmation', received: 'Received', confirmed: 'Confirmed' };

function requestLabel(request) {
  if (request.kind === 'prepare_order' && request.details?.fulfillment === 'delivery') return 'Delivery order';
  if (request.details?.fulfillment === 'dine_in') return 'Dine-in order';
  return labels[request.kind] || 'Agent request';
}

function ChannelBadge({ channel }) {
  if (channel === 'staff') return <span className="text-xs font-medium text-slate-500">Staff</span>;
  const whatsapp = channel === 'whatsapp';
  return (
    <span className={'inline-flex rounded-full px-2 py-1 text-xs font-medium ' +
      (whatsapp ? 'bg-emerald-50 text-emerald-800' : 'bg-indigo-50 text-indigo-800')}>
      {whatsapp ? 'WhatsApp' : 'Website Chatbot'}
    </span>
  );
}

function requestTime(request) {
  return new Date(request.created_at).toLocaleString();
}

function RequestDetails({ kind, details }) {
  return <>
    {kind === 'prepare_order' ? <>
      <ul>{details.items.map((item) => (
        <li key={(item.kind || 'menu') + ':' + item.id}>
          {item.quantity} × {item.name} · {details.currency} {(item.unit_price_minor / 10 ** details.currency_decimals).toFixed(details.currency_decimals)} each
          {item.included_items?.length > 0 && (
            <p className="text-xs text-slate-600">
              Each includes {item.included_items.map((line) => `${line.quantity} × ${line.name}`).join(', ')}
            </p>
          )}
        </li>
      ))}</ul>
      {['subtotal_minor', 'discount_minor', 'tax_minor'].map(k => details[k] > 0 && <p key={k}>
        {k.split('_')[0]} · {details.currency} {(details[k] / 10 ** details.currency_decimals).toFixed(details.currency_decimals)}</p>)}
      {details.requested_date && <p>Requested {details.requested_date} at {details.requested_time} ({details.timezone})</p>}
      <p>Total · {details.currency} {(details.total_minor / 10 ** details.currency_decimals).toFixed(details.currency_decimals)}</p>
      {details.name && <p>{details.name}</p>}
      {details.address && <p className="whitespace-pre-wrap break-words">Delivery address {details.address}</p>}
      {details.fulfillment === 'delivery' && <p>Delivery fee {details.currency} {(details.delivery_fee_minor / 10 ** details.currency_decimals).toFixed(details.currency_decimals)}</p>}
    </> : <>
      <p>{details.name} · {details.resource_name || `${details.guests} guests`}</p>
      <p>{details.date} at {details.time.slice(0, 5)} ({details.timezone})</p>
      {details.service_name && <p>{details.service_name} {details.price_minor != null && details.currency + ' ' + (details.price_minor / 100).toFixed(2)}</p>}
      {details.location && <p>{details.location}</p>}
      {details.duration_minutes && <p>{details.duration_minutes} minutes</p>}
    </>}
    <p>Contact number {details.contact_number || 'unavailable'}</p>
    {details.notes && <p className="whitespace-pre-wrap break-words">{details.notes}</p>}
  </>;
}

export default function AgentRequests({ businessId, category, canManage, initialRequestId, onCloseRequest }) {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState(initialRequestId);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState('');
  const loadId = useRef(0);
  const selected = requests.find((request) => request.id === selectedId);
  const isClinic = category === 'clinic';

  const [settings, setSettings] = useState(null);
  const [manual, setManual] = useState(false);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('');
  const [view, setView] = useState('List');
  const [provider, setProvider] = useState('');
  const [notification, setNotification] = useState('');
  useEffect(() => {
    let active = true;
    getOperations(businessId, category).then(data => { if (active) setSettings(data); })
      .catch(() => { if (active) setError('Unable to load booking settings.'); });
    return () => { active = false; };
  }, [businessId, category]);

  const refresh = useCallback(async () => {
    const id = ++loadId.current;
    setLoading(true);
    setError('');
    try {
      const data = await listOperationsActions(businessId, category);
      if (id === loadId.current) setRequests(data);
    } catch (err) {
      if (id === loadId.current) setError(getErrorMessage(err, 'Could not load requests.'));
    } finally {
      if (id === loadId.current) setLoading(false);
    }
  }, [businessId, category]);

  useEffect(() => {
    refresh();
    return () => { loadId.current += 1; };
  }, [refresh]);

  useEffect(() => {
    if (selected || manual || busy || loading) return;
    let active = true;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const data = await listOperationsActions(businessId, category);
        if (!active) return;
        const count = data.filter(r => !requests.some(old => old.id === r.id)).length;
        if (count) setNotification(count + ' new request(s) received.');
        setRequests(data);
      } catch { if (active) setError('Automatic refresh failed. Please refresh the list.'); }
    }, 60000);
    return () => { active = false; clearInterval(timer); };
  }, [businessId, category, requests, selected, manual, busy, loading]);

  async function save(payload) {
    setBusy('saving');
    setError('');
    try {
      await saveRequest(businessId, category, selected ? { ...payload, revision: selected.revision } : payload, selected?.id);
      setManual(false);
      await refresh();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save this request.'));
    } finally { setBusy(''); }
  }

  function closeRequest() {
    setSelectedId(null);
    setConfirming(false);
    setError('');
    onCloseRequest?.();
  }

  async function confirm() {
    if (!selected) return;
    setBusy('confirm');
    setError('');
    try {
      await confirmClinicRequest(businessId, selected.id, selected.revision);
      await refresh();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not confirm the appointment.'));
    } finally {
      setBusy('');
    }
  }

  async function remove() {
    if (!selected) return;
    setBusy('delete');
    setError('');
    try {
      await deleteOperationsAction(businessId, category, selected.id, selected.revision);
      setRequests((current) => current.filter((request) => request.id !== selected.id));
      closeRequest();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not delete this request.'));
    } finally {
      setBusy('');
    }
  }

  const orderedRequests = isClinic ? [
    ...requests.filter((request) => request.status === 'pending'),
    ...requests.filter((request) => request.status !== 'pending'),
  ] : requests;
  const visible = orderedRequests.filter(r => (!filter || [r.status, r.kind, r.channel].includes(filter))
    && (!provider || r.details.resource_id === provider)
    && [r.id, requestLabel(r), r.details.name, r.details.contact_number, r.details.resource_name, r.details.service_name,
      ...r.details.items?.map(i => i.name) || []].some(v => v?.toLowerCase().includes(search.trim().toLowerCase())));
  const control = 'min-w-0 rounded-lg border border-slate-300 px-3 py-2 text-sm';
  const pending = selected?.status === 'pending';

  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold">{isClinic ? 'Appointment requests' : 'Orders and reservations'}</h2>
      {canManage && settings && <Button onClick={() => { setError(''); setManual(true); }}>{isClinic ? 'New appointment' : 'New reservation'}</Button>}
      <Button variant="secondary" disabled={Boolean(busy || selected)} loading={loading} onClick={refresh}>Refresh</Button>
    </div>
    <div className="flex flex-wrap gap-2">
      <input type="search" className={control + ' flex-1'} placeholder="Search customer, item or reference" aria-label="Search requests" value={search} onChange={e => setSearch(e.target.value)} />
      <select className={control} value={filter} aria-label="Filter requests" onChange={e => setFilter(e.target.value)}>
        <option value="">All requests</option>
        {Object.entries({ whatsapp: 'WhatsApp', website: 'Website', staff: 'Staff', ...labels, ...statusLabels }).filter(([key]) =>
          requests.some(r => [r.status, r.kind, r.channel].includes(key))).map(([key,label]) => <option value={key} key={key}>{key === 'prepare_order' ? 'Orders' : label}</option>)}
      </select>
      {isClinic && <select className={control} value={provider} aria-label="Doctor" onChange={e => setProvider(e.target.value)}>
        <option value="">All doctors</option>{settings?.resources.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select>}
      <select className={control} aria-label="View" value={view} onChange={e => setView(e.target.value)}>
        {['List','Day','Week','Month'].map(v => <option key={v}>{v}</option>)}
      </select>
    </div>
    {notification && <button type="button" role="status" className="text-sm text-indigo-700" onClick={() => setNotification('')}>{notification} ×</button>}
    {manual && <ManualBooking settings={settings} clinic={isClinic} save={save} busy={Boolean(busy)} error={error}
      close={() => { setManual(false); setError(''); }} />}
    {!selected && !manual && <ErrorAlert message={error} />}
    {loading ? <Spinner label="Loading requests…" /> : <>
      {!requests.length && !error && <p className="text-sm text-slate-500">
        No requests yet.
      </p>}
      {view !== 'List' ? <Calendar rows={visible} view={view} open={setSelectedId} dates={r => r.details.date || r.details.requested_date}
        tables={settings?.tables || []} /> : <ul className="divide-y divide-slate-200">
        {!visible.length && requests.length > 0 && <li className="text-sm text-slate-500">No matching requests.</li>}
        {visible.map((request) => (
          <li key={request.id}>
            <button type="button" className="flex w-full flex-wrap items-center justify-between gap-2 rounded-md px-3 py-3 text-left hover:bg-slate-50"
              onClick={() => { setError(''); setSelectedId(request.id); }}>
              <span className="min-w-0 flex-1">
                <span className="block break-words text-sm font-medium text-slate-900">
                  {requestLabel(request)}{request.details.name && ` · ${request.details.name}`}
                </span>
                {isClinic
                  ? <span className="text-xs text-slate-500">
                    {request.details.resource_name} · {request.details.date} at {request.details.time.slice(0, 5)}
                  </span>
                  : <time className="text-xs text-slate-500" dateTime={request.created_at}>{requestTime(request)}</time>}
              </span>
              <ChannelBadge channel={request.channel} />
              <span className={`text-sm ${request.status === 'pending' ? 'font-medium text-amber-700' : 'text-slate-700'}`}>
                {statusLabels[request.status]}
              </span>
            </button>
          </li>
        ))}
      </ul>}
    </>}
    {selected && <Modal title={confirming ? 'Delete this request?' : requestLabel(selected)}
      locked={Boolean(busy)} onClose={closeRequest}>
      <div className="space-y-4">
        {confirming ? (
          <p className="text-sm text-slate-600">{selected.kind === 'prepare_order'
            ? 'This order will be removed from the agent requests list.'
            : pending ? 'This request will be deleted and the held time will become available again.'
              : 'This booking will be deleted and its capacity will become available again.'}</p>
        ) : (
          <div className="space-y-2 text-sm">
            <p className="font-medium text-slate-900">{statusLabels[selected.status]}</p>
            <ChannelBadge channel={selected.channel} />
            {selected.details.tables?.length > 0 && <p>Tables · {selected.details.tables.map(id => settings?.tables.find(t => t.id === id)?.name || id).join(', ')}</p>}
            <RequestDetails kind={selected.kind} details={selected.details} />
            <p className="break-words text-xs text-slate-500">
              <time dateTime={selected.created_at}>{requestTime(selected)}</time> · {selected.id}
            </p>
          </div>
        )}
        {!confirming && <div className="space-y-1 text-xs text-slate-600">
          {selected.history?.map((entry,i) => <p key={i} className="break-words">{new Date(entry.at).toLocaleString()} · {statusLabels[entry.status]}
            {entry.previous && ' · Previously ' + entry.previous} {entry.note && ' · ' + entry.note}</p>)}
        </div>}
        {canManage && !confirming && <StaffActions key={selected.revision} request={selected} save={save} clinic={isClinic} busy={Boolean(busy)} labels={statusLabels} />}
        <ErrorAlert message={error} />
        {confirming ? (
          <div className="flex justify-end gap-2">
            <Button variant="secondary" disabled={Boolean(busy)}
              onClick={() => { setError(''); setConfirming(false); }}>Cancel</Button>
            <Button variant="danger" loading={busy === 'delete'} onClick={remove}>Delete request</Button>
          </div>
        ) : canManage && (
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" disabled={Boolean(busy)} onClick={() => setConfirming(true)}>Delete request</Button>
            {isClinic && pending && <Button loading={busy === 'confirm'} onClick={confirm}>Confirm appointment</Button>}
          </div>
        )}
      </div>
    </Modal>}
  </Card>;
}
