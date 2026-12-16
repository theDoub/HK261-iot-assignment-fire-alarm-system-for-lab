#!/usr/bin/env node
/*
 * Self-check for fire_alarm_detection.json.
 *
 * Runs the chain's real JavaScript against a minimal rule-engine emulator so the
 * cadence dedupe, gap reset, sparse-channel recovery, alarm lifecycle, versioned
 * sync RPC and once-per-episode notification routing are all exercised, not just
 * read. Run: node CoreIOT/test_detection.js
 */
'use strict';

const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');

const SENSOR = 'Fire_Sensor_Test';
const ACTUATOR = 'Fire_Actuator_Test';
const STEP_MS = 5000;
const BASE_TS = 1796680000000;

const chain = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'fire_alarm_detection.json'), 'utf8'),
);
const nodes = chain.metadata.nodes;
const connections = chain.metadata.connections;

assert.equal(chain.metadata.firstNodeIndex, 0, 'chain must start at Filter Fire Telemetry');

function nodeIndex(name) {
  const index = nodes.findIndex((node) => node.name === name);
  assert.notEqual(index, -1, `missing rule node ${name}`);
  return index;
}

function inbound(index) {
  return connections.filter((connection) => connection.toIndex === index);
}

function outbound(index, type) {
  return connections.filter((connection) => connection.fromIndex === index && connection.type === type);
}

function runScript(source, msg, metadata, msgType) {
  assert.equal(typeof source, 'string', 'expected a JS script');
  // ThingsBoard executes rule-node scripts with these three bindings in scope.
  return new Function('msg', 'metadata', 'msgType', source)(msg, metadata, msgType);
}

/** Minimal synchronous emulator for the rule node types this chain uses. */
class RuleEngine {
  constructor() {
    this.attributes = {};
    this.alarm = null;
    this.alarmCount = 0;
    this.clearCount = 0;
    this.updatedCount = 0;
    this.notifications = [];
    this.restCalls = [];
    this.rpcs = [];
    this.routed = 0;
  }

  send(msg, metadata = {}, msgType = 'POST_TELEMETRY_REQUEST') {
    const message = {
      msg,
      metadata: { deviceName: SENSOR, ...metadata },
      msgType,
    };
    this._route(0, message, 0);
    return this;
  }

  _route(index, message, depth) {
    assert.ok(depth < 100, 'rule chain routing did not terminate');
    const node = nodes[index];
    this.routed += 1;
    for (const relation of this._run(node, message, depth)) {
      for (const connection of outbound(index, relation)) {
        const cloned = {
          msg: JSON.parse(JSON.stringify(message.msg)),
          metadata: { ...message.metadata },
          msgType: message.msgType,
        };
        this._route(connection.toIndex, cloned, depth + 1);
      }
    }
  }

