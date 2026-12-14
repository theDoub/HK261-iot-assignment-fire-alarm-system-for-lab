// Isolated bench receiver for the v1 ESP-NOW frame. It loads the last installed pair from
// nonvolatile storage before Wi-Fi association, registers that encrypted peer and follows the AP's
// channel; it never drives an output. A separate low-priority task speaks only the frozen node2
// enrollment topics over verified MQTT TLS with its own bench login, and stages, activates and
// re-acks pair records without blocking the radio.

#include <Arduino.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <nvs.h>
#include <time.h>

#include <atomic>
#include <cstdio>
#include <cstring>

#include <cert_time.h>
#include <enrollment.h>
#include <frame_v1.h>
#include <peer_session.h>
#include <records.h>

#if __has_include("secrets.h")
#include "secrets.h"
#endif

// Placeholders only. Without secrets.h the radio still runs from an installed nonvolatile record,
// and enrollment stays disabled because no broker login exists.
#ifndef RX_WIFI_SSID
#define RX_WIFI_SSID ""
#define RX_WIFI_PASS ""
#define RX_MQTT_HOST ""
#define RX_MQTT_PORT 8883
#define RX_MQTT_USERNAME ""
#define RX_MQTT_PASSWORD ""
#define RX_FALLBACK_CHANNEL 6
#endif
#ifndef RX_MQTT_PORT
#define RX_MQTT_PORT 8883
#endif
#ifndef RX_FALLBACK_CHANNEL
#define RX_FALLBACK_CHANNEL 6
#endif
#ifndef RX_NTP_SERVER_1
#define RX_NTP_SERVER_1 "pool.ntp.org"
#endif
#ifndef RX_NTP_SERVER_2
#define RX_NTP_SERVER_2 "time.google.com"
#endif

#if __has_include("mqtt_ca.h")
#include "mqtt_ca.h"
#define RX_HAS_CA 1
#else
#define RX_HAS_CA 0
#endif

namespace {

// The enrollment topics are literal per role, never wildcards. The receiver publishes only its own
// hello and ack and reads only its own config; it has no actuator or command topic.
constexpr char kTopicHello[] = "lab/pair/v1/node2/hello";
constexpr char kTopicAck[] = "lab/pair/v1/node2/ack";
constexpr char kTopicConfig[] = "lab/pair/v1/node2/config";

// Same approved policy as the production Arduino: verified chain against the lab CA, a trusted
// wall clock before any TLS byte, and the explicit peer-certificate validity window.
constexpr long long kTrustedTimeMinEpoch = 1704067200;  // 2024-01-01T00:00:00Z
constexpr unsigned long kTlsHandshakeTimeoutS = 10;
constexpr unsigned long kMqttConnectTimeoutMs = 1000;
constexpr unsigned int kMqttSocketTimeoutS = 1;
constexpr unsigned int kMqttKeepAliveS = 5;
constexpr unsigned long kReconnectIntervalMs = 5000;
constexpr size_t kMqttBufferBytes = 768;  // one 512-byte config plus MQTT framing
// Contract ceiling for periodic hellos; rotation waits for the next one at most.
constexpr uint32_t kHelloIntervalMs = 30000;
constexpr uint32_t kPairPollMs = 20;

constexpr bool strEq(const char* a, const char* b) {
  if (a == nullptr || b == nullptr) return false;
  while (*a != '\0' && *a == *b) {
    ++a;
    ++b;
  }
  return *a == *b;
}

constexpr bool kEnrollReady =
    RX_HAS_CA && sizeof(RX_MQTT_HOST) > 1 && sizeof(RX_MQTT_USERNAME) > 1 &&
    sizeof(RX_MQTT_PASSWORD) > 1;
static_assert(RX_MQTT_PORT == 8883, "RX_MQTT_PORT must stay 8883; there is no plaintext fallback");
static_assert(sizeof(RX_MQTT_USERNAME) == 1 || strEq(RX_MQTT_USERNAME, "bench_node2"),
              "RX_MQTT_USERNAME must be the dedicated bench_node2 login");
static_assert(RX_FALLBACK_CHANNEL >= 1 && RX_FALLBACK_CHANNEL <= 13,
              "RX_FALLBACK_CHANNEL must be 1-13");
constexpr char kSsid[] = RX_WIFI_SSID;
static_assert(sizeof kSsid <= 33, "RX_WIFI_SSID must be at most 32 characters");
constexpr char kPass[] = RX_WIFI_PASS;
static_assert(sizeof kPass <= 65, "RX_WIFI_PASS must be at most 64 characters");
constexpr uint8_t kFallbackChannel = RX_FALLBACK_CHANNEL;

constexpr size_t kRecordCap = 512;  // fits one full stats line
constexpr size_t kRingSlots = 4;    // the callback never waits for the loop
constexpr uint32_t kStatsPeriodMs = 5000;
constexpr uint32_t kFallbackDwellMs = 3000;  // real listening on the fallback channel
constexpr uint32_t kAssocFirstMs = 5000;     // one bounded association attempt
constexpr uint32_t kAssocMaxMs = 30000;
constexpr uint32_t kRadioFirstRetryMs = 1000;
constexpr uint32_t kRadioMaxRetryMs = 30000;

constexpr char kPairNamespace[] = "pair";
constexpr char kKeyInstalled[] = "installed";

// ---- sanitized logging ------------------------------------------------------------------------

SemaphoreHandle_t sLogLock = nullptr;

void emit(const char* line) {
  if (sLogLock != nullptr) xSemaphoreTake(sLogLock, portMAX_DELAY);
  Serial.println(line);
  if (sLogLock != nullptr) xSemaphoreGive(sLogLock);
}

// ---- nonvolatile pair records -----------------------------------------------------------------

SemaphoreHandle_t sRecLock = nullptr;
enroll::Installed sRecords;

void emitStorageFault(const char* op, const char* slot) {
  char line[128];
  snprintf(line, sizeof line, "{\"ev\":\"pair\",\"state\":\"storageFault\",\"op\":\"%s\",\"slot\":\"%s\"}",
           op, slot);
  emit(line);
}

struct PairStorage {
  nvs_handle_t handle;

