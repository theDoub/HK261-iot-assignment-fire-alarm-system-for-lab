import test from 'node:test';
import assert from 'node:assert/strict';
import {
  approvalBlockers,
  buildConfirmRequest,
  buildPairingRequest,
  confirmBlockers,
  formatMac,
  isHelloFresh,
  pairingErrorMessage,
  parseChannel,
  reviewChanged,
  stationFreshnessChanged,
} from '../src/app/pairingState';
import type { PairingSnapshot } from '../src/app/api';

const hello = (mac: string, generation: number, overrides: object = {}) => ({
  mac, generation, ageSec: 10, fresh: true, ...overrides,
});

const observed = (): PairingSnapshot => ({
  seen: {
    node1: hello('aabbccddeeff', 0),
    node2: hello('112233445566', 0),
  },
  approved: null,
  revision: 'rev-1',
});

const approved = (overrides: Partial<NonNullable<PairingSnapshot['approved']>> = {}): PairingSnapshot => ({
  seen: {
    node1: hello('aabbccddeeff', 2),
    node2: hello('112233445566', 2),
  },
  approved: {
    macs: { node1: 'aabbccddeeff', node2: '112233445566' },
    states: { node1: 'active', node2: 'active' },
    generation: 2,
    channel: 6,
    confirmed: false,
    ...overrides,
  },
  revision: 'rev-2',
});

test('MAC formatting groups uppercase hex pairs and keeps unexpected input', () => {
  assert.equal(formatMac('aabbccddeeff'), 'AA:BB:CC:DD:EE:FF');
  assert.equal(formatMac('not-a-mac'), 'not-a-mac');
});

test('channel accepts only whole numbers 1 to 13', () => {
  assert.deepEqual(parseChannel('6'), { ok: true, channel: 6 });
  assert.deepEqual(parseChannel(' 1 '), { ok: true, channel: 1 });
  assert.deepEqual(parseChannel('13'), { ok: true, channel: 13 });
  for (const bad of ['', '0', '14', '-1', '6.5', 'abc', '6e1', '999999999999999999999']) {
    assert.equal(parseChannel(bad).ok, false, bad);
  }
});

test('hello freshness requires the backend fresh flag and age within 90 s', () => {
  assert.equal(isHelloFresh(hello('aabbccddeeff', 0)), true);
  assert.equal(isHelloFresh(hello('aabbccddeeff', 0, { fresh: false })), false);
  assert.equal(isHelloFresh(hello('aabbccddeeff', 0, { ageSec: 91, fresh: true })), false);
  assert.equal(isHelloFresh(undefined), false);
});

test('approval needs fresh hellos from two distinct stations', () => {
  assert.deepEqual(approvalBlockers(observed()), []);
  const stale = observed();
  stale.seen.node2 = hello('112233445566', 0, { fresh: false });
  assert.equal(approvalBlockers(stale).length, 1);
  const same = observed();
  same.seen.node2 = hello('AABBCCDDEEFF', 0);
  assert.equal(approvalBlockers(same).length, 1);
  assert.equal(approvalBlockers({ ...observed(), seen: {} }).length, 2);
});

test('first approval requires verification and a validated channel', () => {
  const pairing = observed();
  const missingVerify = buildPairingRequest(pairing, { channel: '6', verified: false, revokedReplacement: false });
  assert.equal(missingVerify.ok, false);
  const badChannel = buildPairingRequest(pairing, { channel: '14', verified: true, revokedReplacement: false });
  assert.equal(badChannel.ok, false);
  assert.deepEqual(buildPairingRequest(pairing, { channel: '6', verified: true, revokedReplacement: false }), {
    ok: true,
    action: 'approve',
    body: { revision: 'rev-1', verified: true, channel: 6 },
  });
});

test('rotation requires both station verification and revoked replaced login', () => {
  const pairing = approved();
  assert.equal(buildPairingRequest(pairing, { channel: '11', verified: false, revokedReplacement: true }).ok, false);
  assert.equal(buildPairingRequest(pairing, { channel: '11', verified: true, revokedReplacement: false }).ok, false);
  assert.deepEqual(buildPairingRequest(pairing, { channel: '11', verified: true, revokedReplacement: true }), {
    ok: true,
    action: 'rotate',
    body: { revision: 'rev-2', verified: true, channel: 11 },
  });
});

test('confirmation needs active ACKs, fresh matching identities/generation, and omits channel', () => {
  const pairing = approved();
  assert.equal(confirmBlockers(pairing).length, 0);
  const draft = buildConfirmRequest(pairing, { verified: true });
  assert.deepEqual(draft, {
    ok: true,
    action: 'confirm',
    body: { revision: 'rev-2', verified: true },
  });
  assert.ok(draft.ok);
  assert.equal('channel' in draft.body, false);
  assert.equal(buildConfirmRequest(pairing, { verified: false }).ok, false);
  assert.equal(buildConfirmRequest(observed(), { verified: true }).ok, false);

  for (const bad of [
    approved({ states: { node1: 'active', node2: 'staged' } }),
    approved({ states: { node1: 'pending', node2: 'pending' } }),
    { ...pairing, seen: { ...pairing.seen, node1: hello('aabbccddeeff', 2, { fresh: false }) } },
    { ...pairing, seen: { ...pairing.seen, node2: hello('112233445566', 2, { ageSec: 120, fresh: true }) } },
    { ...pairing, seen: { ...pairing.seen, node1: hello('ffffffffffff', 2) } },
    { ...pairing, seen: { ...pairing.seen, node2: hello('112233445566', 1) } },
    approved({ confirmed: true }),
  ]) {
    assert.ok(confirmBlockers(bad).length > 0);
    assert.equal(buildConfirmRequest(bad, { verified: true }).ok, false);
  }
});

test('review changes when the revision changes', () => {
  const a = observed();
  assert.equal(reviewChanged(null, a), true);
  assert.equal(reviewChanged(a, { ...a }), false);
  assert.equal(reviewChanged(a, { ...a, revision: 'rev-9' }), true);
});

test('station freshness change is detected only when a hello crosses the fresh boundary', () => {
  const a = observed();
  // Age ticking while still fresh must not invalidate attestations.
  const aged = { ...a, seen: { node1: { ...a.seen.node1!, ageSec: 40 }, node2: { ...a.seen.node2!, ageSec: 40 } } };
  assert.equal(stationFreshnessChanged(a, aged), false);
  const stale = { ...a, seen: { ...a.seen, node2: { ...a.seen.node2!, fresh: false } } };
  assert.equal(stationFreshnessChanged(a, stale), true);
  const timedOut = { ...a, seen: { ...a.seen, node1: { ...a.seen.node1!, ageSec: 120, fresh: true } } };
  assert.equal(stationFreshnessChanged(a, timedOut), true);
  assert.equal(stationFreshnessChanged(stale, a), true);
});

test('gateway pairing errors map to actionable messages', () => {
  assert.match(pairingErrorMessage({ status: 401, message: 'HTTP 401' }), /X-Gateway-Token/);
  assert.match(pairingErrorMessage({ status: 403, message: 'HTTP 403' }), /GATEWAY_API_TOKEN/);
  assert.equal(pairingErrorMessage({ status: 409, message: 'Wait for recent hellos from both roles' }), 'Wait for recent hellos from both roles');
  assert.match(pairingErrorMessage({ status: 0, message: 'Cannot reach the gateway at http://x' }), /Cannot reach/);
  assert.match(pairingErrorMessage({ status: 500, message: 'Gateway /api/pairing failed (HTTP 500)' }), /HTTP 500/);
});
