import { useState } from 'react';
import catalog from '../billingPlans.json';
import Button from './Button';

const labels = {
  replies: 'AI replies / month', agents: 'AI agents', businesses: 'Businesses',
  members: 'Team members', storage_mb: 'Knowledge storage', websites: 'Websites',
  whatsapp: 'WhatsApp connections', voice_minutes: 'Voice minutes / month',
};

function Toggle({ label, choices, value, change }) {
  return (
    <div className="inline-flex rounded-lg border border-slate-200 bg-white p-1" role="group" aria-label={label}>
      {Object.entries(choices).map(([id, text]) => (
        <button key={id} type="button" aria-pressed={value === id} onClick={() => change(id)}
          className={`rounded-md px-3 py-2 text-sm font-medium ${value === id ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
          {text}
        </button>
      ))}
    </div>
  );
}

export default function PlanPicker({ account, busy, onChoose, onCheck }) {
  const [currency, setCurrency] = useState(account?.currency || 'usd');
  const [interval, setIntervalChoice] = useState(account?.interval || 'month');
  return (
    <div className="mt-6 space-y-5">
      <div className="flex flex-wrap items-center justify-center gap-3">
        <Toggle label="Billing interval" choices={{ month: 'Monthly', year: 'Annual' }} value={interval} change={setIntervalChoice} />
        <Toggle label="Currency" choices={{ usd: 'USD', pkr: 'PKR' }} value={currency} change={setCurrency} />
        <span className="text-sm font-medium text-indigo-700">Two months free with annual billing</span>
      </div>
      {account?.available.length > 0 && !account.available.some(key => key.endsWith('_' + interval + '_' + currency)) && (
        <p className="text-center text-sm text-slate-600">
          No {interval === 'month' ? 'monthly' : 'annual'} checkout is configured for {currency.toUpperCase()}. Choose another currency or interval.
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Object.entries(account?.plans || catalog).map(([plan, { prices, limits }]) => {
          const key = [plan, interval, currency].join('_');
          const current = plan === account?.plan;
          const available = account?.available.includes(key);
          const price = prices[currency][interval === 'year' ? 1 : 0];
          return (
            <article key={plan} className={`flex min-w-0 flex-col gap-4 rounded-xl border bg-white p-5 text-left ${plan === 'pro' ? 'border-indigo-500' : 'border-slate-200'}`}>
              <div className="flex flex-wrap items-center justify-between gap-1">
                <h3 className="text-lg font-semibold capitalize">{plan}</h3>
                {plan === 'pro' && <span className="text-xs font-medium text-indigo-700">Recommended</span>}
              </div>
              <div>
                <strong className="text-2xl font-semibold">{currency === 'usd' ? '$' : 'Rs. '}{price.toLocaleString('en-US')}</strong>
                <span className="text-sm text-slate-500"> / {interval}</span>
              </div>
              <dl className="space-y-2 border-t border-slate-200 pt-4 text-sm">
                {Object.entries(labels).map(([field, label]) => (
                  <div key={field} className="flex justify-between gap-2">
                    <dt className="text-slate-600">{label}</dt>
                    <dd className="shrink-0 font-medium">{field === 'storage_mb'
                      ? (limits[field] === 1024 ? '1 GB' : limits[field] + ' MB')
                      : limits[field].toLocaleString('en-US')}</dd>
                  </div>
                ))}
              </dl>
              <p className="grow text-sm text-slate-600">{plan === 'free' ? 'Basic widget customization and analytics' :
                plan === 'starter' ? 'Bookings, full widget customization and basic analytics' :
                'Bookings, custom branding and advanced analytics' + (plan === 'business' ? ' with priority support' : '')}</p>
              {account && (current ? <span className="py-2 text-center text-sm font-medium text-indigo-700">Current plan</span> :
                account.plan !== 'free' ? <Button variant="secondary" disabled={!!busy || !account.verified} onClick={() => onChoose('portal')}>
                  {plan === 'free' ? 'Manage cancellation' : 'Change in Polar'}
                </Button> : <Button disabled={!available || !!busy || (account.verified && !!account.pending)}
                  loading={busy === key} onClick={account.verified ? () => onChoose(key) : onCheck}>
                  {!available ? 'Unavailable' : !account.verified ? 'Check verification' : account.pending ? 'Checkout pending' : account.mode === 'live' ? 'Continue to checkout' : 'Test checkout'}
                </Button>)}
            </article>
          );
        })}
      </div>
    </div>
  );
}