  enroll::Stored read(const char* key, enroll::Record& out) {
    uint8_t buf[enroll::kRecordBytes];
    enroll::ClearOnExit<decltype(buf)> clearBuf{buf};
    size_t len = sizeof buf;
    const esp_err_t err = nvs_get_blob(handle, key, buf, &len);
    if (err == ESP_ERR_NVS_NOT_FOUND) return enroll::Stored::Missing;
    if (err != ESP_OK || !enroll::decodeRecord(buf, len, out)) return enroll::Stored::Fault;
    return enroll::Stored::Valid;
  }

#if RX_HAS_CA
  bool writable = false;
  bool marked = false;

  bool markInstalled() {
    if (marked) return true;
    if (nvs_set_u8(handle, kKeyInstalled, 1) != ESP_OK || nvs_commit(handle) != ESP_OK) {
      emitStorageFault("write", kKeyInstalled);
      return false;
    }
    uint8_t marker = 0;
    marked = nvs_get_u8(handle, kKeyInstalled, &marker) == ESP_OK && marker == 1;
    if (!marked) emitStorageFault("readback", kKeyInstalled);
    return marked;
  }

  bool write(const char* key, const enroll::Record& r) {
    uint8_t buf[enroll::kRecordBytes];
    enroll::ClearOnExit<decltype(buf)> clearBuf{buf};
    const size_t len = enroll::encodeRecord(r, buf, sizeof buf);
    if (nvs_set_blob(handle, key, buf, len) != ESP_OK || nvs_commit(handle) != ESP_OK) {
      emitStorageFault("write", key);
      return false;
    }
    enroll::Record check;
    enroll::ClearOnExit<enroll::Record> clearCheck{check};
    if (read(key, check) != enroll::Stored::Valid || !enroll::sameRecord(check, r)) {
      emitStorageFault("readback", key);
      return false;
    }
    return true;
  }

