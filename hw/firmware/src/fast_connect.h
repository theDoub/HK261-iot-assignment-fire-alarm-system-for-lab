#pragma once

#include <WiFi.h>

// Creates the connection PubSubClient connects over: a TCP connect settles within
// MQTT_CONNECT_TIMEOUT_MS instead of the Arduino default, and that same timeout bounds every later
// socket read and write, including the CONNACK and keep-alive exchange. Everything that touches this
// socket runs in the MQTT task, so a dead broker stalls that task only.
class MqttNetworkClient : public NetworkClient {
 public:
  MqttNetworkClient() = default;
  using NetworkClient::connect;
  int connect(IPAddress ip, uint16_t port) override;
  int connect(IPAddress ip, uint16_t port, int32_t timeout) override;
  // A name or an IP literal; either way it is resolved again on every attempt.
  int connect(const char* host, uint16_t port) override;
  int connect(const char* host, uint16_t port, int32_t timeout) override;
};
