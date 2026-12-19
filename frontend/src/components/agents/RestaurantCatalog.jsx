import OperationsListDialog from './OperationsListDialog';
import { DealFields, MenuFields } from './RestaurantCatalogFields';

export default function RestaurantCatalog({ settings, section, ...dialogProps }) {
  const { menu, deals, currency, currency_decimals: decimals } = settings;
  const isDeal = section === 'deals';
  const entries = isDeal ? deals : menu;
  const price = new Intl.NumberFormat(undefined, {
    style: 'currency', currency, currencyDisplay: 'code',
    minimumFractionDigits: decimals, maximumFractionDigits: decimals,
  });

  function summarize(entry) {
    const details = isDeal
      ? [`${entry.items.length} included menu ${entry.items.length === 1 ? 'item' : 'items'}`]
      : [entry.category, entry.size];
    return {
      name: entry.name,
      description: [...details, !entry.available && 'Unavailable'].filter(Boolean).join(' · '),
      value: price.format(entry.price_minor / 10 ** decimals),
    };
  }

  return <OperationsListDialog {...dialogProps} title={isDeal ? 'Deals' : 'Menu'}
    itemLabel={isDeal ? 'deal' : 'item'} entries={entries} summarize={summarize}
    canAdd={isDeal ? deals.length < 30 && menu.length > 0 : menu.length < 100}
    emptyMessage={isDeal ? (menu.length ? 'No deals yet.' : 'Add a menu item before creating a deal.') : 'No menu items yet.'}
    getRemovalBlock={isDeal ? undefined : (entry) =>
      deals.some((deal) => deal.items.some((line) => line.item_id === entry.id))
        && 'Remove this item from its deals before removing it from the menu.'}
    createItem={() => ({
      id: crypto.randomUUID(), name: '', price_minor: '', available: true, description: '',
      ...(isDeal ? { items: [{ item_id: '', quantity: 1 }] } : { category: '', size: '', attributes: [] }),
    })}
    renderFields={(entry, onEdit) => isDeal
      ? <DealFields deal={entry} menu={menu} onEdit={onEdit} currency={currency} decimals={decimals} autoFocus={dialogProps.canManage} />
      : <MenuFields menu={menu} item={entry} onEdit={onEdit} currency={currency} decimals={decimals} autoFocus={dialogProps.canManage} />}
  />;
}
