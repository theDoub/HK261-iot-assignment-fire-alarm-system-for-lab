#!/usr/bin/env node
/*
 * Self-check for lab_fire_alarm_system.json.
 *
 * Validates the dashboard's widget bindings and renders its client-side functions
 * (color + post-processing) so a broken binding or a wrong state label fails loudly.
 * Run: node CoreIOT/test_dashboard.js
 */
'use strict';

const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');

const dashboard = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'lab_fire_alarm_system.json'), 'utf8'),
);
const configuration = dashboard.configuration;
const widgets = configuration.widgets;
const aliases = configuration.entityAliases;
const layout = configuration.states.default.layouts.main.widgets;

const SENSOR = 'Fire_Sensor_Test';
const ACTUATOR = 'Fire_Actuator_Test';

function aliasDevice(id) {
  const alias = aliases[id];
  assert.ok(alias, `datasource uses unknown entity alias ${id}`);
  assert.equal(alias.filter.type, 'entityName');
  return alias.filter.entityNameFilter;
}

function cards(key, deviceName) {
  return Object.values(widgets).filter((widget) => {
    const source = widget.config.datasources && widget.config.datasources[0];
    return source
      && source.entityAliasId
      && source.dataKeys
      && source.dataKeys[0].name === key
      && aliasDevice(source.entityAliasId) === deviceName;
  });
}

function onlyCard(key, deviceName) {
  const found = cards(key, deviceName);
  assert.equal(found.length, 1, `expected exactly one ${deviceName}.${key} card, found ${found.length}`);
  return found[0];
}

/** Build a function from a widget body, the way ThingsBoard executes it client-side. */
function render(body, args) {
  assert.equal(typeof body, 'string', 'expected a function body');
  return new Function('value', body)(...args);
}

function stateColor(body, value) {
  assert.equal(typeof body, 'string', 'expected a color function');
  return new Function('value', body)(value);
}

// --- Widget inventory and layout integrity -----------------------------------
assert.equal(aliases['a1000000-0000-4000-8000-000000000003'], undefined,
  'dashboard must not point at an unprovisioned third device');
assert.deepEqual(Object.values(aliases).map((a) => a.filter.entityNameFilter).sort(),
  [ACTUATOR, SENSOR].sort(), 'only the two gateway child devices may be aliased');

for (const [id, widget] of Object.entries(widgets)) {
  assert.equal(widget.id, id, `widget ${id} id mismatch`);
  for (const source of widget.config.datasources || []) {
    if (source.entityAliasId) aliasDevice(source.entityAliasId);
  }
  if (widget.config.targetDevice && widget.config.targetDevice.entityAliasId) {
    aliasDevice(widget.config.targetDevice.entityAliasId);
  }
  assert.ok(layout[id], `widget ${id} (${widget.config.title}) is not placed in the layout`);
}

const occupied = new Map();
for (const [id, cell] of Object.entries(layout)) {
  assert.ok(widgets[id], `layout references missing widget ${id}`);
  assert.equal(cell.sizeX, widgets[id].sizeX, `layout sizeX differs from widget ${id}`);
  assert.equal(cell.sizeY, widgets[id].sizeY, `layout sizeY differs from widget ${id}`);
  for (let row = cell.row; row < cell.row + cell.sizeY; row += 1) {
    for (let col = cell.col; col < cell.col + cell.sizeX; col += 1) {
      assert.ok(col < 24, `widget ${id} overflows the 24-column grid`);
      const key = `${row}:${col}`;
      assert.equal(occupied.get(key), undefined, `widget ${id} overlaps ${occupied.get(key)} at ${key}`);
      occupied.set(key, id);
    }
  }
}

// --- Charts are preserved -----------------------------------------------------
const temperatureHistory = Object.values(widgets).find(
  (widget) => widget.typeFullFqn === 'system.time_series_chart' && widget.config.datasources[0].dataKeys[0].name === 'temperature',
);
const smokeHistory = Object.values(widgets).find(
  (widget) => widget.typeFullFqn === 'system.time_series_chart' && widget.config.datasources[0].dataKeys[0].name === 'smoke',
);
assert.ok(temperatureHistory, 'temperature history chart is missing');
assert.ok(smokeHistory, 'smoke history chart is missing');
assert.equal(aliasDevice(temperatureHistory.config.datasources[0].entityAliasId), SENSOR);
assert.equal(aliasDevice(smokeHistory.config.datasources[0].entityAliasId), SENSOR);
assert.equal(smokeHistory.config.datasources[0].dataKeys[0].units, 'mV', 'smoke chart must stay in mV');

// --- Two independent fire status state machines -------------------------------
const cloudFire = onlyCard('fireStatus', SENSOR);
const boardFire = onlyCard('fireStatus', ACTUATOR);
assert.notEqual(cloudFire.id, boardFire.id);

for (const card of [cloudFire, boardFire]) {
  const source = card.config.datasources[0];
  assert.equal(source.dataKeys[0].type, 'attribute', `${card.config.title} must read an attribute`);
  assert.equal(source.dataKeys[0].units, undefined, `${card.config.title} must not inherit a unit`);
  const colors = card.config.settings.iconColor;
  assert.equal(colors.type, 'function', `${card.config.title} needs a state color function`);
  assert.equal(stateColor(colors.colorFunction, 'NORMAL'), '#16A34A');
  assert.equal(stateColor(colors.colorFunction, 'WARNING'), '#F59E0B');
  assert.equal(stateColor(colors.colorFunction, 'FIRE_ALARM'), '#DC2626');
  assert.equal(stateColor(colors.colorFunction, 'LOCAL_ALARM'), '#DC2626');
  assert.equal(stateColor(colors.colorFunction, undefined), '#9CA3AF');
}
assert.match(cloudFire.config.title, /Cloud/i);
assert.match(boardFire.config.title, /Actuator/i);