  _run(node, message, depth) {
    const configuration = node.configuration || {};
    switch (node.type) {
      case 'org.thingsboard.rule.engine.filter.TbJsFilterNode': {
        const passed = runScript(configuration.jsScript, message.msg, message.metadata, message.msgType);
        return [passed ? 'True' : 'False'];
      }
      case 'org.thingsboard.rule.engine.metadata.TbGetAttributesNode': {
        for (const name of configuration.serverAttributeNames || []) {
          if (Object.prototype.hasOwnProperty.call(this.attributes, name)) {
            message.metadata[`ss_${name}`] = String(this.attributes[name]);
          }
        }
        return ['Success'];
      }
      case 'org.thingsboard.rule.engine.transform.TbTransformMsgNode': {
        const result = runScript(configuration.jsScript, message.msg, message.metadata, message.msgType);
        assert.ok(result && typeof result === 'object', `${node.name} must return a message envelope`);
        message.msg = result.msg;
        message.metadata = result.metadata;
        message.msgType = result.msgType;
        return ['Success'];
      }
      case 'org.thingsboard.rule.engine.telemetry.TbMsgAttributesNode': {
        assert.ok(message.msg && typeof message.msg === 'object', `${node.name} expects an object message`);
        Object.assign(this.attributes, message.msg);
        return ['Success'];
      }
      case 'org.thingsboard.rule.engine.action.TbCreateAlarmNode': {
        const details = runScript(configuration.alarmDetailsBuildJs, message.msg, message.metadata, message.msgType);
        if (this.alarm === null) {
          this.alarm = { type: configuration.alarmType, severity: configuration.severity, details };
          this.alarmCount += 1;
          return ['Created'];
        }
        this.alarm.details = details;
        this.updatedCount += 1;
        return ['Updated'];
      }
      case 'org.thingsboard.rule.engine.action.TbClearAlarmNode': {
        if (this.alarm === null) {
          return [];
        }
        message.metadata.prevAlarmDetails = JSON.stringify(this.alarm.details);
        const details = runScript(configuration.alarmDetailsBuildJs, message.msg, message.metadata, message.msgType);
        this.alarm = null;
        this.clearCount += 1;
        this.lastClearedDetails = details;
        return ['Cleared'];
      }
      case 'org.thingsboard.rule.engine.transform.TbChangeOriginatorNode': {
        assert.equal(configuration.originatorSource, 'ENTITY', `${node.name} must select by entity name`);
        message.metadata.deviceName = configuration.entityNamePattern;
        message.metadata.originatorDevice = configuration.entityNamePattern;
        return ['Success'];
      }
      case 'org.thingsboard.rule.engine.rpc.TbSendRPCRequestNode': {
        this.rpcs.push({ device: message.metadata.deviceName, ...message.msg });
        return ['Success'];
      }
      case 'org.thingsboard.rule.engine.notification.TbNotificationNode': {
        this.notifications.push({ device: message.metadata.deviceName, ...configuration, msg: message.msg });
        return [];
      }
      case 'org.thingsboard.rule.engine.rest.TbRestApiCallNode': {
        this.restCalls.push({ url: configuration.restEndpointUrlPattern, method: configuration.requestMethod, msg: message.msg });
        return ['Success'];
      }
      default:
        throw new Error(`unsupported rule node type in test emulator: ${node.type}`);
    }
  }
}

function feed(engine, values, ts) {
  engine.send({ ...values, sampleTs: ts });
  const attrs = engine.attributes;
  return {
    status: attrs.fireStatus,
    abnormal: attrs.abnormalCount,
    normal: attrs.normalCount,
    revision: attrs.alarmRevision,
    triggerTemp: attrs.triggerTemp,
    triggerSmoke: attrs.triggerSmoke,
  };
}

function episode(engine, samples, startTs = BASE_TS) {
  let ts = startTs;
  let state;
  samples.forEach((values, index) => {
    if (index > 0) {
      ts += STEP_MS;
    }
    state = feed(engine, values, ts);
  });
  return state;
}

function lastRpc(engine) {
  assert.ok(engine.rpcs.length > 0, 'expected at least one RPC');
  return engine.rpcs[engine.rpcs.length - 1];
}

/* ---------------------------------------------------------------- structure */

assert.equal(chain.ruleChain.root, false, 'this must stay a non-root rule chain');
assert.equal(
  chain.ruleChain.name,
  'Fire Alarm Detection',
  'the Root Rule Chain routes to this chain by name',
);

const notificationNode = nodes[nodeIndex('Notify Fire Alarm')];
assert.equal(
  notificationNode.type,
  'org.thingsboard.rule.engine.notification.TbNotificationNode',
  'T13 must use the genuine tenant notification node',
);
assert.deepEqual(
  notificationNode.configuration.templateId,
  { entityType: 'NOTIFICATION_TEMPLATE', id: '00000000-0000-0000-0000-000000000000' },
  'templateId must keep the documented placeholder shape until configure_notifications.py patches it',
);
assert.deepEqual(
  notificationNode.configuration.targets,
  ['00000000-0000-0000-0000-000000000000'],
  'targets must keep the documented placeholder until configure_notifications.py patches it',
);
const notificationInbound = inbound(nodeIndex('Notify Fire Alarm'));
assert.equal(notificationInbound.length, 1, 'notification node must have exactly one inbound edge');
assert.equal(notificationInbound[0].type, 'Created', 'notification must fire only on alarm creation');
assert.equal(
  notificationInbound[0].fromIndex,
  nodeIndex('Create Fire Alarm'),
  'notification must hang off Create Fire Alarm',
);

