import { useCallback, useEffect, useRef, useState } from 'react';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Modal from '../Modal';
import Spinner from '../Spinner';
import { confirmClinicRequest, deleteOperationsAction, listOperationsActions } from '../../services/websiteDeploymentService';
import { getErrorMessage } from '../../utils/errors';

const labels = {
  prepare_order: 'Pickup order',
  prepare_reservation: 'Table reservation',
  prepare_clinic_appointment: 'Clinic appointment',
};

const statusLabels = { pending: 'Awaiting confirmation', received: 'Received', confirmed: 'Confirmed' };

function requestLabel(request) {
  if (request.kind === 'prepare_order' && request.details?.fulfillment === 'delivery') return 'Delivery order';
  return labels[request.kind] || 'Agent request';
}

function ChannelBadge({ channel }) {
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
          {item.quantity} × {item.name}
          {item.included_items?.length > 0 && (
            <p className="text-xs text-slate-600">
              Each includes {item.included_items.map((line) => `${line.quantity} × ${line.name}`).join(', ')}
            </p>
          )}
        </li>
      ))}</ul>
      <p>{details.currency} {(details.total_minor / 10 ** details.currency_decimals).toFixed(details.currency_decimals)}</p>
      {details.name && <p>{details.name}</p>}
      {details.address && <p className="whitespace-pre-wrap break-words">Delivery address {details.address}</p>}
      {details.fulfillment === 'delivery' && <p>Delivery fee {details.currency} {(details.delivery_fee_minor / 10 ** details.currency_decimals).toFixed(details.currency_decimals)}</p>}
    </> : <>
      <p>{details.name} · {details.resource_name || `${details.guests} guests`}</p>
      <p>{details.date} at {details.time.slice(0, 5)} ({details.timezone})</p>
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
      await confirmClinicRequest(businessId, selected.id);
      setRequests((current) => current.map((request) =>
        request.id === selected.id ? { ...request, status: 'confirmed' } : request));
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
      await deleteOperationsAction(businessId, category, selected.id);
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
  const pending = selected?.status === 'pending';

  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold">{isClinic ? 'Appointment requests' : 'Orders and reservations'}</h2>
      <Button variant="secondary" disabled={Boolean(busy || selected)} loading={loading} onClick={refresh}>Refresh</Button>
    </div>
    {!selected && <ErrorAlert message={error} />}
    {loading ? <Spinner label="Loading requests…" /> : <>
      {!requests.length && !error && <p className="text-sm text-slate-500">
        No requests yet.
      </p>}
      <ul className="divide-y divide-slate-200">
        {orderedRequests.map((request) => (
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
      </ul>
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
            <RequestDetails kind={selected.kind} details={selected.details} />
            <p className="break-words text-xs text-slate-500">
              <time dateTime={selected.created_at}>{requestTime(selected)}</time> · {selected.id}
            </p>
          </div>
        )}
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
            {pending && <Button loading={busy === 'confirm'} onClick={confirm}>Confirm appointment</Button>}
          </div>
        )}
      </div>
    </Modal>}
  </Card>;
}
