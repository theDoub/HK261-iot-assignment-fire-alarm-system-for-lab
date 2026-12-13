#pragma once

// Template for the local credential header. Copy this file to secrets.h in the same directory and fill in the values.
// secrets.h is gitignored, so real credentials never reach the repository.

// Wi-Fi network name of the lab access point.
#define WIFI_SSID "YourSSID"

// Wi-Fi passphrase for WIFI_SSID.
#define WIFI_PASSWORD "YourPassword"

// MQTT broker address used on first boot. It is only the fallback: the broker host can later be changed from the
// board's own web page and is stored in NVS, so a new host does not need a reflash.
#define MQTT_HOST_DEFAULT "192.168.1.10"

// MQTT broker port.
#define MQTT_PORT 1883

// Node 2's broker login. An empty username selects anonymous MQTT.
#define MQTT_USERNAME "node2"
#define MQTT_PASSWORD "YourNode2MqttPassword"
