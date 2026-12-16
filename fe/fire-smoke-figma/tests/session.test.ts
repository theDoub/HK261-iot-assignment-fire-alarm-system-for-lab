import test from 'node:test';
import assert from 'node:assert/strict';
import { detectionStatus } from '../src/app/sessionState';
import { incidentAlarmActive, mutedConfirmed, unmutedConfirmed, dismissConfirmed, physicalAlarm, deriveAlerts, formatSmoke, formatAge, formatTime } from '../src/app/sessionState';

const base = {
  coreiotConnected: true,
  acknowledged: false,
  ackAgoSec: null,
  node1: { online: true, temperature: 31.5, humidity: 60, smoke: 900, smokeFault: null, sensorFault: false, lastSeenAgoSec: 1 },
  node2: {
    online: true, buzzerStatus: false, ledStatus: false,
    fireStatus: 'NORMAL', muted: false, gatewayOnline: true, lastSeenAgoSec: 0.5,
  },
};

const snap = (overrides: object = {}) => ({ ...base, node2: { ...base.node2, ...overrides } });

test('local connectivity does not imply cloud detection or fresh status', () => {
  assert.deepEqual(detectionStatus(snap({ cloudDetectionReady: false })), {
    gateway: 'Gateway linked', detection: 'Local fallback mode', ready: false,
  });
  const ready = snap({ cloudDetectionReady: true });
  assert.equal(detectionStatus(ready).ready, true);
  assert.equal(detectionStatus({ ...ready, coreiotConnected: false }).ready, false);
  assert.equal(detectionStatus(snap()).detection, 'Detection unknown');
  assert.equal(detectionStatus(snap({ gatewayOnline: false, cloudDetectionReady: false })).gateway, 'Gateway link down');
  assert.equal(detectionStatus(snap({ cloudDetectionReady: true, lastSeenAgoSec: 30 })).ready, false);
  assert.equal(detectionStatus(null).ready, false);
});

test('an alarm is live when Node 2 reports a physical output and it is unacknowledged', () => {
  assert.equal(incidentAlarmActive(snap({ buzzerStatus: true })), true);
  assert.equal(incidentAlarmActive(snap({ ledStatus: true })), true);
  assert.equal(incidentAlarmActive(snap({ fireStatus: 'LOCAL_ALARM' })), true);
  assert.equal(incidentAlarmActive(snap({ muted: true })), true);
});

test('acknowledged or cleared alarms are not live', () => {
  assert.equal(incidentAlarmActive({ ...snap({ buzzerStatus: true }), acknowledged: true }), false);
  assert.equal(incidentAlarmActive(snap()), false);
});

test('last known alarm is held while online but stale, dropped when offline', () => {
  assert.equal(incidentAlarmActive(snap({ buzzerStatus: true, lastSeenAgoSec: 16 })), true);
  assert.equal(incidentAlarmActive(snap({ buzzerStatus: true, online: false })), false);
});

test('acknowledging hides the live alarm but the outputs are still physically on', () => {
  const acknowledged = { ...snap({ buzzerStatus: true }), acknowledged: true };
  assert.equal(incidentAlarmActive(acknowledged), false);
  assert.equal(physicalAlarm(acknowledged), true);
});

test('unmute needs fresh proof of sound, not just a cleared mute flag', () => {
  const confirmed = (changes: object) => unmutedConfirmed(snap({ buzzerStatus: true, ...changes }), 100000, 102000);
  assert.equal(confirmed({}), true);
  assert.equal(confirmed({ muted: true }), false);
  assert.equal(confirmed({ buzzerStatus: false }), false);
  assert.equal(confirmed({ online: false }), false);
  assert.equal(confirmed({ lastSeenAgoSec: 3 }), false);
});
test('mute needs a fresh online report newer than the command', () => {
  const issued = 100_000;
  const received = 102_000;
  const report = (secondsAgo: number) => snap({ lastSeenAgoSec: secondsAgo });
  assert.equal(mutedConfirmed(report(0.5), issued, received), true);
  assert.equal(mutedConfirmed(report(2.5), issued, received), false); // older than the command
  assert.equal(mutedConfirmed(report(16), issued, received + 20_000), false); // stale
  assert.equal(mutedConfirmed({ ...report(0.5), node2: { ...report(0.5).node2, online: false } }, issued, received), false);
  assert.equal(mutedConfirmed(snap({ buzzerStatus: true }), issued, received), false);
  assert.equal(mutedConfirmed(null, issued, received), false);
});

