import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { buildSync } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

function components(name) {
  const result = buildSync({
    entryPoints: ['src/components/agents/' + name + '.jsx'], bundle: true,
    platform: 'node', jsx: 'automatic', format: 'cjs', packages: 'external', write: false,
  });
  const mod = { exports: {} };
  new Function('module', 'exports', 'require', result.outputFiles[0].text)(mod, mod.exports, createRequire(import.meta.url));
  return mod.exports;
}
const { Calendar, ManualBooking, StaffActions } = components('RequestTools');
const { Services, RestaurantRules } = components('BookingSettingsFields');
const render = (component, props) => renderToStaticMarkup(React.createElement(component, props));

test('restaurant configuration and clinic services render with distinct settings', () => {
  const restaurant = render(RestaurantRules, { draft: { delivery_zones: [], tables: [], combinations: [], weekly_hours: [], closures: [],
    manual_approval: false, scheduling_enabled: false, dine_in_enabled: false } });
  assert.match(restaurant, /Add table combination/);
  assert.match(restaurant, /Opening hours/);
  assert.match(render(Services, { booking: { services: [] }, doctors: [] }), /Add service/);
});

test('calendar and manual booking use date and provider fields', () => {
  for (const view of ['Day', 'Week', 'Month']) {
    const output = render(Calendar, { view, rows: [], tables: [] });
    const count = output.match(/min-h-24/g).length;
    assert.ok(view === 'Day' ? count === 1 : view === 'Week' ? count === 7 : count >= 28);
  }
  const booking = render(ManualBooking, { clinic: true, settings: { services: [], resources: [{id:'a', name:'Dr A'}] } });
  assert.match(booking, /Dr A/);
});

test('only authorized transitions appear and clinic confirmation has a dedicated handler', () => {
  const request = { status: 'pending', details: {}, transitions: ['confirmed','cancelled'] };
  const output = render(StaffActions, { request, clinic: true, labels: { confirmed: 'Confirm' } });
  assert.doesNotMatch(output, />Confirm</);
  assert.match(output, /Cancel request/);
});
