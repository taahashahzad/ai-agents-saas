import { useSearchParams } from 'react-router-dom';
import { useBusiness } from '../hooks/useBusiness';
import Notice from '../components/Notice';
import Spinner from '../components/Spinner';
import AgentRequests from '../components/agents/AgentRequests';

export default function AgentRequestsPage() {
  const { activeBusiness, activeBusinessId, permissions, loading } = useBusiness();
  const [params, setParams] = useSearchParams();
  if (loading) return <Spinner label="Loading business..." />;
  if (!permissions.manageAgents || !['restaurant', 'clinic'].includes(activeBusiness?.business_type)) {
    return <Notice type="info">Select a restaurant or clinic you manage to view agent requests.</Notice>;
  }
  const canManage = activeBusiness.status !== 'archived';
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Agent Requests</h1>
        <p className="mt-1 text-sm text-slate-500">Review submissions from WhatsApp and Website Chatbot for {activeBusiness.name}.</p>
      </header>
      {!canManage && <Notice type="warning">This business is archived. Requests are read-only.</Notice>}
      <AgentRequests key={activeBusinessId} businessId={activeBusinessId}
        category={activeBusiness.business_type} canManage={canManage} initialRequestId={params.get('request')}
        onCloseRequest={() => { if (params.has('request')) setParams({}, { replace: true }); }} />
    </div>
  );
}
