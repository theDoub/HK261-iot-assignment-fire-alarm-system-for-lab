#pragma once

// Template for the local credential header. Copy this file to secrets.h in the same directory and fill in the values.
// secrets.h is gitignored, so real credentials never reach the repository.

// Wi-Fi network name of the lab access point.
#define WIFI_SSID "YourSSID"

// Wi-Fi passphrase for WIFI_SSID.
#define WIFI_PASSWORD "YourPassword"

// MQTT broker address. Fixed at build time: the board owns one broker and never sends its login
// anywhere else, so a new broker host needs a reflash with this value changed. The TLS certificate
// is verified against this value: use the laptop's numeric hotspot IPv4 address (an IP SAN). A name
// works only if it is a DNS SAN and resolves from the board; localhost is the board itself.
#define MQTT_HOST_DEFAULT "192.168.1.10"

// MQTT broker port. The lab broker is TLS-only and the firmware never falls back to plaintext, so
// this must stay 8883; the build rejects any other value.
#define MQTT_PORT 8883

// Production actuator login; never use the retired bench login or anonymous MQTT.
#define MQTT_USERNAME "node2"
#define MQTT_PASSWORD "YourNode2MqttPassword"

// Optional SNTP servers. The defaults are in config.h (pool.ntp.org, time.google.com). TLS waits for
// a trusted clock, so a hotspot without internet needs a reachable NTP server, for example the
// laptop's hotspot address. Uncomment and set both when the default servers are unreachable.
// #define MQTT_NTP_SERVER_1 "192.168.1.10"
// #define MQTT_NTP_SERVER_2 "192.168.1.10"