test('dismiss needs a fresh online normal report newer than the command', () => {
  const issued = 100_000;
  const received = 102_000;
  const report = (secondsAgo: number) => snap({ lastSeenAgoSec: secondsAgo });
  assert.equal(dismissConfirmed(report(0.5), issued, received), true);
  assert.equal(dismissConfirmed(report(2.5), issued, received), false); // older than the command
  assert.equal(dismissConfirmed(report(16), issued, received + 20_000), false); // stale
  assert.equal(dismissConfirmed({ ...report(0.5), node2: { ...report(0.5).node2, online: false } }, issued, received), false);
  assert.equal(dismissConfirmed(snap({ buzzerStatus: true }), issued, received), false);
  assert.equal(dismissConfirmed(snap({ ledStatus: true }), issued, received), false);
  assert.equal(dismissConfirmed(snap({ fireStatus: 'LOCAL_ALARM' }), issued, received), false);
  assert.equal(dismissConfirmed(snap({ muted: true }), issued, received), false);
  assert.equal(dismissConfirmed(null, issued, received), false);
});

test('dismissing resolves the alert and a new alarm creates a second alert', () => {
  const started = 1_700_000_000_000;
  const live = deriveAlerts(snap({ fireStatus: 'FIRE_ALARM', buzzerStatus: true }), [], null, started);
  assert.equal(live.alerts.length, 1);

  const dismissed = deriveAlerts(snap(), live.alerts, live.incident, started + 2000);
  assert.equal(dismissed.alerts.length, 1);
  assert.equal(dismissed.alerts[0].status, 'resolved');
  assert.equal(dismissed.incident, null);

  const again = deriveAlerts(snap({ fireStatus: 'FIRE_ALARM', buzzerStatus: true }), dismissed.alerts, dismissed.incident, started + 5000);
  assert.equal(again.alerts.length, 2);
  assert.equal(again.alerts[0].status, 'active');
  assert.equal(again.alerts[0].startedAt, started + 5000);
  assert.notEqual(again.alerts[0].id, dismissed.alerts[0].id);
  assert.equal(again.alerts[1].id, dismissed.alerts[0].id);
  assert.equal(again.alerts[1].status, 'resolved');
});

test('age formatting distinguishes never and elapsed', () => {
  assert.equal(formatAge(null), 'never');
  assert.equal(formatAge(0.4), 'just now');
  assert.equal(formatAge(15.6), '16s ago');
  assert.equal(formatAge(125), '2m ago');
  assert.match(formatTime(0), /\d{2}:\d{2}:\d{2}/);
});

test('incident lifecycle: active -> acknowledged -> resolved, keeping one entry', async () => {
  const { deriveAlerts } = await import('../src/app/sessionState');
  const started = 1_700_000_000_000;
  const live = deriveAlerts(snap({ buzzerStatus: true }), [], null, started);
  assert.equal(live.alerts.length, 1);
  assert.equal(live.alerts[0].status, 'active');
  assert.equal(live.alerts[0].startedAt, started);

  const acked = deriveAlerts(
    { ...snap({ buzzerStatus: true }), acknowledged: true },
    live.alerts,
    live.incident,
    started + 1000,
  );
  assert.equal(acked.alerts.length, 1);
  assert.equal(acked.alerts[0].status, 'acknowledged');
  assert.equal(acked.alerts[0].startedAt, started);

  const cleared = deriveAlerts(snap(), acked.alerts, acked.incident, started + 2000);
  assert.equal(cleared.alerts.length, 1);
  assert.equal(cleared.alerts[0].status, 'resolved');
  assert.equal(cleared.incident, null);

  const expired = deriveAlerts(snap(), cleared.alerts, cleared.incident, started + 200_000);
  assert.equal(expired.alerts.length, 0);
});

test('smoke shows fresh Node 1 millivolts or the reported fault', () => {
  assert.equal(formatSmoke(base.node1), '900 mV');
  assert.equal(formatSmoke({ ...base.node1, online: false }), 'Unavailable');
  assert.equal(formatSmoke({ ...base.node1, smoke: null }), 'Unavailable');
  for (const smokeFault of ['warming', 'invalid', 'saturated'] as const) {
    assert.equal(formatSmoke({ ...base.node1, smoke: null, smokeFault }), smokeFault);
  }
});
