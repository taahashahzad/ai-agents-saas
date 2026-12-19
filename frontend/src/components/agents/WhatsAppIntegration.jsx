import { useEffect, useState } from 'react';
import api from '../../api';
import { ENDPOINTS } from '../../services/endpoints';
import { getErrorMessage } from '../../utils/errors';
import Button from '../Button';
import Card from '../Card';
import ErrorAlert from '../ErrorAlert';
import Modal from '../Modal';
import Select from '../Select';
import Spinner from '../Spinner';

const statusLabels = {
  connected: 'Connected',
  waiting_for_scan: 'Waiting for scan',
  disconnected: 'Disconnected',
};

export default function WhatsAppIntegration({ businessId, agents, canManage }) {
  const [connection, setConnection] = useState(null);
  const [agentId, setAgentId] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [retry, setRetry] = useState(0);
  const endpoint = ENDPOINTS.whatsappIntegration(businessId);
  const activeAgents = agents.filter((agent) => agent.status === 'active');
  const selected = agentId || connection?.agent_id || activeAgents[0]?.agent_id || '';
  const validSelection = activeAgents.some((agent) => agent.agent_id === selected);

  useEffect(() => {
    if (busy) return;
    let active = true;
    let timer;
    const controller = new AbortController();
    async function refresh() {
      try {
        const { data } = await api.get(endpoint, { signal: controller.signal });
        if (!active) return;
        setConnection(data);
        if (data.exists && data.configured && canManage) {
          timer = setTimeout(refresh, data.connection_status === 'waiting_for_scan' ? 2500 : 12000);
        }
      } catch (err) {
        if (!active) return;
        setError(getErrorMessage(err, 'Could not check the WhatsApp connection.'));
      }
    }
    refresh();
    return () => {
      active = false;
      controller.abort();
      clearTimeout(timer);
    };
  }, [busy, canManage, endpoint, retry]);

  async function change(action) {
    setBusy(action);
    setError('');
    try {
      if (action === 'delete') {
        await api.delete(endpoint);
        setConnection((current) => ({ ...current, exists: false, connection_status: 'disconnected', qr_code: null,
          connected_phone_number: null, agent_id: null }));
        setAgentId('');
        setConfirmDelete(false);
      } else {
        const { data } = await api.post(`${endpoint}/${action}`, action === 'connect' ? { agent_id: selected } : undefined);
        setConnection(data);
      }
    } catch (err) {
      setError(getErrorMessage(err, 'Could not change the WhatsApp connection.'));
    } finally {
      setBusy('');
    }
  }

  return <Card>
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Connection settings</h2>
        <p className="mt-1 text-sm text-slate-600">Connect your business number to an agent.</p>
      </div>
      <ErrorAlert message={error} onRetry={() => { setError(''); setRetry((count) => count + 1); }} />
      {!connection && !error && <Spinner label="Checking WhatsApp connection…" />}
      {connection && !connection.configured && <p className="text-sm text-slate-600">WhatsApp is unavailable until the server integration is configured.</p>}
      {connection?.configured && <div className="grid gap-5 md:grid-cols-2">
        <div className="space-y-4">
          <Select id="whatsapp-agent" label="Agent" placeholder="Choose an active agent" value={selected}
            options={activeAgents.map((agent) => ({ value: agent.agent_id, label: agent.name }))}
            onChange={(event) => setAgentId(event.target.value)} disabled={!canManage || Boolean(busy)} />
          {!activeAgents.length && <p className="text-sm text-slate-600">Activate an agent to connect a number.</p>}
          {canManage && <div className="flex flex-wrap gap-2">
            <Button disabled={!validSelection || Boolean(busy) || (connection.connection_status === 'connected' && selected === connection.agent_id)}
              loading={busy === 'connect'} onClick={() => change('connect')}>
              {connection.connection_status === 'connected' ? 'Save agent' : connection.exists ? 'Reconnect or refresh QR' : 'Connect WhatsApp'}
            </Button>
            {connection.exists && connection.connection_status !== 'disconnected' && <Button variant="secondary"
              disabled={Boolean(busy)} loading={busy === 'disconnect'} onClick={() => change('disconnect')}>Disconnect</Button>}
            {connection.exists && <Button variant="secondary" disabled={Boolean(busy)} onClick={() => setConfirmDelete(true)}>Delete integration</Button>}
          </div>}
        </div>
        <div className="rounded-lg border border-slate-200 p-4">
          <p className="font-medium text-slate-900" role="status">{statusLabels[connection.connection_status]}</p>
          {connection.connected_phone_number && <p className="mt-1 text-sm text-slate-600">+{connection.connected_phone_number}</p>}
          {connection.connection_status === 'waiting_for_scan' && canManage && <div className="mt-3 space-y-2">
            <p className="text-sm text-slate-600">On your phone, open WhatsApp, go to Linked Devices, and choose Link a Device.</p>
            {connection.qr_code ? <img src={connection.qr_code} alt="WhatsApp account linking QR code" width="224" height="224"
              className="h-auto max-w-full rounded-lg border border-slate-200 bg-white" />
              : <p className="text-sm text-slate-600">If the QR code doesn’t appear, select Reconnect or refresh QR.</p>}
          </div>}
        </div>
      </div>}
    </div>
    {confirmDelete && <Modal title="Delete WhatsApp integration?" locked={Boolean(busy)} onClose={() => setConfirmDelete(false)}>
      <p className="text-sm text-slate-600">This disconnects your number and removes the Evolution instance. Conversation history stays in your dashboard.</p>
      <div className="mt-4 flex gap-2">
        <Button variant="secondary" disabled={Boolean(busy)} onClick={() => setConfirmDelete(false)}>Cancel</Button>
        <Button loading={busy === 'delete'} disabled={Boolean(busy)} onClick={() => change('delete')}>Delete integration</Button>
      </div>
    </Modal>}
  </Card>;
}
