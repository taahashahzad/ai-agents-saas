import { useEffect, useState } from 'react';
import { sendEmailVerification } from 'firebase/auth';
import { auth } from '../firebase';
import api from '../api';
import { refreshBillingIdentity } from '../services/billingVerification';
import { ENDPOINTS } from '../services/endpoints';
import Button from '../components/Button';
import Card from '../components/Card';
import ErrorAlert from '../components/ErrorAlert';
import Notice from '../components/Notice';
import Spinner from '../components/Spinner';
import PlanPicker from '../components/PlanPicker';

const names = {
  replies: 'AI replies', voice_minutes: 'Voice minutes', storage_mb: 'Storage (MB)', whatsapp: 'WhatsApp',
  businesses: 'Businesses', agents: 'AI agents', websites: 'Websites', members: 'Team members',
};
const message = e => e.response?.data?.error?.message || 'Could not contact billing. Please try again.';

export default function BillingPage() {
  const [account, setAccount] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [sent, setSent] = useState(false);
  const [checking, setChecking] = useState(true);
  const returned = new URLSearchParams(window.location.search).get('checkout') === 'success';

  useEffect(() => {
    const controller = new AbortController();
    setError('');
    setChecking(true);
    async function load() {
      try {
        await refreshBillingIdentity(auth);
      } catch {
        if (!controller.signal.aborted) {
          setAccount(null);
          setError('Could not refresh Firebase verification. Check your connection or sign in again.');
        }
        return;
      }
      if (controller.signal.aborted) return;
      const { data } = await api.get(ENDPOINTS.billing, { signal: controller.signal });
      if (!controller.signal.aborted) setAccount(data);
    }
    load().catch(e => {
      if (!controller.signal.aborted) setError(message(e));
    }).finally(() => {
      if (!controller.signal.aborted) setChecking(false);
    });
    return () => controller.abort();
  }, [refresh]);

  function reload() {
    setRefresh(n => n + 1);
  }

  useEffect(() => {
    if (!account || account.verified || checking || busy) return;
    function onReturn() {
      if (document.visibilityState === 'visible') reload();
    }
    window.addEventListener('focus', onReturn);
    document.addEventListener('visibilitychange', onReturn);
    return () => {
      window.removeEventListener('focus', onReturn);
      document.removeEventListener('visibilitychange', onReturn);
    };
  }, [account, checking, busy]);

  async function verifyEmail() {
    setBusy('verify');
    try {
      await sendEmailVerification(auth.currentUser);
      setSent(true);
    } catch {
      setError('Could not send a verification email. Please try again later.');
    } finally {
      setBusy('');
    }
  }

  async function openPolar(key) {
    if (busy) return;
    setBusy(key);
    setError('');
    const [plan, interval, currency] = key.split('_');
    try {
      const portal = key === 'portal';
      const { data } = await api.post(ENDPOINTS.billing + (portal ? '/portal' : '/checkout'),
        portal ? {} : { plan, interval, currency, mode: account.mode });
      window.location.assign(data.url);
    } catch (e) {
      setError(message(e));
      setBusy('');
      document.getElementById('workspace-main')?.scrollTo(0, 0);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-semibold">Billing and usage</h1>
        <Button variant="secondary" disabled={!!busy || checking} onClick={reload}>{checking ? "Checking..." : "Refresh status"}</Button>
      </header>
      {account && <Notice type={account.mode === 'live' ? 'warning' : 'info'}>
        {account.mode === 'live' ? 'Live billing. Purchases use real money.' : 'Polar sandbox. No real charges.'}
        {' '}Plans cover businesses you own. {account.enforcing ? 'Plan limits are active.' : 'Limits are for comparison only.'}
      </Notice>}
      <ErrorAlert message={error} onRetry={reload} />
      {!account && checking && !error && <Spinner label="Checking subscription…" />}
      {account && <>
        {returned && <Notice type={account.plan === 'free' ? 'warning' : 'success'}>
          {account.plan === 'free' ? 'No active subscription confirmed yet. Refresh status to check again.' : 'Polar confirmed your subscription.'}
        </Notice>}
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-xl font-semibold capitalize">{account.plan} plan</h2>
              {account.period_end && <p className="mt-1 text-sm text-slate-600">
                {account.cancel_pending ? 'Ends' : 'Renews'} {new Date(account.period_end).toLocaleDateString()} · {account.currency.toUpperCase()} / {account.interval}
              </p>}
            </div>
            {account.customer && <Button onClick={() => openPolar('portal')} disabled={!!busy || !account.verified} loading={busy === 'portal'}>Manage subscription and invoices</Button>}
          </div>
          <div className="mt-6 grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            {Object.entries(names).map(([field, name]) => {
              const count = Number(account.usage[field].toFixed(2));
              const limit = account.plans[account.plan].limits[field];
              return <div key={field}>
                <div className="flex justify-between gap-2 text-sm"><span>{name}</span><span>{count} / {limit}</span></div>
                {limit === 0 ? <span className="text-xs text-slate-500">Not included</span> : <progress className="mt-2 block h-2 w-full accent-indigo-600" aria-label={name} max={limit} value={Math.min(count, limit)} />}
              </div>;
            })}
          </div>
          <p className="mt-5 text-sm text-slate-500">
            {account.metering ? <>Replies and voice minutes reset on {new Date(account.resets_at).toLocaleDateString(undefined, { timeZone: 'UTC', dateStyle: 'long' })} at 00:00 UTC. Usage includes agent and knowledge base playgrounds.</> : 'Monthly metering is disabled.'}
          </p>
          {account.plan !== 'free' && <p className="mt-2 text-sm text-slate-600">
            Use the Polar portal to change plans or cancel. Review any prorated charge and effective date there, then refresh status when you return.
          </p>}
        </Card>
        {!account.available.length ? <Notice type="warning">Checkout is unavailable until Polar is configured.</Notice>
          : !account.verified && <Notice type="warning">
            {checking ? 'Checking email verification...' : <>
              Firebase has not confirmed {auth.currentUser?.email} yet.{' '}
              <button type="button" className="font-medium underline" disabled={!!busy} onClick={reload}>Check verification</button>
              {sent ? ' Email sent. Return here after opening the link.' :
                <button type="button" className="ml-3 font-medium underline" disabled={!!busy} onClick={verifyEmail}>Send verification email</button>}
            </>}
          </Notice>}
        {account.pending && account.verified && <Button disabled={!!busy} onClick={() => openPolar(account.pending)}>
          Resume {account.pending.split('_').join(' ')} checkout
        </Button>}
        <section><h2 className="text-lg font-semibold">Compare plans</h2>
          <PlanPicker account={account} busy={checking ? "checking" : busy} onChoose={openPolar} onCheck={reload} />
        </section>
      </>}
    </div>
  );
}
