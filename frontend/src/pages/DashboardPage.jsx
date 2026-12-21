import { Link } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { useBusiness } from '../hooks/useBusiness';
import Card from '../components/Card';
import BusinessCard from '../components/BusinessCard';
import EmptyState from '../components/EmptyState';
import ErrorAlert from '../components/ErrorAlert';
import RoleBadge from '../components/RoleBadge';
import Spinner from '../components/Spinner';
import { getBusinessId } from '../utils/permissions';

export default function DashboardPage() {
  const { user, profile } = useAuth();
  const {
    businesses,
    loading,
    error,
    refreshBusinesses,
    activeBusiness,
    activeBusinessId,
    role,
    permissions,
    isSystemAdmin,
    pendingInvitationCount,
  } = useBusiness();

  const email = profile?.email || user?.email;
  const name = profile?.full_name || profile?.name || user?.displayName || email;

  const activeCount = businesses.filter((b) => !(b.archived || b.status === 'archived')).length;

  const createButton = (
    <Link className="rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700" to="/businesses/new">
      Create business
    </Link>
  );

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="font-semibold text-slate-900">Dashboard</h1>
        <div className="flex flex-wrap items-center gap-3">
          {permissions.viewTeam && activeBusiness && (
            <Link className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium hover:bg-slate-100" to="/team">Manage team</Link>
          )}
          {createButton}
        </div>
      </header>

      {pendingInvitationCount > 0 && (
        <Link
          to="/invitations"
          className="flex items-center justify-between rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-700 hover:bg-indigo-100"
        >
          <span>
            You have {pendingInvitationCount} pending invitation{pendingInvitationCount > 1 ? 's' : ''}.
          </span>
          <span className="font-medium">View &rarr;</span>
        </Link>
      )}

      <div className="grid gap-4 md:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <section className="min-w-0 rounded-xl bg-slate-900 p-5 text-white sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm text-slate-200">Selected business</h2>
            {activeBusiness && <RoleBadge role={role} />}
          </div>
          <p className="mt-3 break-words text-2xl font-medium sm:text-3xl">
            {loading ? 'Loading...' : activeBusiness?.name || 'No business selected'}
          </p>
          {activeBusiness && (
            <nav aria-label="Business shortcuts" className="mt-6 flex flex-wrap gap-x-5 gap-y-3 border-t border-white/20 pt-4 text-sm font-medium text-indigo-100">
              <Link className="hover:underline" to="/knowledge">Knowledge base</Link>
              {permissions.manageAgents && <>
                <Link className="hover:underline" to="/agents">AI agents</Link>
                <Link className="hover:underline" to="/website-deployments">Website chatbot</Link>
              </>}
            </nav>
          )}
        </section>
        <Card>
          <div className="flex items-center justify-between gap-2 text-sm">
            <h2 className="text-slate-500">Profile</h2>
            <Link className="font-medium text-indigo-700 hover:underline" to="/profile">View profile</Link>
          </div>
          <p className="mt-3 break-words text-lg font-medium">{name}</p>
          <p className="break-words text-sm text-slate-500">{email}</p>
        </Card>
      </div>

      <section>
        <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold text-slate-900">Your businesses</h2>
          {!loading && !error && <p className="text-sm text-slate-500">{businesses.length} total &middot; {activeCount} active</p>}
        </div>
        {loading ? (
          <Spinner label="Loading businesses..." />
        ) : error ? (
          <ErrorAlert message={error} onRetry={() => refreshBusinesses()} />
        ) : businesses.length === 0 ? (
          <EmptyState
            title="No businesses yet"
            description="Create your first business, or accept an invitation to join an existing one."
            action={createButton}
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {businesses.map((b) => (
              <BusinessCard
                key={getBusinessId(b)}
                business={b}
                active={getBusinessId(b) === activeBusinessId}
                isSystemAdmin={isSystemAdmin}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