const syncNode = nodes[nodeIndex('Sync Buzzer and LED')];
assert.equal(syncNode.type, 'org.thingsboard.rule.engine.rpc.TbSendRPCRequestNode');
const syncInbound = inbound(nodeIndex('Build Versioned Alarm RPC'));
assert.equal(syncInbound.length, 1, 'versioned RPC builder must have one inbound edge');
assert.equal(syncInbound[0].fromIndex, nodeIndex('Select Sync Actuator'));
assert.equal(
  inbound(nodeIndex('Select Sync Actuator'))[0].fromIndex,
  nodeIndex('Check Sync Needed'),
  'versioned sync must be gated on a real revision before reaching the actuator',
);
assert.equal(
  inbound(nodeIndex('Check Sync Needed'))[0].fromIndex,
  nodeIndex('Save Alarm State'),
  'versioned sync must run for every accepted sample, not only on Created/Cleared',
);
assert.equal(
  nodes[nodeIndex('Check Sync Needed')].type,
  'org.thingsboard.rule.engine.filter.TbJsFilterNode',
);

for (const name of ['abnormalCount', 'normalCount', 'fireStatus', 'lastSampleTs', 'alarmRevision', 'triggerTemp', 'triggerSmoke']) {
  const reader = nodes[nodeIndex('Read Previous Alarm State')];
  assert.ok(
    reader.configuration.serverAttributeNames.includes(name),
    `state attribute ${name} must be read back before evaluation`,
  );
}

{
  const calculate = nodes[nodeIndex('Calculate Alarm State')].configuration.jsScript;
  const result = runScript(
    calculate,
    { temperature: 47, smoke: 500 },
    { deviceName: SENSOR },
    'POST_TELEMETRY_REQUEST',
  );
  assert.equal(
    result.msgType,
    'POST_ATTRIBUTES_REQUEST',
    'Save Alarm State must receive an attributes request, not telemetry',
  );
  assert.equal(
    result.metadata.scope,
    'SERVER_SCOPE',
    'alarm state must persist as server-scope attributes',
  );
}

for (const first of [{ smoke: 2189 }, { smokeFault: 'saturated' }]) {
  const engine = new RuleEngine();
  const clipped = { smokeFault: 'saturated' };
  assert.equal(episode(engine, [first, clipped]).status, 'WARNING');
  const alarm = feed(engine, { ...clipped, temperature: 27.9 }, BASE_TS + 2 * STEP_MS);
  assert.equal(alarm.status, 'FIRE_ALARM');
  assert.equal(alarm.triggerSmoke, true);
  assert.equal(lastRpc(engine).params.buzzerStatus, true);
  const low = { smoke: 100 };
  assert.equal(episode(engine, [low, low, clipped, low, low], BASE_TS + 3 * STEP_MS).status, 'FIRE_ALARM');
  assert.equal(feed(engine, low, BASE_TS + 8 * STEP_MS).status, 'NORMAL');
}

/* ------------------------------------------------------- repeated high run */