  bool remove(const char* key) {
    const esp_err_t err = nvs_erase_key(handle, key);
    if (err == ESP_ERR_NVS_NOT_FOUND) return true;
    if (err != ESP_OK || nvs_commit(handle) != ESP_OK) {
      emitStorageFault("erase", key);
      return false;
    }
    size_t len = 0;
    if (nvs_get_blob(handle, key, nullptr, &len) != ESP_ERR_NVS_NOT_FOUND) {
      emitStorageFault("readback", key);
      return false;
    }
    return true;
  }
#endif
} sStore;

// Load before Wi-Fi association. A broken stage never replaces the last valid active record.
void loadRecords() {
  if (nvs_open(kPairNamespace, NVS_READWRITE, &sStore.handle) != ESP_OK) {
    emitStorageFault("open", kPairNamespace);
    sRecords.activeFault = true;
    return;
  }
  const enroll::Stored active = sStore.read(enroll::kKeyActive, sRecords.active);
  const enroll::Stored staged = sStore.read(enroll::kKeyStaged, sRecords.staged);
  uint8_t marker = 0;
  const esp_err_t markerStatus = nvs_get_u8(sStore.handle, kKeyInstalled, &marker);
  const bool marked = markerStatus == ESP_OK && marker == 1;
  const bool markerFault = markerStatus != ESP_ERR_NVS_NOT_FOUND && !marked;
  size_t len = 0;
  const bool orphanedPrev = active == enroll::Stored::Missing &&
      nvs_get_blob(sStore.handle, enroll::kKeyPrev, nullptr, &len) != ESP_ERR_NVS_NOT_FOUND;
  enroll::resolveStored(sRecords, active, marked || markerFault || orphanedPrev, staged);
  if (markerFault) emitStorageFault("read", kKeyInstalled);
  if (sRecords.activeFault) emitStorageFault("read", enroll::kKeyActive);
  if (staged == enroll::Stored::Fault) emitStorageFault("read", enroll::kKeyStaged);
#if RX_HAS_CA
  sStore.writable = !sRecords.activeFault;
  sStore.marked = marked;
#endif
}

bool snapshotActive(enroll::Record& out) {
  if (sRecLock == nullptr) return false;
  xSemaphoreTake(sRecLock, portMAX_DELAY);
  const bool has = sRecords.hasActive;
  if (has) out = sRecords.active;
  xSemaphoreGive(sRecLock);
  return has;
}

#if RX_HAS_CA
void snapshotRecords(enroll::Installed& out) {
  xSemaphoreTake(sRecLock, portMAX_DELAY);
  out = sRecords;
  xSemaphoreGive(sRecLock);
}

void commitStaged(const enroll::Record& r) {
  xSemaphoreTake(sRecLock, portMAX_DELAY);
  sRecords.staged = r;
  sRecords.hasStaged = true;
  xSemaphoreGive(sRecLock);
}

void commitActive(const enroll::Record* r) {
  xSemaphoreTake(sRecLock, portMAX_DELAY);
  if (r) sRecords.active = *r;
  else enroll::clear(&sRecords.active, sizeof sRecords.active);
  enroll::clear(&sRecords.staged, sizeof sRecords.staged);
  sRecords.hasActive = r != nullptr;
  sRecords.hasStaged = false;
  sRecords.activeFault = r == nullptr;
  xSemaphoreGive(sRecLock);
}
#endif

// The channel to listen on while disconnected: the installed pair's channel, else the build
// default. While associated the AP owns the channel and nothing here touches it.
uint8_t dwellChannel() {
  if (sRecLock == nullptr) return kFallbackChannel;
  xSemaphoreTake(sRecLock, portMAX_DELAY);
  const uint8_t channel = sRecords.hasActive ? sRecords.active.channel : kFallbackChannel;
  xSemaphoreGive(sRecLock);
  return channel;
}

// ---- radio ------------------------------------------------------------------------------------

char sClientId[32] = {};

struct Slot {
  uint32_t arrivalMs;
  uint16_t len;
  char data[rx::kMaxFrameBytes];
};

Slot sSlots[kRingSlots];
uint8_t sStationMac[6] = {};       // this station, written once in setup()
uint8_t sAppliedPeer[6] = {};      // peer of the registered encrypted station
uint32_t sAppliedGeneration = 0;  // nonzero generations are immutable
std::atomic<uint8_t> sHead{0};
std::atomic<uint8_t> sTail{0};
std::atomic<uint32_t> sDropped{0};   // ring full or empty frame
std::atomic<uint32_t> sForeign{0};   // unexpected source, non-unicast destination, or no registration
std::atomic<bool> sPeerReady{false};  // set only after the encrypted peer is registered

enum class Link { Dwell, Scanning, Up };
Link sLink = Link::Dwell;
uint32_t sLinkAt = 0;
uint32_t sAttemptWindowMs = kAssocFirstMs;
uint32_t sAttempts = 0;
uint32_t sAssociations = 0;
uint32_t sChannelFails = 0;

enum class Radio { Unconfigured, Down, Up };
Radio sRadio = Radio::Unconfigured;
uint32_t sNextRadioTry = 0;
uint32_t sRadioRetryMs = kRadioFirstRetryMs;
uint32_t sRadioStarts = 0;
uint32_t sRadioFails = 0;

rx::PeerSession sSession;
uint32_t sLastAcceptedAt = 0;
uint32_t sStatsAt = 0;

const char* linkName() {
  switch (sLink) {
    case Link::Dwell: return "dwell";
    case Link::Scanning: return "scanning";
    case Link::Up: return "up";
  }
  return "dwell";
}

const char* radioName() {
  switch (sRadio) {
    case Radio::Unconfigured: return "unconfigured";
    case Radio::Down: return "down";
    case Radio::Up: return "up";
  }
  return "down";
}

// The measured channel, or 0 when the radio cannot report one; the configured fallback is never
// reported as if it were measured.
uint8_t measuredChannel() {
  uint8_t primary = 0;
  wifi_second_chan_t second = WIFI_SECOND_CHAN_NONE;
  if (esp_wifi_get_channel(&primary, &second) != ESP_OK) return 0;
  return primary >= 1 && primary <= 14 ? primary : 0;
}

void emitLink(uint32_t now, const char* state) {
  char line[128];
  char chText[5] = "null";  // same unknown-channel meaning as the stats record
  const uint8_t ch = measuredChannel();
  if (ch != 0) snprintf(chText, sizeof chText, "%u", (unsigned)ch);
  const int n = snprintf(line, sizeof line,
                         "{\"ev\":\"link\",\"at\":%lu,\"state\":\"%s\",\"ch\":%s,\"attempts\":%lu}",
                         (unsigned long)now, state, chText, (unsigned long)sAttempts);
  if (n > 0 && (size_t)n < sizeof line) emit(line);
}

void emitRadio(const char* state, const char* err) {
  char line[128];
  const uint32_t now = millis();
  const int n = err == nullptr
                    ? snprintf(line, sizeof line, "{\"ev\":\"radio\",\"at\":%lu,\"state\":\"%s\"}",
                               (unsigned long)now, state)
                    : snprintf(line, sizeof line,
                               "{\"ev\":\"radio\",\"at\":%lu,\"state\":\"%s\",\"err\":\"%s\"}",
                               (unsigned long)now, state, err);
  if (n > 0 && (size_t)n < sizeof line) emit(line);
}

void emitReject(const char* why, size_t len, uint32_t at) {
  char line[112];
  const int n = snprintf(line, sizeof line,
                         "{\"ev\":\"reject\",\"at\":%lu,\"why\":\"%s\",\"len\":%u}",
                         (unsigned long)at, why, (unsigned)len);
  if (n > 0 && (size_t)n < sizeof line) emit(line);
}

void onRecv(const esp_now_recv_info_t* info, const uint8_t* data, int len) {
  // Nothing is accepted before the encrypted peer exists, so an unencrypted frame cannot slip in.
  if (!sPeerReady.load(std::memory_order_acquire)) {
    sForeign.fetch_add(1, std::memory_order_relaxed);
    return;
  }
  if (info == nullptr || data == nullptr || len <= 0 || info->src_addr == nullptr ||
      info->des_addr == nullptr) {
    sDropped.fetch_add(1, std::memory_order_relaxed);
    return;
  }
  // Unicast to this station only: broadcast and multicast destinations are never ours.
  if ((info->des_addr[0] & 0x01) != 0 ||
      std::memcmp(info->des_addr, sStationMac, sizeof sStationMac) != 0) {
    sForeign.fetch_add(1, std::memory_order_relaxed);
    return;
  }
  if (std::memcmp(info->src_addr, sAppliedPeer, sizeof sAppliedPeer) != 0) {
    sForeign.fetch_add(1, std::memory_order_relaxed);
    return;
  }
  const uint8_t head = sHead.load(std::memory_order_relaxed);
  const uint8_t next = (uint8_t)((head + 1) % kRingSlots);
  if (next == sTail.load(std::memory_order_acquire)) {
    sDropped.fetch_add(1, std::memory_order_relaxed);
    return;
  }
  Slot& slot = sSlots[head];
  slot.arrivalMs = millis();
  // An oversized frame keeps its real length so the decoder rejects it as oversize.
  slot.len = (uint16_t)(len > 0xFFFF ? 0xFFFF : len);
  std::memcpy(slot.data, data, (size_t)len < rx::kMaxFrameBytes ? (size_t)len : rx::kMaxFrameBytes);
  sHead.store(next, std::memory_order_release);
}

void handleFrame(const char* data, size_t len, uint32_t arrivalMs) {
  rx::Frame f;
  const rx::Reject r = rx::parseFrameV1(data, len, f);
  if (r != rx::Reject::None) {
    sSession.noteRejects(r);
    emitReject(rx::rejectName(r), len, arrivalMs);
    return;
  }
  bool ahtNew = false;
  const rx::Reject s = sSession.accept(f, arrivalMs, &ahtNew);
  if (s != rx::Reject::None) {
    emitReject(rx::rejectName(s), len, arrivalMs);
    return;
  }
  const uint32_t gapMs = sSession.counters().accepted > 1 ? arrivalMs - sLastAcceptedAt : 0;
  sLastAcceptedAt = arrivalMs;
  char line[kRecordCap];
  if (rx::formatRxRecord(f, arrivalMs, gapMs, ahtNew, line, sizeof line)) emit(line);
}

void drainRing() {
  uint8_t tail = sTail.load(std::memory_order_acquire);
  while (tail != sHead.load(std::memory_order_acquire)) {
    const Slot& slot = sSlots[tail];
    handleFrame(slot.data, slot.len, slot.arrivalMs);
    tail = (uint8_t)((tail + 1) % kRingSlots);
    sTail.store(tail, std::memory_order_release);
  }
  sSession.noteRejects(rx::Reject::QueueFull, sDropped.exchange(0, std::memory_order_relaxed));
  sSession.noteRejects(rx::Reject::Peer, sForeign.exchange(0, std::memory_order_relaxed));
}

// The only place the channel is forced: disconnected, before any association attempt. While
// associated or scanning the AP or the scan owns the channel and nothing here overrides it.
bool forceDwellChannel() {
  if (esp_wifi_set_channel(dwellChannel(), WIFI_SECOND_CHAN_NONE) == ESP_OK) return true;
  ++sChannelFails;
  return false;
}

void enterDwell(uint32_t now) {
  WiFi.disconnect(false, false);
  forceDwellChannel();
  sLink = Link::Dwell;
  sLinkAt = now;
}

void serviceLink(uint32_t now) {
  switch (sLink) {
    case Link::Up:
      if (WiFi.status() != WL_CONNECTED) {
        enterDwell(now);
        emitLink(now, linkName());
      }
      return;
    case Link::Scanning:
      if (WiFi.status() == WL_CONNECTED) {
        sLink = Link::Up;
        sLinkAt = now;
        sAttemptWindowMs = kAssocFirstMs;
        ++sAssociations;
        emitLink(now, linkName());
        return;
      }
      if (now - sLinkAt >= sAttemptWindowMs) {
        // Each failed attempt is followed by a longer window, capped, but always after a real dwell.
        sAttemptWindowMs = sAttemptWindowMs * 2 > kAssocMaxMs ? kAssocMaxMs : sAttemptWindowMs * 2;
        enterDwell(now);
        emitLink(now, linkName());
      }
      return;
    case Link::Dwell:
      if (kSsid[0] == '\0') return;  // no AP configured: listen on the fallback channel only
      if (now - sLinkAt < kFallbackDwellMs) return;
      ++sAttempts;
      sLink = Link::Scanning;
      sLinkAt = now;
      WiFi.begin(kSsid, kPass, dwellChannel());
      emitLink(now, linkName());
      return;
  }
}

// A station restart drops the ESP-NOW registration, so the encrypted peer is re-added from the
// installed record after every init, and a lost registration or an activated rotation is rebuilt
// here. The peer follows the station channel.
void ensureRadio(uint32_t now) {
  enroll::Record rec;
  enroll::ClearOnExit<enroll::Record> clearRec{rec};
  if (!snapshotActive(rec)) {
    if (sRadio != Radio::Unconfigured) {
      sPeerReady.store(false, std::memory_order_release);
      esp_now_deinit();
      sAppliedGeneration = 0;
      sRadio = Radio::Unconfigured;
      emitRadio("unconfigured", nullptr);
    }
    return;
  }

  if (sAppliedGeneration == rec.generation && esp_now_is_peer_exist(rec.peer)) {
    if (sRadio != Radio::Up) {
      sRadio = Radio::Up;
      sRadioRetryMs = kRadioFirstRetryMs;
      ++sRadioStarts;
      emitRadio("up", nullptr);
    }
    return;
  }

  sPeerReady.store(false, std::memory_order_release);
  if (sRadio == Radio::Up) {  // registration was lost, or an activation replaced the peer/keys
    sRadio = Radio::Down;
    sNextRadioTry = now;
    emitRadio("lost", nullptr);
  }
  if ((int32_t)(now - sNextRadioTry) < 0) return;
  esp_now_deinit();
  esp_err_t err = esp_now_init();
  if (err == ESP_OK) err = esp_now_set_pmk(rec.pmk);
  if (err == ESP_OK) err = esp_now_register_recv_cb(onRecv);
  esp_now_peer_info_t peer{};
  enroll::ClearOnExit<esp_now_peer_info_t> clearPeer{peer};
  std::memcpy(peer.peer_addr, rec.peer, sizeof rec.peer);
  std::memcpy(peer.lmk, rec.lmk, sizeof rec.lmk);
  peer.channel = 0;  // follow the station channel, so an AP channel change needs no re-add
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = true;
  if (err == ESP_OK) err = esp_now_add_peer(&peer);
  if (err == ESP_OK) {
    std::memcpy(sAppliedPeer, rec.peer, sizeof sAppliedPeer);
    sAppliedGeneration = rec.generation;
    sPeerReady.store(true, std::memory_order_release);
    sRadio = Radio::Up;
    sRadioRetryMs = kRadioFirstRetryMs;
    ++sRadioStarts;
    emitRadio("up", nullptr);
    return;
  }
  ++sRadioFails;
  sRadioRetryMs = sRadioRetryMs * 2 > kRadioMaxRetryMs ? kRadioMaxRetryMs : sRadioRetryMs * 2;
  sNextRadioTry = now + sRadioRetryMs;
  esp_now_deinit();
  emitRadio("down", esp_err_to_name(err));
}

void emitStats(uint32_t now) {
  char line[kRecordCap];
  if (rx::formatStatsRecord(sSession, now, linkName(), radioName(), measuredChannel(), line,
                             sizeof line))
    emit(line);
  // Radio and association counters, separate so the frame record keeps its fixed shape.
  const int n = snprintf(
      line, sizeof line,
      "{\"ev\":\"radioStats\",\"at\":%lu,\"starts\":%lu,\"fails\":%lu,\"attempts\":%lu,"
      "\"associations\":%lu,\"channelFails\":%lu}",
      (unsigned long)now, (unsigned long)sRadioStarts, (unsigned long)sRadioFails,
      (unsigned long)sAttempts, (unsigned long)sAssociations, (unsigned long)sChannelFails);
  if (n > 0 && (size_t)n < sizeof line) emit(line);
}

// ---- enrollment over verified MQTT TLS --------------------------------------------------------

class EnrollmentTls : public WiFiClientSecure {
 public:
  EnrollmentTls() {
#if RX_HAS_CA
    setCACert(MQTT_CA_CERT);
#endif
    setHandshakeTimeout(kTlsHandshakeTimeoutS);
    setTimeout(kMqttConnectTimeoutMs);
  }

