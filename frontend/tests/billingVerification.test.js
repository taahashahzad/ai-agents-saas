import test from 'node:test';
import assert from 'node:assert/strict';
import { refreshBillingIdentity } from '../src/services/billingVerification.js';

test('refreshes the signed token even when the local profile already looks verified', async () => {
  const calls = [];
  const user = {
    emailVerified: true,
    async reload() { calls.push('profile'); },
    async getIdToken(force) { calls.push(force); },
  };
  await refreshBillingIdentity({ currentUser: user });
  assert.deepEqual(calls, ['profile', true]);
});

test('stops when the user signs out while verification is being checked', async () => {
  const auth = { currentUser: { async reload() { auth.currentUser = null; } } };
  await assert.rejects(refreshBillingIdentity(auth), /account changed/);
});