{
  const engine = new RuleEngine();
  episode(engine, [{ temperature: 28, smoke: 100 }]);
  assert.equal(engine.rpcs.length, 0, 'no sync RPC exists before the first incident');
  let state = feed(engine, { temperature: 45, smoke: 150 }, BASE_TS + STEP_MS);
  assert.equal(state.status, 'WARNING');
  assert.equal(state.abnormal, 1);
  assert.equal(engine.alarmCount, 0);
  state = feed(engine, { temperature: 46, smoke: 200 }, BASE_TS + 2 * STEP_MS);
  assert.equal(state.status, 'WARNING');
  assert.equal(state.abnormal, 2);

  state = feed(engine, { temperature: 47, smoke: 500 }, BASE_TS + 3 * STEP_MS);
  assert.equal(state.status, 'FIRE_ALARM');
  assert.equal(engine.alarmCount, 1, 'three consecutive highs create exactly one alarm');
  assert.equal(engine.notifications.length, 1, 'creation notifies once');
  assert.ok(state.revision > 0, 'entering the alarm assigns a positive revision');
  const enterRevision = state.revision;
  assert.deepEqual(lastRpc(engine).params, {
    buzzerStatus: true,
    ledStatus: true,
    revision: enterRevision,
  });

  state = feed(engine, { temperature: 48, smoke: 520 }, BASE_TS + 4 * STEP_MS);
  assert.equal(state.status, 'FIRE_ALARM');
  assert.equal(state.revision, enterRevision, 'revision changes only on enter/clear');
  assert.equal(engine.rpcs.length, 2, 'each accepted sample after the incident re-syncs ON');
  assert.deepEqual(lastRpc(engine).params, {
    buzzerStatus: true,
    ledStatus: true,
    revision: enterRevision,
  });
  assert.equal(engine.alarmCount, 1);
  assert.equal(engine.clearCount, 0);
  assert.equal(engine.notifications.length, 1, 'later samples must not notify again');
  assert.equal(lastRpc(engine).device, ACTUATOR, 'RPC must target the actuator device');
}

/* --------------------------------- duplicate publishes inside one cadence slot */

{
  const engine = new RuleEngine();
  feed(engine, { temperature: 28, smoke: 100 }, BASE_TS);
  feed(engine, { temperature: 45, smoke: 150 }, BASE_TS + STEP_MS);
  const dup = feed(engine, { temperature: 46, smoke: 200 }, BASE_TS + STEP_MS + 999);
  assert.equal(dup.abnormal, 1, 'a second publish in the same slot must not count');
  assert.equal(dup.status, 'WARNING');
  const replayed = feed(engine, { temperature: 47, smoke: 500 }, BASE_TS + STEP_MS);
  assert.equal(replayed.abnormal, 1, 'an older sampleTs is a duplicate, not a new reading');
  assert.equal(engine.rpcs.length, 0, 'duplicates must not re-send RPC before the incident');
}

/* -------------------------------------------------- jitter and gap handling */

