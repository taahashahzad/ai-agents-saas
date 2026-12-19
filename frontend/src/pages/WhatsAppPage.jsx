import { useEffect, useState } from 'react';
import { useBusiness } from '../hooks/useBusiness';
import { listAgents } from '../services/agentService';
import { getErrorMessage } from '../utils/errors';
import ErrorAlert from '../components/ErrorAlert';
import Notice from '../components/Notice';
import Spinner from '../components/Spinner';
import WhatsAppIntegration from '../components/agents/WhatsAppIntegration';

export default function WhatsAppPage() {
  const { activeBusiness, activeBusinessId, permissions, loading } = useBusiness();
  if (loading) return <Spinner label="Loading business..." />;
  if (!activeBusiness || !permissions.manageAgents) {
    return <Notice type="info">Select a business you manage to connect WhatsApp.</Notice>;
  }
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">WhatsApp</h1>
        <p className="mt-1 text-sm text-slate-500">Manage the WhatsApp connection for {activeBusiness.name}.</p>
      </header>
      {activeBusiness.status === 'archived' && <Notice type="warning">This business is archived. WhatsApp settings are read-only.</Notice>}
      <Connection key={activeBusinessId} businessId={activeBusinessId} canManage={activeBusiness.status !== 'archived'} />
    </div>
  );
}

function Connection({ businessId, canManage }) {
  const [agents, setAgents] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    setError('');
    listAgents(businessId).then((items) => {
      if (current) setAgents(items);
    }).catch((err) => {
      if (current) setError(getErrorMessage(err, 'Could not load agents.'));
    });
    return () => { current = false; };
  }, [businessId, attempt]);

  if (error) return <ErrorAlert message={error} onRetry={() => setAttempt((n) => n + 1)} />;
  if (!agents) return <Spinner label="Loading agents..." />;
  return <WhatsAppIntegration businessId={businessId} agents={agents} canManage={canManage} />;
}
