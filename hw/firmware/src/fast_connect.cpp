#include "fast_connect.h"

#include <WiFi.h>

#include "config.h"

int MqttNetworkClient::connect(IPAddress ip, uint16_t port) { return connect(ip, port, 0); }

int MqttNetworkClient::connect(IPAddress ip, uint16_t port, int32_t timeout) {
  const int32_t bounded = timeout > 0 ? timeout : static_cast<int32_t>(MQTT_CONNECT_TIMEOUT_MS);
  return NetworkClient::connect(ip, port, bounded);
}

int MqttNetworkClient::connect(const char* host, uint16_t port) { return connect(host, port, 0); }

int MqttNetworkClient::connect(const char* host, uint16_t port, int32_t timeout) {
  // A literal IP answers from the cache, and a name costs one DNS exchange, both in this task.
  IPAddress ip;
  if (Network.hostByName(host, ip) != 1) {
    return 0;
  }
  return connect(ip, port, timeout);
}