// --- Validity flags -----------------------------------------------------------
for (const [key, label] of [['smokeValid', 'smoke'], ['tempValid', 'temperature']]) {
  const card = onlyCard(key, SENSOR);
  const dataKey = card.config.datasources[0].dataKeys[0];
  assert.equal(dataKey.type, 'attribute', `${key} must read a client attribute`);
  assert.equal(dataKey.usePostProcessing, true);
  assert.equal(render(dataKey.postFuncBody, [true]), 'VALID');
  assert.equal(render(dataKey.postFuncBody, ['true']), 'VALID');
  assert.equal(render(dataKey.postFuncBody, [false]), 'INVALID');
  assert.equal(render(dataKey.postFuncBody, [null]), 'UNKNOWN');
  assert.equal(render(dataKey.postFuncBody, [undefined]), 'UNKNOWN');
  const color = card.config.settings.iconColor.colorFunction;
  assert.equal(stateColor(color, true), '#16A34A', `${label} valid must be green`);
  assert.equal(stateColor(color, false), '#DC2626', `${label} invalid must be red`);
  assert.equal(stateColor(color, undefined), '#9CA3AF', `${label} unknown must be grey`);
}

// --- Freshness / offline states ----------------------------------------------
const freshness = {
  node1Online: SENSOR,
  node2Online: ACTUATOR,
  gatewayOnline: ACTUATOR,
};
for (const [key, deviceName] of Object.entries(freshness)) {
  const card = onlyCard(key, deviceName);
  const dataKey = card.config.datasources[0].dataKeys[0];
  assert.equal(dataKey.type, 'attribute', `${key} must read an attribute`);
  assert.equal(render(dataKey.postFuncBody, [true]), 'ONLINE', `${key} true is ONLINE`);
  assert.equal(render(dataKey.postFuncBody, [false]), 'OFFLINE', `${key} false is OFFLINE`);
  assert.equal(render(dataKey.postFuncBody, [undefined]), 'UNKNOWN', `${key} absent is UNKNOWN`);
}
const fault = onlyCard('tempSensorFault', SENSOR);
assert.equal(render(fault.config.datasources[0].dataKeys[0].postFuncBody, [true]), 'FAULT');
assert.equal(render(fault.config.datasources[0].dataKeys[0].postFuncBody, [false]), 'OK');
const faultColor = fault.config.settings.iconColor.colorFunction;
assert.equal(stateColor(faultColor, true), '#DC2626');
assert.equal(stateColor(faultColor, false), '#16A34A');

// --- Actuator outputs and mute are preserved ---------------------------------
for (const [key, expected] of [['buzzerStatus', 'ON'], ['ledStatus', 'ON']]) {
  const card = onlyCard(key, ACTUATOR);
  assert.equal(card.config.units, '', `${key} card must not carry a unit`);
  const dataKey = card.config.datasources[0].dataKeys[0];
  assert.equal(render(dataKey.postFuncBody, [true]), expected);
  assert.equal(render(dataKey.postFuncBody, [false]), 'OFF');
  assert.equal(render(dataKey.postFuncBody, [null]), 'UNKNOWN');
}

const muteButton = Object.values(widgets).find(
  (widget) => widget.config.settings && widget.config.settings.buttonText === 'Mute Buzzer',
);
assert.ok(muteButton, 'Mute Buzzer button is missing');
assert.equal(muteButton.typeFullFqn, 'system.control_widgets.rpcbutton');
assert.equal(aliasDevice(muteButton.config.targetDevice.entityAliasId), ACTUATOR);
assert.equal(muteButton.config.settings.methodName, 'setBuzzer');
assert.equal(muteButton.config.settings.methodParams, 'false');
assert.equal(muteButton.config.settings.oneWayElseTwoWay, false);
assert.ok(muteButton.config.settings.requestTimeout >= 5000,
  'Mute Buzzer timeout must leave room for the gateway ACK deadline');

const dismissButton = Object.values(widgets).find(
  (widget) => widget.config.settings && widget.config.settings.buttonText === 'Dismiss Alarm',
);
assert.ok(dismissButton);
assert.equal(dismissButton.typeFullFqn, 'system.control_widgets.rpcbutton');
assert.equal(aliasDevice(dismissButton.config.targetDevice.entityAliasId), ACTUATOR);
assert.equal(dismissButton.config.settings.title, 'Reset Fire Alarm');
assert.equal(dismissButton.config.settings.methodName, 'dismissAlarm');
assert.equal(dismissButton.config.settings.methodParams, '{}');
assert.equal(dismissButton.config.settings.oneWayElseTwoWay, false);
assert.equal(dismissButton.config.settings.requestTimeout, 10000);
assert.equal(dismissButton.config.settings.styleButton.bgColor, '#DC2626');
assert.deepEqual(layout[muteButton.id], { sizeX: 4, sizeY: 3, row: 0, col: 17 });
assert.deepEqual(layout[dismissButton.id], { sizeX: 3, sizeY: 3, row: 0, col: 21 });

// --- Alarm table keeps acknowledging instead of clearing ---------------------
const alarms = Object.values(widgets).find(
  (widget) => widget.typeFullFqn === 'system.alarm_widgets.alarms_table',
);
assert.ok(alarms, 'alarm history table is missing');
assert.equal(aliasDevice(alarms.config.alarmSource.entityAliasId), SENSOR);
assert.equal(alarms.config.settings.allowClear, false, 'manual clear would desync actuator state');
assert.equal(alarms.config.settings.allowAcknowledgment, true);

console.log(`dashboard self-check passed: ${Object.keys(widgets).length} widgets, ${Object.keys(layout).length} placed`);
