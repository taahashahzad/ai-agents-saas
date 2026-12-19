import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import Button from '../components/Button';
import Card from '../components/Card';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import ErrorAlert from '../components/ErrorAlert';
import Input from '../components/Input';
import Notice from '../components/Notice';
import Select from '../components/Select';
import Spinner from '../components/Spinner';
import Textarea from '../components/Textarea';
import RestaurantOperations from '../components/agents/RestaurantOperations';
import ClinicOperations from '../components/agents/ClinicOperations';
import ConfirmedWebsiteRequests from '../components/agents/ConfirmedWebsiteRequests';
import WhatsAppIntegration from '../components/agents/WhatsAppIntegration';
import { useBusiness } from '../hooks/useBusiness';
import { listAgents } from '../services/agentService';
import {
  createWebsiteDeployment,
  deleteWebsiteDeployment,
  listWebsiteDeployments,
  updateWebsiteDeployment,
  updateWebsiteDeploymentStatus,
} from '../services/websiteDeploymentService';
import { getErrorMessage } from '../utils/errors';

const EMPTY_FORM = {
  agent_id: '',
  allowed_domains: '',
  widget_title: 'Chat with us',
  welcome_message: 'Hello! How can I help?',
  primary_color: '#4F46E5',
  secondary_color: '#0F766E',
  business_logo_url: '',
  agent_avatar_url: '',
  suggested_questions: '',
  theme: 'light',
  widget_position: 'bottom_right',
  language: 'English',
};

const TABS = [
  { id: 'deployments', label: 'Deployments' },
  { id: 'settings', label: 'Settings' },
  { id: 'install', label: 'Install' },
];

const OPERATIONS = {
  restaurant: { label: 'Restaurant operations', Component: RestaurantOperations },
  clinic: { label: 'Clinic operations', Component: ClinicOperations },
};

function fromDeployment(item) {
  return {
    agent_id: item.agent_id,
    allowed_domains: item.allowed_domains.join('\n'),
    widget_title: item.widget_title,
    welcome_message: item.welcome_message,
    primary_color: item.primary_color,
    secondary_color: item.secondary_color || EMPTY_FORM.secondary_color,
    business_logo_url: item.business_logo_url || '',
    agent_avatar_url: item.agent_avatar_url || '',
    suggested_questions: (item.suggested_questions || []).join('\n'),
    theme: item.theme || 'light',
    widget_position: item.widget_position,
    language: item.language,
  };
}