{
  const engine = new RuleEngine();
  feed(engine, { temperature: 28, smoke: 100 }, BASE_TS);
  feed(engine, { temperature: 45, smoke: 150 }, BASE_TS + STEP_MS - 1000);
  const fourish = feed(engine, { temperature: 46, smoke: 200 }, BASE_TS + 2 * STEP_MS - 1000);
  assert.equal(fourish.abnormal, 2, '4 s jitter is still a new cadence slot');
  const trailing = feed(engine, { temperature: 47, smoke: 500 }, BASE_TS + 2 * STEP_MS - 1000 + 3999);
  assert.equal(trailing.abnormal, 2, 'a sub-4 s step is rejected as a duplicate');
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  feed(engine, { temperature: 45, smoke: 150 }, ts);
  feed(engine, { temperature: 46, smoke: 200 }, (ts += STEP_MS));
  const afterGap = feed(engine, { temperature: 47, smoke: 500 }, (ts += 20000));
  assert.equal(afterGap.status, 'WARNING', 'a long gap restarts the run');
  assert.equal(afterGap.abnormal, 1);
  assert.equal(engine.alarmCount, 0);
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  feed(engine, { temperature: 45, smoke: 150 }, ts);
  feed(engine, { temperature: 46, smoke: 200 }, (ts += STEP_MS));
  const afterMissedTick = feed(engine, { temperature: 47, smoke: 500 }, (ts += 2 * STEP_MS));
  assert.equal(
    afterMissedTick.status,
    'WARNING',
    'one missed 5 s tick (a 10 s step) must expire the run',
  );
  assert.equal(afterMissedTick.abnormal, 1, 'the post-gap sample starts a new run');
  assert.equal(engine.alarmCount, 0, 'two samples around a missed tick must not raise an alarm');
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  for (let index = 0; index < 3; index += 1) {
    feed(engine, { temperature: 47, smoke: 500 }, (ts += STEP_MS));
  }
  const enterRevision = engine.attributes.alarmRevision;
  let state = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  assert.equal(state.normal, 1);
  state = feed(engine, { temperature: 28, smoke: 100 }, (ts += 2 * STEP_MS));
  assert.equal(state.status, 'FIRE_ALARM', 'a missed tick must never clear an active alarm');
  assert.equal(state.normal, 1, 'recovery restarts at one clean sample, not two');
  assert.equal(engine.attributes.alarmRevision, enterRevision, 'a gap must not advance the revision');
  state = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  assert.equal(state.normal, 2);
  state = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  assert.equal(state.status, 'NORMAL', 'three consecutive post-gap clean samples clear');
  assert.ok(state.revision > enterRevision);
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  for (let index = 0; index < 3; index += 1) {
    feed(engine, { temperature: 47 }, (ts += STEP_MS));
  }
  assert.equal(engine.attributes.fireStatus, 'FIRE_ALARM');
  assert.equal(engine.attributes.triggerSmoke, false);
  let state = feed(engine, { temperature: 45, smoke: 500 }, (ts += STEP_MS));
  assert.equal(state.status, 'FIRE_ALARM');
  assert.equal(
    state.triggerSmoke,
    true,
    'a channel that goes high during the episode joins the trigger set',
  );
  state = feed(engine, { temperature: 28 }, (ts += STEP_MS));
  assert.equal(state.normal, 0, 'missing smoke cannot count as clean for the new trigger');
  state = feed(engine, { smoke: 100 }, (ts += STEP_MS));
  assert.equal(state.normal, 0, 'missing temperature cannot count either');
  for (let index = 0; index < 3; index += 1) {
    state = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  }
  assert.equal(state.status, 'NORMAL', 'both channels must be clean after the new trigger');
}

{
  const engine = new RuleEngine();
  engine.attributes = {
    abnormalCount: 3,
    normalCount: 0,
    fireStatus: 'FIRE_ALARM',
    lastSampleTs: BASE_TS,
    alarmRevision: 1000,
  };
  let ts = BASE_TS;
  let state = feed(engine, { temperature: 28 }, (ts += STEP_MS));
  assert.equal(state.status, 'FIRE_ALARM');
  assert.equal(state.triggerTemp, true, 'unknown legacy triggers fail safe on the temperature channel');
  assert.equal(state.triggerSmoke, true, 'unknown legacy triggers fail safe on the smoke channel');
  assert.equal(
    state.normal,
    0,
    'a missing channel cannot advance recovery of a legacy alarm with unknown triggers',
  );
  state = feed(engine, { temperature: 28 }, (ts += STEP_MS));
  assert.equal(state.status, 'FIRE_ALARM');
  for (let index = 0; index < 3; index += 1) {
    state = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  }
  assert.equal(state.status, 'NORMAL', 'clean evidence from both channels clears the legacy alarm');
  assert.ok(state.revision > 1000, 'clearing the legacy alarm assigns a newer revision');
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  feed(engine, { temperature: 28, smoke: 100 }, ts);
  feed(engine, { temperature: 47, smoke: 500 }, (ts += STEP_MS));
  feed(engine, { temperature: 47, smoke: 500 }, (ts += STEP_MS));
  feed(engine, { temperature: 47, smoke: 500 }, (ts += STEP_MS));
  assert.equal(engine.alarmCount, 1);
  const enterRevision = engine.attributes.alarmRevision;
  const duringGap = feed(engine, { temperature: 28, smoke: 100 }, (ts += 60000));
  assert.equal(duringGap.status, 'FIRE_ALARM', 'a data gap must never clear an active alarm');
  assert.equal(duringGap.normal, 1, 'recovery restarts from fresh normal evidence');
  assert.equal(engine.attributes.alarmRevision, enterRevision);
  feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  const cleared = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  assert.equal(cleared.status, 'NORMAL');
  assert.equal(engine.clearCount, 1);
  assert.ok(cleared.revision > enterRevision, 'clearing assigns a newer revision');
}

