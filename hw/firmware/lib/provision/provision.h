#pragma once

// Runtime provisioning config for the actuator node. Header-only, Arduino-free, ArduinoJson only,
// so it builds in both the device and native test environments.

#include <ArduinoJson.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

namespace provision {

enum class WifiTest { Idle, Testing, Ok, Fail };

inline WifiTest pollWifi(WifiTest state, uint32_t elapsedMs, bool candidateConnected) {
  if (state == WifiTest::Ok) return candidateConnected ? state : WifiTest::Fail;
  if (state != WifiTest::Testing) return state;
  if (elapsedMs >= 20000) return WifiTest::Fail;
  return candidateConnected ? WifiTest::Ok : state;
}

inline bool needsSetup(bool force, bool savedValid, bool defaultsValid) {
  return force || (!savedValid && !defaultsValid);
}

// Field limits from the AP-setup contract.
constexpr size_t kSsidMax = 32;
constexpr size_t kWpassMax = 63;
constexpr size_t kWpassMin = 8;
constexpr size_t kHostMax = 63;
constexpr size_t kUserMax = 32;
constexpr size_t kMpassMax = 64;

// Zero-initialise so an unused Config is a valid "empty" (invalid) config with terminated strings.
struct Config {
  char ssid[kSsidMax + 1] = {};
  char wpass[kWpassMax + 1] = {};
  char host[kHostMax + 1] = {};
  char user[kUserMax + 1] = {};
  char mpass[kMpassMax + 1] = {};
};

namespace detail {

// Length of s if it is terminated within max+1 bytes, else max+1 (too long).
inline size_t boundedLen(const char* s, size_t max) {
  size_t i = 0;
  while (i <= max && s[i] != '\0') i++;
  return i;
}

inline bool hasWhitespace(const char* s, size_t len) {
  for (size_t i = 0; i < len; i++) {
    const char c = s[i];
    if (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f') return true;
  }
  return false;
}

inline void setError(char* err, size_t errCap, const char* msg) {
  if (err == nullptr || errCap == 0) return;
  snprintf(err, errCap, "%s", msg);
}

inline bool readField(const JsonObjectConst& root, const char* key, const char*& out, size_t& len,
                      char* err, size_t errCap) {
  const JsonVariantConst v = root[key];
  if (v.isUnbound() || v.isNull()) {
    char msg[48];
    snprintf(msg, sizeof msg, "missing %s", key);
    setError(err, errCap, msg);
    return false;
  }
  if (!v.is<const char*>()) {
    char msg[48];
    snprintf(msg, sizeof msg, "invalid %s", key);
    setError(err, errCap, msg);
    return false;
  }
  out = v.as<const char*>();
  len = strlen(out);
  return true;
}

inline void copyField(char* dst, const char* src, size_t len) {
  memcpy(dst, src, len);
  dst[len] = '\0';
}

}  // namespace detail

// True when all required fields are present within their limits. wpass may be empty.
inline bool valid(const Config& c) {
  const size_t ssidLen = detail::boundedLen(c.ssid, kSsidMax);
  if (ssidLen == 0 || ssidLen > kSsidMax) return false;
  const size_t wpassLen = detail::boundedLen(c.wpass, kWpassMax);
  if (wpassLen > kWpassMax) return false;
  if (wpassLen != 0 && wpassLen < kWpassMin) return false;
  const size_t hostLen = detail::boundedLen(c.host, kHostMax);
  if (hostLen == 0 || hostLen > kHostMax) return false;
  if (detail::hasWhitespace(c.host, hostLen)) return false;
  const size_t userLen = detail::boundedLen(c.user, kUserMax);
  if (userLen == 0 || userLen > kUserMax) return false;
  const size_t mpassLen = detail::boundedLen(c.mpass, kMpassMax);
  if (mpassLen == 0 || mpassLen > kMpassMax) return false;
  return true;
}

// Parses a JSON object with string fields ssid, wpass, host, user, mpass. On success fills out and
// returns true; on failure leaves out untouched, writes a short error message when err has room,
// and returns false.
inline bool fromJson(const char* json, size_t len, Config& out, char* err, size_t errCap) {
  if (json == nullptr) {
    detail::setError(err, errCap, "invalid JSON");
    return false;
  }
  JsonDocument doc;
  if (deserializeJson(doc, json, len) || !doc.is<JsonObjectConst>()) {
    detail::setError(err, errCap, "invalid JSON");
    return false;
  }
  const JsonObjectConst root = doc.as<JsonObjectConst>();

  const char* ssid = nullptr;
  const char* wpass = nullptr;
  const char* host = nullptr;
  const char* user = nullptr;
  const char* mpass = nullptr;
  size_t ssidLen = 0, wpassLen = 0, hostLen = 0, userLen = 0, mpassLen = 0;

  if (!detail::readField(root, "ssid", ssid, ssidLen, err, errCap)) return false;
  if (!detail::readField(root, "wpass", wpass, wpassLen, err, errCap)) return false;
  if (!detail::readField(root, "host", host, hostLen, err, errCap)) return false;
  if (!detail::readField(root, "user", user, userLen, err, errCap)) return false;
  if (!detail::readField(root, "mpass", mpass, mpassLen, err, errCap)) return false;

  if (ssidLen == 0 || ssidLen > kSsidMax) {
    detail::setError(err, errCap, "ssid must be 1-32 chars");
    return false;
  }
  if (wpassLen > kWpassMax || (wpassLen != 0 && wpassLen < kWpassMin)) {
    detail::setError(err, errCap, "wifi password must be empty or 8-63 chars");
    return false;
  }
  if (hostLen == 0 || hostLen > kHostMax) {
    detail::setError(err, errCap, "host must be 1-63 chars");
    return false;
  }
  if (detail::hasWhitespace(host, hostLen)) {
    detail::setError(err, errCap, "host must not contain whitespace");
    return false;
  }
  if (userLen == 0 || userLen > kUserMax) {
    detail::setError(err, errCap, "username must be 1-32 chars");
    return false;
  }
  if (mpassLen == 0 || mpassLen > kMpassMax) {
    detail::setError(err, errCap, "mqtt password must be 1-64 chars");
    return false;
  }

  Config tmp;
  detail::copyField(tmp.ssid, ssid, ssidLen);
  detail::copyField(tmp.wpass, wpass, wpassLen);
  detail::copyField(tmp.host, host, hostLen);
  detail::copyField(tmp.user, user, userLen);
  detail::copyField(tmp.mpass, mpass, mpassLen);
  out = tmp;
  return true;
}

// The bounded writer terminates only when there is room left after the JSON.
inline size_t writeJson(const JsonDocument& doc, char* out, size_t cap) {
  const size_t len = doc.overflowed() ? 0 : serializeJson(doc, out, cap);
  if (len && len < cap) return len;
  if (cap) out[0] = '\0';
  return 0;
}

// Serialises cfg as a JSON object. Returns the number of bytes written, or 0 when out is too small
// (nothing is truncated into an unparsable document).
inline size_t toJson(const Config& cfg, char* out, size_t cap) {
  JsonDocument doc;
  doc["ssid"] = cfg.ssid;
  doc["wpass"] = cfg.wpass;
  doc["host"] = cfg.host;
  doc["user"] = cfg.user;
  doc["mpass"] = cfg.mpass;
  return writeJson(doc, out, cap);
}

// Writes the last 3 bytes of mac as 6 lowercase hex chars plus terminator; the setup AP name suffix.
inline void apSuffix(const uint8_t mac[6], char out[7]) {
  static const char hex[] = "0123456789abcdef";
  for (size_t i = 0; i < 3; i++) {
    out[i * 2] = hex[(mac[3 + i] >> 4) & 0x0f];
    out[i * 2 + 1] = hex[mac[3 + i] & 0x0f];
  }
  out[6] = '\0';
}

// Serialises the setup status object. Same buffer convention as toJson.
inline size_t setupStatusJson(const char* wifi, const char* ip, const char* role, const char* id,
                              char* out, size_t cap) {
  JsonDocument doc;
  doc["wifi"] = wifi;
  doc["ip"] = ip;
  doc["role"] = role;
  doc["id"] = id;
  return writeJson(doc, out, cap);
}

}  // namespace provision
