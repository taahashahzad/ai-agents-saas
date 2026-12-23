import { useEffect, useState } from 'react';
import Button from '../Button';
import ErrorAlert from '../ErrorAlert';
import Input from '../Input';
import Modal from '../Modal';
import Select from '../Select';
import Spinner from '../Spinner';
import Textarea from '../Textarea';
import { createAgent, updateAgent } from '../../services/agentService';
import { listDocuments } from '../../services/documentService';
import { listEntries } from '../../services/knowledgeService';
import { getErrorMessage } from '../../utils/errors';

const TYPE_SUGGESTIONS = [
  'General Business Assistant',
  'Restaurant Assistant',
  'Customer Support Agent',
  'Sales Assistant',
  'Clinic Information Assistant',
];

async function loadAllPages(fetchPage, signal) {
  const items = [];
  let cursor;
  do {
    const page = await fetchPage(cursor, signal);
    items.push(...page.items);
    cursor = page.nextCursor;
  } while (cursor && !signal.aborted);
  return items;
}

const toolsByBusiness = {
  restaurant: [
    ['check_menu', 'Menu lookup'], ['check_deals', 'Deal lookup'], ['prepare_order', 'Pickup requests'],
    ['check_reservation_slots', 'Table availability'], ['prepare_reservation', 'Reservation requests'],
  ],
  clinic: [
    ['list_clinic_providers', 'Doctor directory'], ['check_clinic_appointment_slots', 'Appointment availability'],
    ['prepare_clinic_appointment', 'Appointment requests'],
  ],
};