/* --------------------------------------------- sparse channels and invalid */

{
  const engine = new RuleEngine();
  feed(engine, { smoke: -1 });
  assert.deepEqual(engine.attributes, {}, 'a lone invalid smoke sentinel changes nothing');
  assert.equal(engine.routed, 1, 'the sentinel stops at the filter');

  let ts = BASE_TS;
  feed(engine, { temperature: 45 }, ts);
  feed(engine, { temperature: 46 }, (ts += STEP_MS));
  const alarm = feed(engine, { temperature: 47 }, (ts += STEP_MS));
  assert.equal(alarm.status, 'FIRE_ALARM', 'temperature-only telemetry must be able to trigger');
  assert.equal(alarm.triggerTemp, true);
  assert.equal(alarm.triggerSmoke, false);

  const smokeOnlyNormal = feed(engine, { smoke: 100 }, (ts += STEP_MS));
  assert.equal(
    smokeOnlyNormal.status,
    'FIRE_ALARM',
    'normal evidence from a channel that never triggered cannot clear a temperature alarm',
  );
  const invalidSmoke = feed(engine, { temperature: 28, smoke: -1 }, (ts += STEP_MS));
  assert.equal(
    invalidSmoke.normal,
    1,
    'a fresh normal temperature still counts for a temperature-only episode; the invalid smoke is simply ignored',
  );
  feed(engine, { temperature: 28 }, (ts += STEP_MS));
  feed(engine, { temperature: 29 }, (ts += STEP_MS));
  const recovered = feed(engine, { temperature: 30 }, (ts += STEP_MS));
  assert.equal(recovered.status, 'NORMAL', 'three fresh normal temperature samples clear');
  assert.equal(engine.clearCount, 1);
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  feed(engine, { temperature: 45, smoke: 500 }, ts);
  feed(engine, { temperature: 46, smoke: 510 }, (ts += STEP_MS));
  feed(engine, { temperature: 47, smoke: 520 }, (ts += STEP_MS));
  assert.equal(engine.attributes.fireStatus, 'FIRE_ALARM');
  assert.equal(engine.attributes.triggerTemp, true);
  assert.equal(engine.attributes.triggerSmoke, true);

  const tempOnly = feed(engine, { temperature: 28 }, (ts += STEP_MS));
  assert.equal(tempOnly.status, 'FIRE_ALARM', 'missing smoke cannot count as normal smoke');
  feed(engine, { temperature: 28, smoke: -1 }, (ts += STEP_MS));
  const smokeOnly = feed(engine, { smoke: 100 }, (ts += STEP_MS));
  assert.equal(smokeOnly.status, 'FIRE_ALARM', 'missing temperature cannot count as normal temperature');
  let state;
  for (let index = 0; index < 3; index += 1) {
    state = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  }
  assert.equal(state.status, 'NORMAL', 'both triggering channels need fresh normal evidence');
}