export default function WebsiteDeploymentsPage() {
  const { activeBusiness, activeBusinessId, permissions, loading: businessLoading } = useBusiness();
  const [params, setParams] = useSearchParams();
  const operations = permissions.manageAgents ? OPERATIONS[activeBusiness?.business_type] : null;
  const Operations = operations?.Component;
  const isClinic = activeBusiness?.business_type === 'clinic';
  const tabs = operations ? [...TABS, { id: 'operations', label: operations.label },
    { id: 'requests', label: isClinic ? 'Website requests' : 'Confirmed website requests' }] : [...TABS];
  if (permissions.manageAgents) tabs.push({ id: 'whatsapp', label: 'WhatsApp' });
  const tab = tabs.some((item) => item.id === params.get('tab')) ? params.get('tab') : 'deployments';
  const [agents, setAgents] = useState([]);
  const [deployments, setDeployments] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [form, setForm] = useState(EMPTY_FORM);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busyId, setBusyId] = useState('');
  const requestRef = useRef(0);
  const businessRef = useRef(activeBusinessId);
  businessRef.current = activeBusinessId;

  const refresh = useCallback(async () => {
    if (!activeBusinessId || !permissions.manageAgents) {
      setDeployments([]);
      setAgents([]);
      setLoading(false);
      return;
    }
    const requestId = ++requestRef.current;
    setLoading(true);
    setError('');
    try {
      const [deploymentItems, agentItems] = await Promise.all([
        listWebsiteDeployments(activeBusinessId),
        listAgents(activeBusinessId),
      ]);
      if (requestId !== requestRef.current) return;
      setDeployments(deploymentItems);
      setAgents(agentItems);
      setSelectedId((previous) => deploymentItems.some((item) => item.deployment_id === previous)
        ? previous
        : deploymentItems[0]?.deployment_id || '');
    } catch (err) {
      if (requestId === requestRef.current) {
        setError(getErrorMessage(err, 'Could not load website chat deployments.'));
      }
    } finally {
      if (requestId === requestRef.current) setLoading(false);
    }
  }, [activeBusinessId, permissions.manageAgents]);

  useEffect(() => {
    requestRef.current += 1;
    setDeployments([]);
    setAgents([]);
    setSelectedId('');
    setForm(EMPTY_FORM);
    setError('');
    setNotice('');
    setSaving(false);
    setBusyId('');
    setConfirmDelete(false);
    refresh();
  }, [refresh, activeBusinessId]);

  const selected = deployments.find((item) => item.deployment_id === selectedId) || null;
  useEffect(() => {
    if (selected) setForm(fromDeployment(selected));
  }, [selected]);
  const creating = selectedId === 'new';
  const canManage = Boolean(permissions.manageAgents && activeBusiness?.status !== 'archived');
  const selectTab = (id) => setParams(id === 'deployments' ? {} : { tab: id }, { replace: true });
  const setField = (field) => (event) => {
    setForm((current) => ({ ...current, [field]: event.target.value }));
  };

  const beginCreate = () => {
    setForm({ ...EMPTY_FORM, agent_id: agents.find((agent) => agent.status === 'active')?.agent_id || '' });
    setSelectedId('new');
    setError('');
    setNotice('');
    selectTab('settings');
  };

  const submit = async (event) => {
    event.preventDefault();
    const requestedBusiness = activeBusinessId;
    const payload = {
      ...form,
      allowed_domains: form.allowed_domains.split(/[\n,]+/).map((domain) => domain.trim()).filter(Boolean),
      suggested_questions: form.suggested_questions.split('\n').map((question) => question.trim()).filter(Boolean),
    };
    setSaving(true);
    setError('');
    try {
      const saved = creating
        ? await createWebsiteDeployment(requestedBusiness, payload)
        : await updateWebsiteDeployment(requestedBusiness, selected.deployment_id, payload);
      if (businessRef.current !== requestedBusiness) return;
      setDeployments((items) => creating
        ? [saved, ...items]
        : items.map((item) => item.deployment_id === saved.deployment_id ? saved : item));
      setSelectedId(saved.deployment_id);
      setForm(fromDeployment(saved));
      setNotice(creating ? 'Website deployment created.' : 'Website deployment saved.');
    } catch (err) {
      if (businessRef.current === requestedBusiness) {
        setError(getErrorMessage(err, 'Could not save this website deployment.'));
      }
    } finally {
      if (businessRef.current === requestedBusiness) setSaving(false);
    }
  };

  const toggleStatus = async (deployment) => {
    const requestedBusiness = activeBusinessId;
    setBusyId(deployment.deployment_id);
    setError('');
    try {
      const updated = await updateWebsiteDeploymentStatus(
        requestedBusiness,
        deployment.deployment_id,
        deployment.status === 'active' ? 'inactive' : 'active'
      );
      if (businessRef.current !== requestedBusiness) return;
      setDeployments((items) => items.map((item) => item.deployment_id === updated.deployment_id ? updated : item));
      setNotice(updated.status === 'active' ? 'Website chatbot activated.' : 'Website chatbot deactivated.');
    } catch (err) {
      if (businessRef.current === requestedBusiness) setError(getErrorMessage(err, 'Could not change deployment status.'));
    } finally {
      if (businessRef.current === requestedBusiness) setBusyId('');
    }
  };

  const removeDeployment = async () => {
    if (!selected || !canManage) return;
    const requestedBusiness = activeBusinessId;
    setBusyId(selected.deployment_id);
    try {
      await deleteWebsiteDeployment(requestedBusiness, selected.deployment_id);
      if (businessRef.current !== requestedBusiness) return;
      setDeployments((items) => items.filter((item) => item.deployment_id !== selected.deployment_id));
      setSelectedId('');
      setForm(EMPTY_FORM);
      setNotice('Website deployment deleted.');
    } catch (err) {
      if (businessRef.current === requestedBusiness) setError(getErrorMessage(err, 'Could not delete this deployment.'));
    } finally {
      if (businessRef.current === requestedBusiness) {
        setBusyId('');
        setConfirmDelete(false);
      }
    }
  };

  if (businessLoading) return <Spinner label="Loading..." />;
  if (!activeBusiness) {
    return <EmptyState title="No business selected" description="Select a business to manage website chat deployments." />;
  }

  const installCode = selected
    ? `<script src="${window.location.origin}/widget.js" data-deployment-id="${selected.deployment_id}" data-position="${selected.widget_position}" data-color="${selected.primary_color}" async></script>`
    : '';
  const copyInstallCode = async () => {
    try {
      await navigator.clipboard.writeText(installCode);
      setNotice('Installation code copied.');
      setError('');
    } catch (err) {
      setError(getErrorMessage(err, 'Could not copy the installation code. Copy it manually instead.'));
    }
  };

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Website Chatbot</h1>
        <p className="mt-1 text-sm text-slate-500">
          Deploy an existing agent on websites you allow for {activeBusiness.name}.
        </p>
      </header>
      {activeBusiness.status === 'archived' && <Notice type="warning">This business is archived; deployments are read-only.</Notice>}
      {!permissions.manageAgents && <Notice type="info">Owners and admins can manage website deployments.</Notice>}
      {notice && <Notice onDismiss={() => setNotice('')}>{notice}</Notice>}
      <ErrorAlert message={error} onRetry={error && !deployments.length ? refresh : undefined} />

      <div className="border-b border-slate-200">
        <nav className="-mb-px flex gap-6 overflow-x-auto" role="tablist" aria-label="Website chatbot sections">
          {tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              onClick={() => selectTab(item.id)}
              className={`shrink-0 border-b-2 px-1 pb-3 text-sm font-medium transition ${
                tab === item.id
                  ? 'border-indigo-600 text-indigo-600'
                  : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </div>

      {loading ? <Spinner label="Loading website deployments..." /> : (
        <>
          <div role="tabpanel" hidden={tab !== 'deployments'} className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="font-semibold text-slate-900">Website deployments</h2>
                <p className="mt-1 text-sm text-slate-500">Choose an existing deployment or create one.</p>
              </div>
              {canManage && agents.some((agent) => agent.status === 'active') && (
                <Button onClick={beginCreate}>Add website</Button>
              )}
            </div>
            {deployments.length ? (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {deployments.map((deployment) => (
                  <button
                    type="button"
                    key={deployment.deployment_id}
                    onClick={() => {
                      setSelectedId(deployment.deployment_id);
                      setForm(fromDeployment(deployment));
                      setError('');
                    }}
                    className={`rounded-xl border bg-white p-5 text-left shadow-sm transition ${
                      selectedId === deployment.deployment_id
                        ? 'border-indigo-300 ring-2 ring-indigo-100'
                        : 'border-slate-200 hover:border-slate-300'
                    }`}
                  >
                    <span className="block truncate font-medium text-slate-900">{deployment.widget_title}</span>
                    <span className="mt-1 block truncate text-xs text-slate-500">{deployment.allowed_domains.join(', ')}</span>
                    <span className={`mt-3 inline-flex rounded-full px-2 py-0.5 text-xs ${
                      deployment.status === 'active' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'
                    }`}>{deployment.status}</span>
                  </button>
                ))}
              </div>
            ) : (
              <EmptyState
                title="No website deployments"
                description={agents.length
                  ? 'Add a website deployment to install one of your active agents.'
                  : 'Create and activate an agent before adding a deployment.'}
                action={canManage && agents.some((agent) => agent.status === 'active')
                  ? <Button onClick={beginCreate}>Add website</Button>
                  : undefined}
              />
            )}
          </div>

          <div role="tabpanel" hidden={tab !== 'settings'}>
            {selected || creating ? (
              <Card>
                <form onSubmit={submit} className="space-y-4">
                  <h2 className="text-lg font-semibold text-slate-900">{creating ? 'New website deployment' : 'Deployment settings'}</h2>
                  <Select
                    id="deployment-agent"
                    label="Agent"
                    value={form.agent_id}
                    onChange={setField('agent_id')}
                    required
                    disabled={!canManage || saving}
                    options={agents.filter((agent) => agent.status === 'active').map((agent) => ({
                      value: agent.agent_id,
                      label: agent.name,
                    }))}
                  />
                  <Textarea
                    id="deployment-domains"
                    label="Allowed website domains (one per line)"
                    value={form.allowed_domains}
                    onChange={setField('allowed_domains')}
                    placeholder={'example.com\nshop.example.com'}
                    rows={3}
                    required
                    disabled={!canManage || saving}
                  />
                  <p className="-mt-2 text-xs text-slate-500">Enter host names only, without http(s), paths, or ports. Domains are matched exactly.</p>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Input id="deployment-title" label="Chat title" value={form.widget_title} onChange={setField('widget_title')} maxLength={80} required disabled={!canManage || saving} />
                    <Input id="deployment-language" label="Language" value={form.language} onChange={setField('language')} maxLength={60} required disabled={!canManage || saving} />
                  </div>
                  <Textarea id="deployment-welcome" label="Welcome message" value={form.welcome_message} onChange={setField('welcome_message')} maxLength={500} rows={2} required disabled={!canManage || saving} />
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Input id="deployment-color" label="Primary color" type="color" value={form.primary_color} onChange={setField('primary_color')} required disabled={!canManage || saving} />
                    <Input id="deployment-secondary" label="Secondary color" type="color" value={form.secondary_color} onChange={setField('secondary_color')} required disabled={!canManage || saving} />
                    <Input id="deployment-logo" label="Business logo URL" type="url" value={form.business_logo_url} onChange={setField('business_logo_url')} maxLength={2048} disabled={!canManage || saving} />
                    <Input id="deployment-avatar" label="Agent avatar URL" type="url" value={form.agent_avatar_url} onChange={setField('agent_avatar_url')} maxLength={2048} disabled={!canManage || saving} />
                    <Select id="deployment-position" label="Widget position" value={form.widget_position} onChange={setField('widget_position')} disabled={!canManage || saving} options={[
                      { value: 'bottom_right', label: 'Bottom right' },
                      { value: 'bottom_left', label: 'Bottom left' },
                    ]} />
                    <Select id="deployment-theme" label="Chat theme" value={form.theme} onChange={setField('theme')} disabled={!canManage || saving} options={[
                      { value: 'light', label: 'Light' },
                      { value: 'dark', label: 'Dark' },
                    ]} />
                  </div>
                  <Textarea id="deployment-suggestions" label="Suggested questions (up to six, one per line)"
                    value={form.suggested_questions} onChange={setField('suggested_questions')}
                    maxLength={725} rows={3} disabled={!canManage || saving} />
                  {canManage && (
                    <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
                      {!creating && (
                        <>
                          <Button type="button" variant="secondary" disabled={Boolean(busyId)} onClick={() => toggleStatus(selected)}>
                            {selected.status === 'active' ? 'Deactivate' : 'Activate'}
                          </Button>
                          <Button type="button" variant="danger" disabled={Boolean(busyId)} onClick={() => setConfirmDelete(true)}>Delete</Button>
                        </>
                      )}
                      <Button type="submit" loading={saving}>{creating ? 'Create deployment' : 'Save settings'}</Button>
                    </div>
                  )}
                </form>
              </Card>
            ) : (
              <Card className="space-y-3">
                <p className="text-sm text-slate-500">Choose a deployment first to edit its settings.</p>
                <Button variant="secondary" onClick={() => selectTab('deployments')}>View deployments</Button>
              </Card>
            )}
          </div>

          <div role="tabpanel" hidden={tab !== 'install'}>
            {selected ? (
              <Card className="space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h2 className="font-semibold text-slate-900">Install on your website</h2>
                    <p className="mt-1 text-sm text-slate-600">Paste this snippet before the closing <code>&lt;/body&gt;</code> tag.</p>
                  </div>
                  <Button variant="secondary" onClick={copyInstallCode}>Copy code</Button>
                </div>
                <pre className="overflow-x-auto rounded-lg bg-slate-950 p-4 text-xs text-slate-100"><code>{installCode}</code></pre>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                  <p className="font-medium text-slate-800">Platform tips</p>
                  <ul className="mt-2 list-inside list-disc space-y-1">
                    <li><strong>WordPress:</strong> add the code with a footer/code-snippets plugin.</li>
                    <li><strong>Shopify:</strong> add it to the theme layout before <code>&lt;/body&gt;</code>.</li>
                    <li><strong>Wix:</strong> use the custom-code settings and select body-end placement.</li>
                    <li><strong>React/Next.js:</strong> add the script in the shared layout or document body.</li>
                    <li><strong>Custom HTML:</strong> paste it just before <code>&lt;/body&gt;</code>.</li>
                  </ul>
                </div>
                <div className="flex items-center gap-3 rounded-lg border border-slate-100 p-3">
                  <span className="h-10 w-10 rounded-full" style={{ backgroundColor: form.primary_color }} />
                  <div><p className="font-medium">{form.widget_title}</p><p className="text-sm text-slate-500">{form.welcome_message}</p></div>
                </div>
              </Card>
            ) : (
              <Card className="space-y-3">
                <p className="text-sm text-slate-500">Choose a deployment to view its installation code and preview.</p>
                <Button variant="secondary" onClick={() => selectTab('deployments')}>View deployments</Button>
              </Card>
            )}
          </div>
        </>
      )}
      {tab === 'operations' && Operations && (
        <Operations key={activeBusinessId} businessId={activeBusinessId} canManage={canManage}
          onReviewRequest={(request) => setParams({ tab: 'requests', request })} />
      )}
      {tab === 'requests' && operations && (
        <ConfirmedWebsiteRequests key={activeBusinessId} businessId={activeBusinessId}
          category={activeBusiness.business_type} canManage={canManage} initialRequestId={params.get('request')}
          onCloseRequest={() => { if (params.has('request')) selectTab('requests'); }} />
      )}
      {tab === 'whatsapp' && permissions.manageAgents && (
        <WhatsAppIntegration key={activeBusinessId} businessId={activeBusinessId} agents={agents} canManage={canManage} />
      )}
      <ConfirmDialog
        open={confirmDelete}
        title="Delete this website deployment?"
        message="The embed will stop working. Existing website conversations will remain in your conversation history."
        confirmLabel="Delete deployment"
        loading={Boolean(busyId)}
        onConfirm={removeDeployment}
        onCancel={() => !busyId && setConfirmDelete(false)}
      />
    </div>
  );
}
