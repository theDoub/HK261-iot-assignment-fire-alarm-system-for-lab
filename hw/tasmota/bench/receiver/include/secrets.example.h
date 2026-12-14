#pragma once

// Template for the receiver's local configuration. Copy this file to secrets.h in the same
// directory and fill in every field from the operator's bench record. secrets.h is gitignored, so
// real credentials never reach the repository. Without it the radio still runs from an installed
// nonvolatile pair, but enrollment stays disabled because there is no broker login or CA.
//
// This image has no compile-time peer MAC or key. Those arrive once through the gateway and are
// stored in NVS; see README, "Enrollment".

// Demo AP the receiver associates with to learn the current channel. An empty name keeps the radio
// on the pair's channel, which is the AP-off case.
#define RX_WIFI_SSID ""
#define RX_WIFI_PASS ""

// Local broker. TLS only; the firmware refuses any port other than 8883.
#define RX_MQTT_HOST "192.168.1.10"
#define RX_MQTT_PORT 8883

// Dedicated bench login. The compile-time assert accepts only bench_node2. Revoke this login at
// cutover; it has no actuator or command grants.
#define RX_MQTT_USERNAME "bench_node2"
#define RX_MQTT_PASSWORD "YourBenchNode2Password"

// 2.4 GHz channel used only while unpaired or disconnected and no installed pair exists. An
// installed pair's channel takes over as soon as one is loaded from NVS.
#define RX_FALLBACK_CHANNEL 6

// Optional SNTP servers; the defaults live in src/main.cpp (pool.ntp.org, time.google.com). TLS
// waits for a trusted clock, so a hotspot without internet needs a reachable local NTP server.
// #define RX_NTP_SERVER_1 "192.168.1.10"
// #define RX_NTP_SERVER_2 "192.168.1.10"
