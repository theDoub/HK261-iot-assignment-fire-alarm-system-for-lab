#pragma once

// Template for the local credential header. Copy this file to secrets.h in the same directory and fill in the values.
// secrets.h is gitignored, so real credentials never reach the repository.

// Wi-Fi network name of the lab access point.
#define WIFI_SSID "YourSSID"

// Wi-Fi passphrase for WIFI_SSID.
#define WIFI_PASSWORD "YourPassword"

// MQTT broker address. Fixed at build time: the board owns one broker and never sends its login
// anywhere else, so a new broker host needs a reflash with this value changed.
#define MQTT_HOST_DEFAULT "192.168.1.10"

// MQTT broker port.
#define MQTT_PORT 1883

// Node 2's broker login. An empty username selects anonymous MQTT.
#define MQTT_USERNAME "node2"
#define MQTT_PASSWORD "YourNode2MqttPassword"