/* ------------------------------------------- revision contract on clear/off */

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  feed(engine, { temperature: 28, smoke: 100 }, ts);
  for (let index = 0; index < 3; index += 1) {
    feed(engine, { temperature: 47, smoke: 500 }, (ts += STEP_MS));
  }
  assert.equal(engine.attributes.fireStatus, 'FIRE_ALARM');
  const onRevision = engine.attributes.alarmRevision;
  for (let index = 0; index < 3; index += 1) {
    feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  }
  assert.equal(engine.attributes.fireStatus, 'NORMAL');
  const offRevision = engine.attributes.alarmRevision;
  assert.ok(offRevision > onRevision, 'clear revision must advance');

  const offSync = lastRpc(engine);
  assert.deepEqual(offSync.params, {
    buzzerStatus: false,
    ledStatus: false,
    revision: offRevision,
  });
  const before = engine.rpcs.length;
  const next = feed(engine, { temperature: 28, smoke: 100 }, (ts += STEP_MS));
  assert.equal(next.status, 'NORMAL');
  assert.equal(engine.rpcs.length, before + 1, 'OFF sync repeats on later accepted samples');
  assert.deepEqual(lastRpc(engine).params, {
    buzzerStatus: false,
    ledStatus: false,
    revision: offRevision,
  });

  const rpcCount = engine.rpcs.length;
  feed(engine, { temperature: 28, smoke: 100 }, ts);
  assert.equal(engine.rpcs.length, rpcCount, 'a duplicate sample must not repeat the OFF sync');
}

/* ------------------------------------------- once per episode notification */

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  const oneEpisode = (values, count = 3) => {
    for (let index = 0; index < count; index += 1) {
      feed(engine, values, (ts += STEP_MS));
    }
  };
  oneEpisode({ temperature: 47, smoke: 500 });
  oneEpisode({ temperature: 47, smoke: 500 }, 2);
  assert.equal(engine.notifications.length, 1, 'an episode notifies exactly once');
  assert.equal(engine.restCalls.length, 1, 'Discord webhook fires exactly once per episode');
  assert.ok(engine.restCalls[0].msg.content.includes('FIRE_ALARM'), 'Discord alert carries English FIRE_ALARM notice');
  assert.equal(engine.alarmCount, 1);
  assert.ok(engine.updatedCount >= 1, 'later active samples route Updated, never Created');

  oneEpisode({ temperature: 28, smoke: 100 });
  assert.equal(engine.clearCount, 1);
  oneEpisode({ temperature: 47, smoke: 500 });
  assert.equal(engine.notifications.length, 2, 'a new episode notifies once more');
  assert.equal(engine.restCalls.length, 2, 'Discord webhook fires once more for a new episode');
  assert.equal(engine.alarmCount, 2);
  assert.equal(engine.notifications[1].templateId.id, notificationNode.configuration.templateId.id);
}

/* ------------------------------------------------- sampleTs fallback via ts */

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  const send = (values) => engine.send(values, { ts: String(ts) });
  send({ temperature: 45, smoke: 150 });
  send({ temperature: 46, smoke: 200 });
  ts += STEP_MS;
  send({ temperature: 46, smoke: 200 });
  assert.equal(engine.attributes.abnormalCount, 2, 'metadata.ts paces messages without sampleTs');
  ts += 1000;
  send({ temperature: 47, smoke: 500 });
  assert.equal(
    engine.attributes.abnormalCount,
    2,
    'the fallback clock still rejects a same-slot duplicate',
  );
}

