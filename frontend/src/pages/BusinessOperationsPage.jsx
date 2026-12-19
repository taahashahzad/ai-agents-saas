import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useBusiness } from '../hooks/useBusiness';
import Notice from '../components/Notice';
import Spinner from '../components/Spinner';
import RestaurantOperations from '../components/agents/RestaurantOperations';
import ClinicOperations from '../components/agents/ClinicOperations';

const OPERATIONS = {
  restaurant: RestaurantOperations,
  clinic: ClinicOperations,
};

export default function BusinessOperationsPage() {
  const { activeBusiness, activeBusinessId, permissions, loading } = useBusiness();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  if (params.get('tab') === 'requests') return <Navigate replace to={'/agent-requests?' + params} />;
  if (loading) return <Spinner label="Loading business..." />;
  if (!permissions.manageAgents) return <Notice type="info">Select a business you manage to view operations.</Notice>;
  const Operations = OPERATIONS[activeBusiness?.business_type];
  if (!Operations) return <Notice type="info">Operations are available for restaurants and clinics.</Notice>;
  const canManage = activeBusiness.status !== 'archived';

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Business Operations</h1>
        <p className="mt-1 text-sm text-slate-500">Manage settings and availability for {activeBusiness.name}.</p>
      </header>
      {!canManage && <Notice type="warning">This business is archived. Operations are read-only.</Notice>}
      <Operations key={activeBusinessId} businessId={activeBusinessId} canManage={canManage}
        onReviewRequest={(request) => navigate('/agent-requests?request=' + encodeURIComponent(request))} />
    </div>
  );
}
