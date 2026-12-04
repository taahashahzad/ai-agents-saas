import { useState } from 'react';
import Button from '../Button';
import ErrorAlert from '../ErrorAlert';
import Input from '../Input';
import Modal from '../Modal';

export default function OperationsListDialog({
  title, itemLabel, entries, summarize, createItem, renderFields, emptyMessage,
  getKey = (entry) => entry.id, getRemovalBlock, canAdd = true,
  canManage, saving, error, onClearError, onClose, onSave,
}) {
  const [query, setQuery] = useState('');
  const [editor, setEditor] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [feedback, setFeedback] = useState('');
  const item = editor?.item;
  const isNew = editor?.isNew;
  const original = item && !isNew && entries.find((entry) => getKey(entry) === editor.key);
  const removalBlock = original && getRemovalBlock?.(original);
  const search = query.trim().toLowerCase();
  const rows = entries.map((entry) => ({ entry, ...summarize(entry) })).filter((row) =>
    [row.name, row.description, row.value].filter(Boolean).join(' ').toLowerCase().includes(search));
  const itemName = itemLabel[0].toUpperCase() + itemLabel.slice(1);

  function openItem(entry, creating = false) {
    onClearError();
    setFeedback('');
    setEditor({ item: entry, key: creating ? null : getKey(entry), isNew: creating });
  }

  function returnToList() {
    onClearError();
    setEditor(null);
    setRemoving(false);
  }

  async function saveItem(event) {
    event.preventDefault();
    const updated = isNew ? [...entries, item] : entries.map((entry) => getKey(entry) === editor.key ? item : entry);
    const message = isNew ? `${itemName} added.` : `${itemName} updated.`;
    if (await onSave(updated, message)) {
      if (isNew) setQuery('');
      setFeedback(message);
      returnToList();
    }
  }

  async function removeItem() {
    const message = `${itemName} removed.`;
    if (await onSave(entries.filter((entry) => getKey(entry) !== editor.key), message)) {
      setFeedback(message);
      returnToList();
    }
  }

  return <Modal key={removing ? 'remove' : isNew ? 'add' : editor?.key ?? 'list'}
    title={removing ? `Remove ${itemLabel}?` : item ? `${isNew ? 'Add' : canManage ? 'Edit' : 'View'} ${itemLabel}` : title}
    locked={saving} maxWidth="max-w-2xl" onClose={onClose}
    headerActions={!item && canManage && (
      <Button disabled={!canAdd} onClick={() => openItem(createItem(), true)}>Add {itemLabel}</Button>
    )}>
    {removing ? (
      <div className="space-y-4">
        <p className="break-words text-sm text-slate-600">Remove {summarize(original || item).name}?</p>
        <ErrorAlert message={error} />
        <div className="flex justify-end gap-2">
          <Button variant="secondary" disabled={saving} onClick={() => { onClearError(); setRemoving(false); }}>Cancel</Button>
          <Button variant="danger" loading={saving} onClick={removeItem}>Remove {itemLabel}</Button>
        </div>
      </div>
    ) : item ? (
      <form className="space-y-5" onSubmit={saveItem}>
        <fieldset disabled={!canManage || saving}>
          {renderFields(item, (key, value) => setEditor((current) => ({
            ...current, item: { ...current.item, [key]: value },
          })))}
        </fieldset>
        <ErrorAlert message={error} />
        {canManage && removalBlock && <p className="text-sm text-slate-500">{removalBlock}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          {canManage && !isNew && !removalBlock && (
            <Button variant="ghost" className="mr-auto" disabled={saving} onClick={() => {
              onClearError();
              setRemoving(true);
            }}>Remove {itemLabel}</Button>
          )}
          <Button variant="secondary" disabled={saving} onClick={returnToList}>Back to list</Button>
          {canManage && <Button type="submit" loading={saving}>Save {itemLabel}</Button>}
        </div>
      </form>
    ) : (
      <div className="space-y-3">
        {feedback && <p role="status" className="text-sm text-emerald-700">{feedback}</p>}
        {entries.length > 0 && <Input id="operations-list-search" label={`Search ${itemLabel}s`} type="search"
          value={query} onChange={(event) => setQuery(event.target.value)} />}
        {!rows.length && <p className="py-2 text-sm text-slate-500">
          {entries.length ? 'No matches.' : emptyMessage}
        </p>}
        <ul className="divide-y divide-slate-200">
          {rows.map(({ entry, name, description, value }) => (
            <li key={getKey(entry)}>
              <button type="button" onClick={() => openItem(entry)}
                className="flex w-full items-center justify-between gap-3 rounded-md px-2 py-3 text-left hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-600">
                <span className="min-w-0">
                  <span className="block break-words text-sm font-medium text-slate-900">{name}</span>
                  {description && <span className="block break-words text-xs text-slate-500">{description}</span>}
                </span>
                {value && <span className="shrink-0 text-sm tabular-nums text-slate-700">{value}</span>}
              </button>
            </li>
          ))}
        </ul>
      </div>
    )}
  </Modal>;
}
