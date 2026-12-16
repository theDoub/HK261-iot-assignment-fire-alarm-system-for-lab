#pragma once

// Runtime provisioning for the actuator node: NVS-backed config, optional secrets.h defaults,
// setup-mode selection, and the setup AP name.

#include <Arduino.h>

#include "../lib/provision/provision.h"

#if __has_include("secrets.h")
#include "secrets.h"
#endif

// secrets.h is optional. Without it these empty defaults leave a fresh board unprovisioned, which
// enters setup mode. The production login keeps the node2 username default.
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif
#ifndef MQTT_HOST_DEFAULT
#define MQTT_HOST_DEFAULT ""
#endif
#ifndef MQTT_USERNAME
#define MQTT_USERNAME "node2"
#endif
#ifndef MQTT_PASSWORD
#define MQTT_PASSWORD ""
#endif

// Loads the one active config and decides the boot mode. Call once in setup() before tasks start;
// the active config is immutable until reboot.
void provisionBegin();

// The active config: NVS when valid, else secrets.h defaults when valid, else an empty config.
const provision::Config& provisionConfig();

// True when the board booted into setup mode (force flag set, or no valid config exists).
bool provisionIsSetupMode();

// Commit and verify the setup flag before writing and verifying candidate credentials.
bool provisionSaveConfig(const provision::Config& cfg);

// Writes the NVS force flag with commit and readback verify.
bool provisionSetForce(bool force);

// Setup AP name: FireAlarm-Node2-<last 3 MAC bytes hex>, e.g. FireAlarm-Node2-a1b2c3.
String provisionApSsid();