  // Same policy as hw/firmware/src/fast_connect.cpp: the verified leaf must exist and the trusted
  // wall clock must sit inside its validity window before any application byte is written.
  bool peerCertificateCurrent() {
    const mbedtls_x509_crt* certificate = getPeerCertificate();
    if (certificate == nullptr) return false;
    const long long now = static_cast<long long>(time(nullptr));
    if (now < kTrustedTimeMinEpoch) return false;
    const mbedtls_x509_time& from = certificate->valid_from;
    const mbedtls_x509_time& to = certificate->valid_to;
    return certificateTimeValid(now, CalendarTime{from.year, from.mon, from.day, from.hour,
                                                  from.min, from.sec},
                                CalendarTime{to.year, to.mon, to.day, to.hour, to.min, to.sec});
  }

  size_t write(uint8_t byte) override {
    if (!allowApplicationWrite()) return 0;
    return WiFiClientSecure::write(byte);
  }
  size_t write(const uint8_t* buffer, size_t size) override {
    if (!allowApplicationWrite()) return 0;
    return WiFiClientSecure::write(buffer, size);
  }
  void stop() override {
    certState_ = 0;
    WiFiClientSecure::stop();
  }

 private:
  bool allowApplicationWrite() {
    if (certState_ == 1) return true;
    if (certState_ == 2) return false;
    certState_ = peerCertificateCurrent() ? 1 : 2;
    return certState_ == 1;
  }

