#include "fast_connect.h"

#include <Arduino.h>
#include <time.h>

#include "cert_time.h"
#include "config.h"

// The generated public CA header, never the private key material. See README, "TLS and trusted
// time", for the command that builds it from gateway/tls/ca.crt.
#if !__has_include("mqtt_ca.h")
#error "mqtt_ca.h is missing: generate it from gateway/tls/ca.crt (hw/firmware/README.md, TLS section)"
#endif

#include "mqtt_ca.h"

MqttNetworkClient::MqttNetworkClient() {
  // Required for verification: with a CA installed and insecure mode left off, mbedTLS rejects any
  // chain that does not end in this root and any certificate that does not match the host.
  setCACert(MQTT_CA_CERT);
  setHandshakeTimeout(MQTT_TLS_HANDSHAKE_TIMEOUT_S);
  setTimeout(MQTT_CONNECT_TIMEOUT_MS);
}

bool MqttNetworkClient::peerCertificateCurrent() {
  // getPeerCertificate() returns the leaf retained by the TLS session after the verified handshake,
  // or null when the handshake did not establish one. Both are checked before any MQTT byte.
  const mbedtls_x509_crt* certificate = getPeerCertificate();
  if (certificate == nullptr) {
    return false;
  }
  const long long now = static_cast<long long>(time(nullptr));
  if (now < MQTT_TRUSTED_TIME_MIN_EPOCH) {
    return false;
  }
  const mbedtls_x509_time& from = certificate->valid_from;
  const mbedtls_x509_time& to = certificate->valid_to;
  return certificateTimeValid(now, CalendarTime{from.year, from.mon, from.day, from.hour, from.min,
                                                from.sec},
                              CalendarTime{to.year, to.mon, to.day, to.hour, to.min, to.sec});
}

bool MqttNetworkClient::allowApplicationWrite() {
  if (certState_ == 1) {
    return true;
  }
  if (certState_ == 2) {
    return false;
  }
  if (peerCertificateCurrent()) {
    certState_ = 1;
    return true;
  }
  certState_ = 2;
  const mbedtls_x509_crt* certificate = getPeerCertificate();
  if (certificate == nullptr) {
    Serial.println("mqtt: no verified peer certificate, refusing to send MQTT credentials");
  } else {
    Serial.printf(
        "mqtt: peer certificate outside its validity window (%04d-%02d-%02dT%02d:%02d:%02dZ .. "
        "%04d-%02d-%02dT%02d:%02d:%02dZ, now=%lld), refusing to send MQTT credentials\n",
        certificate->valid_from.year, certificate->valid_from.mon, certificate->valid_from.day,
        certificate->valid_from.hour, certificate->valid_from.min, certificate->valid_from.sec,
        certificate->valid_to.year, certificate->valid_to.mon, certificate->valid_to.day,
        certificate->valid_to.hour, certificate->valid_to.min, certificate->valid_to.sec,
        static_cast<long long>(time(nullptr)));
  }
  return false;
}

size_t MqttNetworkClient::write(uint8_t byte) {
  if (!allowApplicationWrite()) {
    return 0;
  }
  return WiFiClientSecure::write(byte);
}

size_t MqttNetworkClient::write(const uint8_t* buffer, size_t size) {
  if (!allowApplicationWrite()) {
    return 0;
  }
  return WiFiClientSecure::write(buffer, size);
}

void MqttNetworkClient::stop() {
  certState_ = 0;
  WiFiClientSecure::stop();
}
