import { useId, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useDebouncedSearch, useReport } from './adminApi';

export function useBusinessFilter() {
  const [params, setParams] = useSearchParams();
  const business = params.get('business_id') || '';
  function setBusiness(id) {
    const next = new URLSearchParams(params);
    if (id) next.set('business_id', id);
    else next.delete('business_id');
    setParams(next);
  }
  return [business, setBusiness];
}

function ScopeForm({ business, onChange }) {
  const [draft, setDraft] = useState(business);
  const search = useDebouncedSearch(draft.trim());
  const options = useReport('/business-options', { search });
  const id = useId();
  function apply(event) {
    event.preventDefault();
    const value = draft.trim();
    const match = options.data?.items.find((row) => row.name === value || row.id === value);
    onChange(match?.id || value);
  }

  return <form className="admin-toolbar" onSubmit={apply}>
    <label>Business filter
      <input className="admin-control" type="search" list={id} value={draft} maxLength={128}
        placeholder="Name or business ID" onChange={(event) => setDraft(event.target.value)} />
    </label>
    <datalist id={id}>
      {options.data?.items.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}
    </datalist>
    <button className="admin-control" type="submit">Apply business</button>
    {business && <button className="admin-control" type="button" onClick={() => onChange('')}>All businesses</button>}
  </form>;
}

export function BusinessScope({ business, onChange }) {
  return <ScopeForm key={business} business={business} onChange={onChange} />;
}
