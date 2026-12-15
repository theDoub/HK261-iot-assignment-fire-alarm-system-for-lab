#pragma once

// Template for the local credential header. Copy this file to secrets.h in the same directory and fill in the values.
// secrets.h is gitignored, so real credentials never reach the repository.

// Wi-Fi network name of the lab access point.
#define WIFI_SSID "YourSSID"

// Wi-Fi passphrase for WIFI_SSID.
#define WIFI_PASSWORD "YourPassword"

// Use any reachable numeric IPv4 address of the laptop on the hotspot. The certificate SAN does
// not matter because it is not verified. A new address still needs a reflash.
#define MQTT_HOST_DEFAULT "192.168.1.10"

// MQTT broker port. The lab broker is TLS-only and the firmware never falls back to plaintext, so
// this must stay 8883; the build rejects any other value.
#define MQTT_PORT 8883

// Production actuator login; never use the retired bench login or anonymous MQTT.
#define MQTT_USERNAME "node2"
#define MQTT_PASSWORD "YourNode2MqttPassword"
