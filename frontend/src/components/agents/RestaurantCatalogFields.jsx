import Button from '../Button';
import Input from '../Input';
import Select from '../Select';
import Textarea from '../Textarea';

export function Toggle({ checked, onChange, children }) {
  return <label className="flex items-center gap-2 text-sm">
    <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
    {children}
  </label>;
}

function CatalogFields({ row, prefix, nameLabel, onEdit, currency, decimals, autoFocus }) {
  const change = (field) => (event) => onEdit(field, event.target.value);
  const multiplier = 10 ** decimals;
  return (
    <div className="grid gap-3 sm:grid-cols-[2fr_1fr_auto]">
      <Input id={prefix + '-name'} label={nameLabel} value={row.name} maxLength={100}
        autoFocus={autoFocus} required onChange={change('name')} />
      <Input id={prefix + '-price'} label={`Price (${currency})`} type="number" min={0}
        max={100000000 / multiplier} step={1 / multiplier}
        value={row.priceInput ?? (row.price_minor === '' ? '' : (row.price_minor / multiplier).toFixed(decimals))}
        required onChange={change('priceInput')} />
      <div className="self-end pb-2.5">
        <Toggle checked={row.available} onChange={(value) => onEdit('available', value)}>Available</Toggle>
      </div>
    </div>
  );
}

export function MenuFields({ item, menu, onEdit, currency, decimals, autoFocus }) {
  const prefix = 'menu-item';
  const attributes = item.attributes || [];
  function editAttribute(position, key, value) {
    onEdit('attributes', attributes.map((attribute, i) => i === position ? { ...attribute, [key]: value } : attribute));
  }
  return <div className="space-y-4">
    <CatalogFields row={item} prefix={prefix} nameLabel="Item name" onEdit={onEdit} autoFocus={autoFocus}
      currency={currency} decimals={decimals} />
    <details className="rounded-lg border border-slate-200" onInvalid={(event) => { event.currentTarget.open = true; }}>
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-slate-700">Optional details</summary>
      <div className="space-y-3 border-t border-slate-200 p-4">
        <fieldset className="space-y-1 text-sm">
          <legend>Optional add-ons charged per unit</legend>
          {menu.filter(v => v.id !== item.id).map(v =>
            <Toggle key={v.id} checked={item.addons?.includes(v.id) || false} onChange={enabled =>
              onEdit('addons', enabled ? [...(item.addons || []), v.id] : item.addons.filter(id => id !== v.id))}>
              {v.name} {v.size}
            </Toggle>)}
        </fieldset>
        <Input id="menu-aliases" label="Aliases (comma separated)" defaultValue={(item.aliases || []).join(', ')}
          onChange={e => onEdit('aliases', e.target.value.split(',').map(v => v.trim()).filter(Boolean))} />
        <Textarea id={prefix + '-description'} label="Description" value={item.description ?? ''}
          maxLength={250} rows={2} onChange={(event) => onEdit('description', event.target.value)} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Input id={prefix + '-category'} label="Category" placeholder="Pizza" value={item.category ?? ''}
            maxLength={60} onChange={(event) => onEdit('category', event.target.value)} />
          <Input id={prefix + '-size'} label="Size" placeholder="Large" value={item.size ?? ''}
            maxLength={60} onChange={(event) => onEdit('size', event.target.value)} />
        </div>
        {attributes.map((attribute, position) => (
          <div key={position} className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_auto]">
            <Input id={prefix + '-field-' + position} label="Custom field name" placeholder="Crust"
              value={attribute.label} maxLength={40} required
              onChange={(event) => editAttribute(position, 'label', event.target.value)} />
            <Input id={prefix + '-value-' + position} label="Value" placeholder="Thin"
              value={attribute.value} maxLength={100} required
              onChange={(event) => editAttribute(position, 'value', event.target.value)} />
            <Button variant="ghost" onClick={() => onEdit('attributes', attributes.filter((_, i) => i !== position))}>
              Remove field
            </Button>
          </div>
        ))}
        <Button variant="secondary" disabled={attributes.length >= 6}
          onClick={() => onEdit('attributes', [...attributes, { label: '', value: '' }])}>Add custom field</Button>
      </div>
    </details>
  </div>;
}

export function DealFields({ deal, menu, onEdit, currency, decimals, autoFocus }) {
  const prefix = 'menu-deal';
  const options = menu.filter((item) => item.id && item.name).map((item) => ({
    value: item.id, label: [item.name, item.size, item.category].filter(Boolean).join(' · '),
  }));
  function editLine(position, key, value) {
    onEdit('items', deal.items.map((line, i) => i === position ? { ...line, [key]: value } : line));
  }
  return <div className="space-y-4">
    <CatalogFields row={deal} prefix={prefix} nameLabel="Deal name" onEdit={onEdit} autoFocus={autoFocus}
      currency={currency} decimals={decimals} />
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-sm font-medium text-slate-900">Included menu items</h3>
      <Button variant="secondary" disabled={deal.items.length >= Math.min(12, options.length)}
        onClick={() => onEdit('items', [{ item_id: '', quantity: 1 }, ...deal.items])}>Add included item</Button>
    </div>
    {deal.items.map((line, position) => (
      <div key={position} className="grid items-end gap-2 sm:grid-cols-[2fr_1fr_auto]">
        <Select id={prefix + '-item-' + position} label="Included menu item" placeholder="Choose an item"
          value={line.item_id} required options={options.filter(({ value }) =>
            value === line.item_id || !deal.items.some((item) => item.item_id === value))}
          onChange={(event) => editLine(position, 'item_id', event.target.value)} />
        <Input id={prefix + '-quantity-' + position} label="Quantity" type="number" min={1} max={99}
          value={line.quantity} required onChange={(event) => editLine(position, 'quantity', event.target.value)} />
        <Button variant="ghost" disabled={deal.items.length === 1}
          onClick={() => onEdit('items', deal.items.filter((_, i) => i !== position))}>Remove line</Button>
      </div>
    ))}
    <details className="rounded-lg border border-slate-200">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-slate-700">Optional details</summary>
      <div className="border-t border-slate-200 p-4">
        <Textarea id={prefix + '-description'} label="Description" value={deal.description ?? ''}
          maxLength={250} rows={2} onChange={(event) => onEdit('description', event.target.value)} />
      </div>
    </details>
  </div>;
}
