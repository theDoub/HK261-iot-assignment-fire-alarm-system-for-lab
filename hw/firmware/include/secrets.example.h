#pragma once

// Template for the optional local credential header. Copy this file to secrets.h in the same directory and fill in the values.
// secrets.h is gitignored, so real credentials never reach the repository.
// secrets.h is optional: when present, its values are the fallback defaults until a config is saved
// on the board's setup AP; when absent, the board boots straight into setup mode.

// Wi-Fi network name of the lab access point.
#define WIFI_SSID "YourSSID"

// Wi-Fi passphrase for WIFI_SSID.
#define WIFI_PASSWORD "YourPassword"

// Use any reachable numeric IPv4 address of the laptop on the hotspot. The certificate SAN does
// not matter because it is not verified. A new address can also be set on the setup AP without a
// reflash.
#define MQTT_HOST_DEFAULT "192.168.1.10"

// The broker port is fixed at 8883 (TLS only) by BROKER_TLS_PORT in config.h; it is not a setting.

// Production actuator login; never use the retired bench login or anonymous MQTT.
#define MQTT_USERNAME "node2"
#define MQTT_PASSWORD "YourNode2MqttPassword"