  int8_t certState_ = 0;
};

#if RX_HAS_CA
EnrollmentTls sTls;
PubSubClient sMqtt(sTls);

char sNonce[enroll::kNonceChars + 1] = {};
bool sMqttBufferOk = false;
bool sPairSession = false;
uint32_t sLastConnectAt = 0;
uint32_t sHelloAt = 0;

bool wallClockTrusted() {
  return static_cast<long long>(time(nullptr)) >= kTrustedTimeMinEpoch;
}

void newNonce() {
  static const char hex[] = "0123456789abcdef";
  uint8_t raw[16];
  for (size_t i = 0; i < sizeof raw; ++i) raw[i] = (uint8_t)esp_random();
  for (size_t i = 0; i < sizeof raw; ++i) {
    sNonce[i * 2] = hex[raw[i] >> 4];
    sNonce[i * 2 + 1] = hex[raw[i] & 0x0F];
  }
  sNonce[enroll::kNonceChars] = '\0';
}

void emitPair(const char* state, uint32_t generation, const char* why) {
  char line[160];
  const int n = why == nullptr
                    ? snprintf(line, sizeof line,
                               "{\"ev\":\"pair\",\"at\":%lu,\"state\":\"%s\",\"gen\":%lu}",
                               (unsigned long)millis(), state, (unsigned long)generation)
                    : snprintf(line, sizeof line,
                               "{\"ev\":\"pair\",\"at\":%lu,\"state\":\"%s\",\"gen\":%lu,"
                               "\"why\":\"%s\"}",
                               (unsigned long)millis(), state, (unsigned long)generation, why);
  if (n > 0 && (size_t)n < sizeof line) emit(line);
}

void publishHello() {
  xSemaphoreTake(sRecLock, portMAX_DELAY);
  const uint32_t generation = sRecords.active.generation;
  xSemaphoreGive(sRecLock);
  char payload[192];
  if (!enroll::formatHello(payload, sizeof payload, sStationMac, sNonce, generation)) return;
  if (sMqtt.publish(kTopicHello, payload)) {
    emitPair("hello", generation, nullptr);
  } else {
    emitPair("helloFailed", generation, nullptr);
  }
}

void publishAck(const char* nonce, uint32_t generation, const char* state) {
  char payload[192];
  if (!enroll::formatAck(payload, sizeof payload, nonce, generation, state)) return;
  if (!sMqtt.publish(kTopicAck, payload)) emitPair("ackFailed", generation, state);
}

bool promoteStaged(const enroll::Installed& snap) {
  const auto result = enroll::persistActivation(sStore, snap.hasActive ? &snap.active : nullptr,
                                                snap.staged);
  if (result != enroll::ActivationWrite::Complete) {
    sStore.writable = false;  // Reboot to resolve an uncertain write from flash, not stale RAM.
    if (result == enroll::ActivationWrite::ActiveFailed) commitActive(nullptr);
    return false;
  }
  commitActive(&snap.staged);
  sStore.remove(enroll::kKeyStaged);  // A leftover stage at the active generation is ignored.
  return true;
}

void handleConfig(const char* payload, size_t len) {
  if (len > enroll::kMaxConfigBytes) {
    emitPair("reject", 0, enroll::rejectName(enroll::Reject::Oversize));
    return;
  }
  if (!sStore.writable) return;
  enroll::Config cfg;
  enroll::ClearOnExit<enroll::Config> clearConfig{cfg};
  const enroll::Reject parsed = enroll::parseConfig(payload, len, cfg);
  if (parsed != enroll::Reject::None) {
    emitPair("reject", 0, enroll::rejectName(parsed));
    return;
  }
  enroll::Installed snap;
  enroll::ClearOnExit<enroll::Installed> clearSnapshot{snap};
  snapshotRecords(snap);
  const enroll::Decision d =
      enroll::decide(cfg, sStationMac, sNonce, snap.hasActive ? &snap.active : nullptr,
                     snap.hasStaged ? &snap.staged : nullptr);
  switch (d.plan) {
    case enroll::Plan::Stage:
      if (!sStore.write(enroll::kKeyStaged, cfg.record)) {
        sStore.writable = false;
        emitPair("reject", cfg.generation, "storage");
        return;
      }
      commitStaged(cfg.record);
      emitPair("staged", cfg.generation, nullptr);
      publishAck(cfg.nonce, cfg.generation, "staged");
      return;
    case enroll::Plan::AckStaged:
      publishAck(cfg.nonce, cfg.generation, "staged");
      return;
    case enroll::Plan::Activate:
      if (!promoteStaged(snap)) {
        emitPair("reject", cfg.generation, "storage");
        return;
      }
      emitPair("active", cfg.generation, nullptr);
      publishAck(cfg.nonce, cfg.generation, "active");
      return;
    case enroll::Plan::AckActive:
      if (!sStore.markInstalled()) {
        sStore.writable = false;
        emitPair("reject", cfg.generation, "storage");
        return;
      }
      publishAck(cfg.nonce, cfg.generation, "active");
      return;
    case enroll::Plan::None:
    case enroll::Plan::Count:
      emitPair("reject", cfg.generation, enroll::rejectName(d.reject));
      return;
  }
}

void onPairMessage(char* topic, byte* payload, unsigned int length) {
  if (std::strcmp(topic, kTopicConfig) != 0) return;
  handleConfig(reinterpret_cast<const char*>(payload), length);
  enroll::clear(payload, length);
}

bool connectPairMqtt() {
  if (!sMqttBufferOk) return false;
  sMqtt.setServer(RX_MQTT_HOST, RX_MQTT_PORT);
  sMqtt.setSocketTimeout(kMqttSocketTimeoutS);
  sMqtt.setKeepAlive(kMqttKeepAliveS);
  if (!sMqtt.connect(sClientId, RX_MQTT_USERNAME, RX_MQTT_PASSWORD)) {
    emitPair("connectFailed", 0, nullptr);
    return false;
  }
  if (!sMqtt.subscribe(kTopicConfig, 0)) {
    emitPair("subscribeFailed", 0, nullptr);
    sMqtt.disconnect();
    return false;
  }
  return true;
}

// Owns the enrollment session only. It never touches the ESP-NOW radio: an activated record is
// picked up by the loop, so a slow handshake or a dead broker cannot delay frame decoding.
void pairTask(void*) {
  for (;;) {
    const uint32_t now = millis();
    if (!sStore.writable || WiFi.status() != WL_CONNECTED || !wallClockTrusted()) {
      if (sPairSession) {
        sMqtt.disconnect();
        sPairSession = false;
      }
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    if (!sPairSession) {
      if (now - sLastConnectAt >= kReconnectIntervalMs) {
        sLastConnectAt = now;
        newNonce();  // fresh per session; every hello of this session repeats it
        if (connectPairMqtt()) {
          sPairSession = true;
          publishHello();
          sHelloAt = millis();
          emitPair("connected", 0, nullptr);
        }
      }
    } else if (!sMqtt.connected()) {
      sPairSession = false;
      sLastConnectAt = millis();
    } else {
      sMqtt.loop();
      if (sStore.writable && millis() - sHelloAt >= kHelloIntervalMs) {
        publishHello();
        sHelloAt = millis();
      }
    }
    vTaskDelay(pdMS_TO_TICKS(kPairPollMs));
  }
}
#endif  // RX_HAS_CA

}  // namespace

void setup() {
  Serial.begin(115200);
  sLogLock = xSemaphoreCreateMutex();
  sRecLock = xSemaphoreCreateMutex();

  // The pair is read from flash before any network association, so cold boot with no AP, broker or
  // gateway still starts the encrypted radio.
  loadRecords();

  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  esp_wifi_set_ps(WIFI_PS_NONE);  // a sleeping station misses peer frames
  WiFi.macAddress(sStationMac);
  snprintf(sClientId, sizeof sClientId, "bench-node2-%02x%02x%02x%02x%02x%02x", sStationMac[0],
           sStationMac[1], sStationMac[2], sStationMac[3], sStationMac[4], sStationMac[5]);

  const char* pairState = sRecords.activeFault ? "storageFault" :
                          sRecords.hasActive ? "paired" : "unpaired";
  char line[192];
  snprintf(line, sizeof line,
           "{\"ev\":\"boot\",\"at\":%lu,\"fw\":\"bench-receiver\",\"pair\":\"%s\","
           "\"gen\":%lu,\"enroll\":\"%s\",\"fallbackCh\":%u}",
           (unsigned long)millis(), pairState, (unsigned long)sRecords.active.generation,
           kEnrollReady && !sRecords.activeFault ? "ready" : "disabled",
           (unsigned)dwellChannel());
  emit(line);

  enterDwell(millis());  // disconnected and listening on the pair's channel before any attempt
  emitLink(millis(), linkName());

  sRadio = Radio::Down;
  sRadioRetryMs = kRadioFirstRetryMs;
  sNextRadioTry = millis();
  sStatsAt = millis();
  ensureRadio(millis());

#if RX_HAS_CA
  configTime(0, 0, RX_NTP_SERVER_1, RX_NTP_SERVER_2);
  sMqtt.setCallback(onPairMessage);
  sMqttBufferOk = sMqtt.setBufferSize(kMqttBufferBytes);
  if (kEnrollReady && sStore.writable && sMqttBufferOk && sRecLock != nullptr) {
    xTaskCreatePinnedToCore(pairTask, "pair", 8192, nullptr, 1, nullptr, 0);
  }
#endif
}

void loop() {
  const uint32_t now = millis();
  serviceLink(now);
  drainRing();
  ensureRadio(now);
  if (now - sStatsAt >= kStatsPeriodMs) {
    sStatsAt = now;
    emitStats(millis());
  }
  delay(2);
}