export default function AgentConfigModal({ businessId, businessType, agent, onClose, onSaved }) {
  const [values, setValues] = useState({
    name: agent?.name || '',
    description: agent?.description || '',
    agent_type: agent?.agent_type || 'General Business Assistant',
    instructions: agent?.instructions || '',
    personality: agent?.personality || 'Friendly',
    greeting: agent?.greeting || 'Hello! How can I help you?',
    language: agent?.language || 'English',
    model: agent?.model || 'default',
    temperature: String(agent?.temperature ?? 0.2),
    response_length: agent?.response_length || 'standard',
    knowledge_scope: agent?.knowledge_scope || 'all',
    knowledge_sources: agent?.knowledge_sources || [],
    voice: { input_enabled: agent?.voice?.input_enabled ?? false, language: agent?.voice?.language ?? 'auto' },
    intelligence: agent?.intelligence || { memory_enabled: false, disabled_tools: [], human_contact: '' },
  });
  const [sources, setSources] = useState([]);
  const [loadingSources, setLoadingSources] = useState(true);
  const [sourceError, setSourceError] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const set = (key) => (event) => setValues((current) => ({ ...current, [key]: event.target.value }));
  const setVoice = (key, value) =>
    setValues((current) => ({ ...current, voice: { ...current.voice, [key]: value } }));
  const setIntelligence = (key, value) =>
    setValues((current) => ({ ...current, intelligence: { ...current.intelligence, [key]: value } }));

  useEffect(() => {
    const controller = new AbortController();
    const fetchDocuments = (cursor, signal) => listDocuments(businessId, { limit: 100, cursor, signal });
    const fetchEntries = (cursor, signal) => listEntries(businessId, { limit: 100, cursor, signal });

    Promise.all([
      loadAllPages(fetchDocuments, controller.signal),
      loadAllPages(fetchEntries, controller.signal),
    ])
      .then(([documents, entries]) => {
        if (controller.signal.aborted) return;
        const availableSources = [
          ...documents.map((document) => ({
            source_type: 'document',
            source_id: document.document_id,
            label: document.original_filename || document.filename,
            status: document.indexing_status || 'pending',
          })),
          ...entries.map((entry) => ({
            source_type: 'knowledge',
            source_id: entry.entry_id,
            label: entry.title,
            status: entry.indexing_status || 'pending',
          })),
        ];
        const availableKeys = new Set(
          availableSources.map((source) => `${source.source_type}:${source.source_id}`)
        );
        setSources(availableSources);
        setValues((current) => ({
          ...current,
          knowledge_sources: current.knowledge_sources.filter((source) => (
            availableKeys.has(`${source.source_type}:${source.source_id}`)
          )),
        }));
        setSourceError('');
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setSourceError(getErrorMessage(err, 'Could not load this business’s knowledge sources.'));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingSources(false);
      });

    return () => controller.abort();
  }, [businessId]);

  const toggleSource = (source, checked) => {
    setValues((current) => {
      const currentSources = current.knowledge_sources || [];
      return {
        ...current,
        knowledge_sources: checked
          ? [...currentSources, { source_type: source.source_type, source_id: source.source_id }]
          : currentSources.filter((item) => (
            item.source_type !== source.source_type || item.source_id !== source.source_id
          )),
      };
    });
  };

  const submit = async (event) => {
    event.preventDefault();
    if (values.knowledge_scope === 'selected' && values.knowledge_sources.length === 0) {
      setError('Select at least one source, or choose the whole Knowledge Base.');
      return;
    }
    if (values.knowledge_scope === 'selected' && sourceError) {
      setError(sourceError);
      return;
    }
    setSaving(true);
    setError('');
    const payload = {
      ...values,
      temperature: Number(values.temperature),
    };
    try {
      const saved = agent
        ? await updateAgent(businessId, agent.agent_id, payload)
        : await createAgent(businessId, payload);
      onSaved(saved);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save this agent.'));
    } finally {
      setSaving(false);
    }
  };

  const modelOptions = [{ value: 'default', label: 'Backend-approved default model' }];
  if (agent?.model && agent.model !== 'default') {
    modelOptions.push({ value: agent.model, label: `Current approved model (${agent.model})` });
  }
  const selectedSourceKeys = new Set(
    values.knowledge_sources.map((source) => `${source.source_type}:${source.source_id}`)
  );
  const documentSources = sources.filter((source) => source.source_type === 'document');
  const infoSources = sources.filter((source) => source.source_type === 'knowledge');

  return (
    <Modal
      title={agent ? 'Edit agent' : 'Create agent'}
      description="Configure the assistant for this business. The backend controls the available AI model."
      onClose={onClose}
      locked={saving}
      maxWidth="max-w-2xl"
    >
      <form onSubmit={submit} className="space-y-4">
        <ErrorAlert message={error} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            id="agent-name"
            label="Agent name"
            value={values.name}
            onChange={set('name')}
            maxLength={100}
            required
          />
          <div>
            <label htmlFor="agent-type" className="mb-1.5 block text-sm font-medium text-slate-700">Agent type</label>
            <input
              id="agent-type"
              list="agent-type-options"
              value={values.agent_type}
              onChange={set('agent_type')}
              maxLength={80}
              required
              className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
            <datalist id="agent-type-options">
              {TYPE_SUGGESTIONS.filter(type => businessType !== 'other' || !/^(Restaurant|Clinic) /.test(type))
                .map(type => <option key={type} value={type} />)}
            </datalist>
          </div>
        </div>
        <Input
          id="agent-description"
          label="Description"
          value={values.description}
          onChange={set('description')}
          maxLength={1000}
        />
        <div>
          <Textarea
            id="agent-instructions"
            label="System instructions"
            value={values.instructions}
            onChange={set('instructions')}
            rows={5}
            maxLength={6000}
            required
          />
          <p className="mt-1 text-xs text-slate-500">
            Describe the assistant&apos;s role. Platform safety and business knowledge grounding remain enforced.
          </p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            id="agent-personality"
            label="Personality"
            value={values.personality}
            onChange={set('personality')}
            maxLength={80}
            required
          />
          <Input
            id="agent-language"
            label="Preferred response language"
            value={values.language}
            onChange={set('language')}
            maxLength={60}
            required
          />
        </div>
        <Textarea
          id="agent-greeting"
          label="Greeting message"
          value={values.greeting}
          onChange={set('greeting')}
          rows={2}
          maxLength={1000}
        />
        <fieldset className="space-y-3 rounded-lg border border-slate-200 p-3" disabled={saving}>
          <legend className="px-1 text-sm font-semibold text-slate-900">Website chat voice</legend>
          <div className="flex flex-wrap gap-4">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={values.voice.input_enabled}
                onChange={(event) => setVoice('input_enabled', event.target.checked)} />
              Allow voice messages
            </label>
          </div>
          {values.voice.input_enabled && <Select id="agent-voice-language" label="Recording language"
              value={values.voice.language} onChange={(event) => setVoice('language', event.target.value)}
              options={[{ value: 'auto', label: 'Detect automatically' }, { value: 'en', label: 'English' }, { value: 'ur', label: 'Urdu' }]} />}
        </fieldset>
        <details className="rounded-lg border border-slate-200">
          <summary className="cursor-pointer px-3 py-2 text-sm font-semibold text-slate-900">Conversation and tools</summary>
          <div className="space-y-3 p-3">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={values.intelligence.memory_enabled}
                onChange={(event) => setIntelligence('memory_enabled', event.target.checked)} />
              Remember language and reply style within a chat
            </label>
            <Input id="agent-human-contact" label="Phone number for human assistance"
              type="tel" maxLength={30} value={values.intelligence.human_contact}
              onChange={(event) => setIntelligence('human_contact', event.target.value)} />
            {businessType === 'other' && <p className="text-sm text-slate-600">
              This agent answers questions from your knowledge base only. Business actions are unavailable for Other.
            </p>}
            {toolsByBusiness[businessType] && <p className="text-xs text-slate-600">
              Customers must confirm each submission. Configure availability, fulfillment and approvals in Business Operations.
            </p>}
            {(toolsByBusiness[businessType] || []).map(([key, label]) => {
              const disabled = values.intelligence.disabled_tools;
              return <label key={key} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!disabled.includes(key)}
                  onChange={(event) => setIntelligence('disabled_tools',
                    event.target.checked ? disabled.filter((name) => name !== key) : [...disabled, key])} />
                {label}
              </label>;
            })}
          </div>
        </details>
        <div className="grid gap-4 sm:grid-cols-3">
          <Select
            id="agent-model"
            label="AI model"
            value={values.model}
            onChange={set('model')}
            options={modelOptions}
          />
          <Input
            id="agent-temperature"
            label="Temperature (0–1)"
            type="number"
            min="0"
            max="1"
            step="0.1"
            value={values.temperature}
            onChange={set('temperature')}
            required
          />
          <Select
            id="agent-response-length"
            label="Response length"
            value={values.response_length}
            onChange={set('response_length')}
            options={[
              { value: 'short', label: 'Short' },
              { value: 'standard', label: 'Standard' },
              { value: 'long', label: 'Long' },
            ]}
          />
        </div>
        <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Knowledge access</h3>
            <p className="mt-1 text-xs text-slate-500">
              Choose whether this agent can search everything or only the sources selected below.
            </p>
          </div>
          <label className="flex cursor-pointer gap-3 rounded-lg border border-slate-200 bg-white p-3">
            <input
              type="radio"
              name="agent-knowledge-scope"
              value="all"
              checked={values.knowledge_scope === 'all'}
              onChange={set('knowledge_scope')}
              className="mt-0.5 accent-indigo-600"
            />
            <span>
              <span className="block text-sm font-medium text-slate-800">Whole Knowledge Base</span>
              <span className="mt-0.5 block text-xs text-slate-500">
                Use all documents and business information for this business.
              </span>
            </span>
          </label>
          <label className="flex cursor-pointer gap-3 rounded-lg border border-slate-200 bg-white p-3">
            <input
              type="radio"
              name="agent-knowledge-scope"
              value="selected"
              checked={values.knowledge_scope === 'selected'}
              onChange={set('knowledge_scope')}
              className="mt-0.5 accent-indigo-600"
            />
            <span>
              <span className="block text-sm font-medium text-slate-800">Selected sources only</span>
              <span className="mt-0.5 block text-xs text-slate-500">
                Search only the documents and business information checked below.
              </span>
            </span>
          </label>

          {values.knowledge_scope === 'selected' && (
            <div className="space-y-3">
              <ErrorAlert message={sourceError} />
              {loadingSources ? (
                <Spinner label="Loading knowledge sources..." />
              ) : sources.length === 0 ? (
                <p className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-sm text-slate-500">
                  No documents or business information are available yet.
                </p>
              ) : (
                <>
                  {[
                    { title: 'Documents', items: documentSources },
                    { title: 'Business information', items: infoSources },
                  ].map(({ title, items }) => (
                    <fieldset key={title} className="rounded-lg border border-slate-200 bg-white p-3">
                      <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        {title} ({items.length})
                      </legend>
                      {items.length ? (
                        <div className="max-h-40 space-y-2 overflow-y-auto">
                          {items.map((source) => {
                            const key = `${source.source_type}:${source.source_id}`;
                            return (
                              <label key={key} className="flex cursor-pointer items-start gap-2 text-sm">
                                <input
                                  type="checkbox"
                                  checked={selectedSourceKeys.has(key)}
                                  onChange={(event) => toggleSource(source, event.target.checked)}
                                  className="mt-0.5 accent-indigo-600"
                                />
                                <span className="min-w-0 flex-1">
                                  <span className="block truncate text-slate-800">{source.label}</span>
                                  <span className="block text-xs text-slate-400">Index: {source.status}</span>
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      ) : (
                        <p className="text-xs text-slate-400">No {title.toLowerCase()} available.</p>
                      )}
                    </fieldset>
                  ))}
                  <p className="text-xs text-slate-500">
                    Selected {values.knowledge_sources.length} source{values.knowledge_sources.length === 1 ? '' : 's'}.
                    Sources must be indexed before they can be used to answer questions.
                  </p>
                </>
              )}
            </div>
          )}
        </section>
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button
            type="submit"
            loading={saving}
            disabled={values.knowledge_scope === 'selected' && loadingSources}
          >
            {agent ? 'Save changes' : 'Create agent'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
