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

function CatalogFields({ row, prefix, nameLabel, onEdit }) {
  const change = (field) => (event) => onEdit(field, event.target.value);
  return <>
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <Input id={prefix + '-name'} label={nameLabel} value={row.name} maxLength={100}
        required onChange={change('name')} />
      <Input id={prefix + '-id'} label="ID" value={row.id} pattern="[a-z0-9][a-z0-9_\-]{0,39}"
        maxLength={40} required onChange={change('id')} />
      <Input id={prefix + '-price'} label="Price (minor units)" type="number" min={0} max={100000000}
        value={row.price_minor} required onChange={change('price_minor')} />
      <div className="self-end pb-2.5">
        <Toggle checked={row.available} onChange={(value) => onEdit('available', value)}>Available</Toggle>
      </div>
    </div>
    <Textarea id={prefix + '-description'} label="Description" value={row.description ?? ''}
      maxLength={250} rows={2} onChange={change('description')} />
  </>;
}

export function MenuFields({ item, index, onEdit, onRemove }) {
  const prefix = 'menu-item-' + index;
  const attributes = item.attributes || [];
  function editAttribute(position, key, value) {
    onEdit('attributes', attributes.map((attribute, i) => i === position ? { ...attribute, [key]: value } : attribute));
  }
  return <div className="space-y-3 rounded-lg border border-slate-200 p-3">
    <CatalogFields row={item} prefix={prefix} nameLabel="Item name" onEdit={onEdit} />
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
    <div className="flex flex-wrap justify-between gap-2">
      <Button variant="secondary" disabled={attributes.length >= 6}
        onClick={() => onEdit('attributes', [...attributes, { label: '', value: '' }])}>Add custom field</Button>
      <Button variant="ghost" onClick={onRemove}>Remove item</Button>
    </div>
  </div>;
}

export function DealFields({ deal, index, menu, onEdit, onRemove }) {
  const prefix = 'menu-deal-' + index;
  const options = menu.filter((item) => item.id && item.name).map((item) => ({
    value: item.id, label: [item.name, item.size, '(' + item.id + ')'].filter(Boolean).join(' '),
  }));
  function editLine(position, key, value) {
    onEdit('items', deal.items.map((line, i) => i === position ? { ...line, [key]: value } : line));
  }
  return <div className="space-y-3 rounded-lg border border-slate-200 p-3">
    <CatalogFields row={deal} prefix={prefix} nameLabel="Deal name" onEdit={onEdit} />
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
    <div className="flex flex-wrap justify-between gap-2">
      <Button variant="secondary" disabled={deal.items.length >= Math.min(12, options.length)}
        onClick={() => onEdit('items', [...deal.items, { item_id: '', quantity: 1 }])}>Add included item</Button>
      <Button variant="ghost" onClick={onRemove}>Remove deal</Button>
    </div>
  </div>;
}