{
  const engine = new RuleEngine();
  let ts = BASE_TS;
  for (let i = 0; i < 3; i += 1) feed(engine, { temperature: 47, smoke: 500 }, ts += STEP_MS);
  const revision = engine.attributes.alarmRevision;
  const state = () => JSON.stringify({ attributes: engine.attributes, alarm: engine.alarm,
    notifications: engine.notifications, restCalls: engine.restCalls, clearCount: engine.clearCount });
  const everything = () => JSON.stringify({ state: state(), rpcs: engine.rpcs });
  for (const value of [revision + 1, 0, -1, String(revision), NaN, Infinity, -Infinity]) {
    const snapshot = everything();
    engine.send({ dismissedRevision: value }, { ts: String(ts + 1) });
    assert.equal(everything(), snapshot, `foreign dismissal ${value} changed state`);
  }
  let snapshot = everything();
  engine.send({ dismissedRevision: revision }, { deviceName: 'Other', ts: String(ts + 1) });
  assert.equal(everything(), snapshot);
  const lastSampleTs = engine.attributes.lastSampleTs;
  const rpcCount = engine.rpcs.length;
  engine.send({ dismissedRevision: revision }, { ts: String(ts + 1) });
  assert.deepEqual(engine.attributes, { abnormalCount: 0, normalCount: 0, fireStatus: 'NORMAL',
    lastSampleTs, alarmRevision: revision + 1, triggerTemp: false, triggerSmoke: false });
  assert.equal(engine.clearCount, 1);
  assert.equal(engine.lastClearedDetails.recoveryReason, 'Dismissed by operator');
  assert.equal(engine.rpcs.length, rpcCount + 1);
  const ack = { buzzerStatus: false, ledStatus: false, revision: revision + 1 };
  assert.deepEqual(lastRpc(engine).params, ack);
  // The gateway repeats a dismissal until it sees a newer revision: every replay re-sends the
  // applied revision so a lost ack RPC converges, without advancing the revision or re-arming.
  for (const replay of [revision, revision + 1, revision - 1]) {
    const applied = state();
    const sends = engine.rpcs.length;
    engine.send({ dismissedRevision: replay });
    assert.equal(state(), applied, `replayed dismissal ${replay} changed state`);
    assert.equal(engine.rpcs.length, sends + 1, 'a replayed dismissal must re-ack');
    assert.deepEqual(lastRpc(engine).params, ack, 'the re-ack carries the applied revision');
  }
  assert.equal(engine.attributes.alarmRevision, revision + 1, 'replays never advance the revision');
  feed(engine, { temperature: 47, smoke: 500 }, ts += STEP_MS);
  assert.equal(engine.attributes.fireStatus, 'WARNING');
  const warning = state();
  engine.send({ dismissedRevision: revision + 1 });
  assert.equal(state(), warning, 'a dismissed revision must not disturb the new episode');
  feed(engine, { temperature: 47, smoke: 500 }, ts += STEP_MS);
  assert.equal(engine.attributes.fireStatus, 'WARNING');
  assert.equal(engine.notifications.length, 1);
  assert.equal(engine.restCalls.length, 1);
  feed(engine, { temperature: 47, smoke: 500 }, ts += STEP_MS);
  assert.equal(engine.attributes.fireStatus, 'FIRE_ALARM');
  assert.ok(engine.attributes.alarmRevision > revision + 1);
  assert.equal(engine.notifications.length, 2);
  assert.equal(engine.restCalls.length, 2);
  const armed = engine.attributes.alarmRevision;
  snapshot = state();
  const sends = engine.rpcs.length;
  engine.send({ dismissedRevision: revision + 1 }, { ts: String(ts + 1) });
  assert.equal(state(), snapshot, 'a dismissal of the previous episode must not touch the new one');
  assert.equal(engine.attributes.alarmRevision, armed);
  assert.equal(engine.rpcs.length, sends + 1, 'the replay re-acks the new episode revision');
  assert.deepEqual(lastRpc(engine).params, { buzzerStatus: true, ledStatus: true, revision: armed });
}

{
  const engine = new RuleEngine();
  for (let i = 0; i < 3; i += 1) feed(engine, { temperature: 47 }, BASE_TS + i * STEP_MS);
  const revision = engine.attributes.alarmRevision;
  const oldAttributes = { ...engine.attributes };
  engine.send({ dismissedRevision: revision }, { ts: String(revision + 1) });
  engine.attributes = oldAttributes;
  engine.alarm = { details: {} };
  engine.send({ dismissedRevision: revision }, { ts: String(revision + 2) });
  assert.equal(engine.attributes.fireStatus, 'NORMAL');
  assert.equal(engine.clearCount, 2);
}

{
  const engine = new RuleEngine();
  for (let i = 0; i < 3; i += 1) feed(engine, { temperature: 47 }, BASE_TS + i * STEP_MS);
  for (let i = 3; i < 6; i += 1) feed(engine, { temperature: 28 }, BASE_TS + i * STEP_MS);
  assert.equal(engine.lastClearedDetails.recoveryReason, 'Sensor readings returned to normal');
}

console.log('test_detection.js: all rule chain checks passed');
