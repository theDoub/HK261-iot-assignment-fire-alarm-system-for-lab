#pragma once

#include <WiFiClientSecure.h>

#include <stdint.h>

// The transport PubSubClient connects over: a certificate-verified TLS socket with every wait
// bounded. The constructor installs the lab CA, so the broker chain and the host it was resolved as
// are both verified; insecure mode is never selected and there is no plaintext path. The TCP connect
// and each later socket read and write settle within MQTT_CONNECT_TIMEOUT_MS, and the handshake
// within MQTT_TLS_HANDSHAKE_TIMEOUT_S. Everything that touches this socket runs in the MQTT task, so
// a dead or hostile broker stalls that task only.
//
// This core's mbedTLS is built without MBEDTLS_HAVE_TIME_DATE, so the handshake checks the chain and
// the host but not the certificate's validity dates. PubSubClient sends its CONNECT packet (with the
// broker credentials) as the first application write after the handshake, so the overridden writes
// check the verified peer certificate's notBefore/notAfter once per connection and refuse to send
// any application byte outside that window. The MQTT task already waits for a plausible clock.
//
// No connect() overload is overridden: NetworkClientSecure::connect(host, port, timeout) calls the
// two-argument form virtually, so overriding both would recurse forever. Bounding _timeout in the
// constructor is enough for PubSubClient's two-argument connect call.
class MqttNetworkClient : public WiFiClientSecure {
 public:
  MqttNetworkClient();

  size_t write(uint8_t byte) override;
  size_t write(const uint8_t* buffer, size_t size) override;

  // A new connection starts unchecked again. PubSubClient stops the client on every disconnect.
  void stop() override;

 private:
  // 0 = not checked on this connection, 1 = certificate accepted, 2 = rejected (fail closed).
  uint8_t certState_ = 0;

  // Checks and records the certificate decision before the first application byte goes out.
  bool allowApplicationWrite();
  // True only when a verified peer certificate exists and the trusted clock is inside its window.
  bool peerCertificateCurrent();
};
