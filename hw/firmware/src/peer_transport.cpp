#include "peer_transport.h"

#include <Arduino.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <esp_mac.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <freertos/semphr.h>
#include <nvs.h>

#include <algorithm>
#include <atomic>
#include <cstring>

#include <enrollment.h>
#include <peer_smoke.h>

#include "provision.h"
#include "config.h"

namespace {

constexpr char kHello[] = "lab/pair/v1/node2/hello";
constexpr char kAck[] = "lab/pair/v1/node2/ack";
constexpr char kPairNamespace[] = "pair";
constexpr char kInstalled[] = "installed";
constexpr uint32_t kHelloMs = 30000;
constexpr uint32_t kDwellMs = 3000;
constexpr uint32_t kFirstAttemptMs = 5000;
constexpr uint32_t kMaxAttemptMs = 30000;
constexpr uint32_t kFirstRadioRetryMs = 1000;
constexpr uint32_t kMaxRadioRetryMs = 30000;

// Same journal, installed marker and readback rules as the receiver library. The MQTT task is the
// only writer after setup; the Arduino loop copies active material without waiting for flash I/O.
struct PairStorage {
  nvs_handle_t handle;
  bool writable = false;
  bool marked = false;

  enroll::Stored read(const char* key, enroll::Record& out) {
    uint8_t buf[enroll::kRecordBytes];
    enroll::ClearOnExit<decltype(buf)> wipe{buf};
    size_t len = sizeof buf;
    const auto err = nvs_get_blob(handle, key, buf, &len);
    if (err == ESP_ERR_NVS_NOT_FOUND) return enroll::Stored::Missing;
    return err == ESP_OK && enroll::decodeRecord(buf, len, out) ? enroll::Stored::Valid
                                                               : enroll::Stored::Fault;
  }

  bool markInstalled() {
    if (marked) return true;
    if (nvs_set_u8(handle, kInstalled, 1) != ESP_OK || nvs_commit(handle) != ESP_OK) return false;
    uint8_t marker = 0;
    marked = nvs_get_u8(handle, kInstalled, &marker) == ESP_OK && marker == 1;
    return marked;
  }

  bool write(const char* key, const enroll::Record& r) {
    uint8_t buf[enroll::kRecordBytes];
    enroll::ClearOnExit<decltype(buf)> wipe{buf};
    const size_t len = enroll::encodeRecord(r, buf, sizeof buf);
    if (nvs_set_blob(handle, key, buf, len) != ESP_OK || nvs_commit(handle) != ESP_OK) return false;
    enroll::Record check;
    enroll::ClearOnExit<enroll::Record> wipeCheck{check};
    return read(key, check) == enroll::Stored::Valid && enroll::sameRecord(check, r);
  }

  bool remove(const char* key) {
    const auto err = nvs_erase_key(handle, key);
    if (err == ESP_ERR_NVS_NOT_FOUND) return true;
    if (err != ESP_OK || nvs_commit(handle) != ESP_OK) return false;
    size_t len = 0;
    return nvs_get_blob(handle, key, nullptr, &len) == ESP_ERR_NVS_NOT_FOUND;
  }
} store;

enroll::Installed records;
SemaphoreHandle_t activeLock;
uint8_t stationMac[6];

void loadPair() {
  if (activeLock == nullptr || nvs_open(kPairNamespace, NVS_READWRITE, &store.handle) != ESP_OK) {
    records.activeFault = true;
    return;
  }
  const auto active = store.read(enroll::kKeyActive, records.active);
  const auto staged = store.read(enroll::kKeyStaged, records.staged);
  uint8_t marker = 0;
  const auto markerStatus = nvs_get_u8(store.handle, kInstalled, &marker);
  store.marked = markerStatus == ESP_OK && marker == 1;
  size_t len = 0;
  const bool orphan = active == enroll::Stored::Missing &&
      nvs_get_blob(store.handle, enroll::kKeyPrev, nullptr, &len) != ESP_ERR_NVS_NOT_FOUND;
  enroll::resolveStored(records, active, markerStatus != ESP_ERR_NVS_NOT_FOUND || orphan, staged);
  store.writable = !records.activeFault;
  if (staged == enroll::Stored::Fault) Serial.println("pair: staged storage fault");
}

bool readActive(enroll::Record& out) {
  if (activeLock == nullptr) return false;
  xSemaphoreTake(activeLock, portMAX_DELAY);
  const bool hasActive = records.hasActive;
  if (hasActive) out = records.active;
  xSemaphoreGive(activeLock);
  return hasActive;
}

void commitActive(const enroll::Record* active) {
  xSemaphoreTake(activeLock, portMAX_DELAY);
  if (active) records.active = *active;
  else enroll::clear(&records.active, sizeof records.active);
  enroll::clear(&records.staged, sizeof records.staged);
  records.hasActive = active != nullptr;
  records.hasStaged = false;
  records.activeFault = active == nullptr;
  onPairInstalled(active ? active->generation : 0);
  xSemaphoreGive(activeLock);
}

enum class Link { Dwell, Associating, Up };
Link stationLink = Link::Dwell;
uint32_t linkAt;
uint32_t attemptMs = kFirstAttemptMs;

void enterDwell(uint32_t now, uint8_t channel) {
  WiFi.disconnect(false, false);
  esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
  stationLink = Link::Dwell;
  linkAt = now;
}

void serviceLink(uint32_t now, uint8_t channel) {
  switch (stationLink) {
    case Link::Up:
      if (WiFi.status() != WL_CONNECTED) enterDwell(now, channel);
      return;
    case Link::Associating:
      if (WiFi.status() == WL_CONNECTED) {
        stationLink = Link::Up;
        attemptMs = kFirstAttemptMs;
      } else if (now - linkAt >= attemptMs) {
        attemptMs = std::min(attemptMs * 2, kMaxAttemptMs);
        enterDwell(now, channel);
      }
      return;
    case Link::Dwell: {
      const provision::Config& cfg = provisionConfig();
      if (now - linkAt < kDwellMs || cfg.ssid[0] == '\0') return;
      stationLink = Link::Associating;
      linkAt = now;
      WiFi.begin(cfg.ssid, cfg.wpass, channel);
      return;
    }
  }
}

constexpr unsigned kSlots = 4;
struct Packet {
  uint32_t generation;
  uint32_t arrival;
  size_t len;
  char bytes[rx::kMaxFrameBytes];
};

Packet ring[kSlots];
unsigned head, tail;
uint8_t appliedPeer[6];
portMUX_TYPE radioLock = portMUX_INITIALIZER_UNLOCKED;
std::atomic<uint32_t> registeredGeneration{0};
uint32_t nextRadioTry;
uint32_t radioRetryMs = kFirstRadioRetryMs;

void onReceive(const esp_now_recv_info_t* info, const uint8_t* bytes, int len) {
  const uint32_t generation = registeredGeneration.load();
  const uint32_t at = millis();
  if (!generation || !info || !info->src_addr || !info->des_addr || !bytes ||
      len <= 0 || static_cast<size_t>(len) > rx::kMaxFrameBytes ||
      std::memcmp(info->des_addr, stationMac, sizeof stationMac) != 0) return;

  portENTER_CRITICAL(&radioLock);
  const unsigned next = (head + 1) % kSlots;
  if (generation == registeredGeneration.load() && next != tail &&
      std::memcmp(info->src_addr, appliedPeer, sizeof appliedPeer) == 0) {
    auto& packet = ring[head];
    packet.generation = generation;
    packet.arrival = at;
    packet.len = len;
    std::memcpy(packet.bytes, bytes, len);
    head = next;
  }
  portEXIT_CRITICAL(&radioLock);
}

bool pop(Packet& packet) {
  portENTER_CRITICAL(&radioLock);
  const bool available = tail != head;
  if (available) {
    const auto& queued = ring[tail];
    packet.generation = queued.generation;
    packet.arrival = queued.arrival;
    packet.len = queued.len;
    std::memcpy(packet.bytes, queued.bytes, queued.len);
    tail = (tail + 1) % kSlots;
  }
  portEXIT_CRITICAL(&radioLock);
  return available;
}

void ensureRadio(const enroll::Record& active, uint32_t now) {
  if (const auto registered = registeredGeneration.load()) {
    if (registered == active.generation && esp_now_is_peer_exist(active.peer)) return;
    portENTER_CRITICAL(&radioLock);
    registeredGeneration.store(0);
    tail = head;
    portEXIT_CRITICAL(&radioLock);
    esp_now_deinit();
    nextRadioTry = now;
  }
  if (!active.generation || static_cast<int32_t>(now - nextRadioTry) < 0) return;

  auto err = esp_now_init();
  if (err == ESP_OK) err = esp_now_set_pmk(active.pmk);
  esp_now_peer_info_t peer{};
  enroll::ClearOnExit<esp_now_peer_info_t> wipe{peer};
  std::memcpy(peer.peer_addr, active.peer, sizeof active.peer);
  std::memcpy(peer.lmk, active.lmk, sizeof active.lmk);
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = true;  // channel zero follows the station, including after an AP channel change
  if (err == ESP_OK) err = esp_now_add_peer(&peer);
  if (err == ESP_OK) err = esp_now_register_recv_cb(onReceive);
  if (err == ESP_OK) {
    portENTER_CRITICAL(&radioLock);
    std::memcpy(appliedPeer, active.peer, sizeof appliedPeer);
    registeredGeneration.store(active.generation);
    portEXIT_CRITICAL(&radioLock);
    radioRetryMs = kFirstRadioRetryMs;
    Serial.printf("pair: radio ready, generation %lu at %lu ms\n",
                  (unsigned long)active.generation, (unsigned long)millis());
  } else {
    esp_now_deinit();
    nextRadioTry = now + radioRetryMs;
    radioRetryMs = std::min(radioRetryMs * 2, kMaxRadioRetryMs);
    Serial.printf("pair: radio registration failed (%s)\n", esp_err_to_name(err));
  }
}

char nonce[enroll::kNonceChars + 1];
uint32_t helloAt;
uint32_t stagedAck, activeAck;

void publishHello(PubSubClient& mqtt) {
  char payload[192];
  if (enroll::formatHello(payload, sizeof payload, stationMac, nonce, records.active.generation)) {
    mqtt.publish(kHello, payload);
  }
  helloAt = millis();
}

void publishAck(PubSubClient& mqtt, uint32_t& generation, const char* state) {
  if (!generation) return;
  char payload[192];
  if (enroll::formatAck(payload, sizeof payload, nonce, generation, state)) {
    mqtt.publish(kAck, payload);
  }
  generation = 0;  // the gateway retries against this session if the QoS 0 ack is lost
}

}  // namespace

void peerBegin(uint8_t mac[6]) {
  activeLock = xSemaphoreCreateMutex();
  loadPair();
  onPairInstalled(records.active.generation);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  esp_wifi_set_ps(WIFI_PS_NONE);
  // Read the factory station MAC from eFuse. WiFi.macAddress() can return all zeros until the
  // station interface finishes starting, and a zero MAC breaks the hello and the ESP-NOW filter.
  if (esp_read_mac(stationMac, ESP_MAC_WIFI_STA) != ESP_OK) {
    std::memset(stationMac, 0, sizeof stationMac);
    Serial.println("pair: could not read the station MAC");
  }
  std::memcpy(mac, stationMac, sizeof stationMac);

  const uint32_t now = millis();
  enterDwell(now, records.hasActive ? records.active.channel : PEER_FALLBACK_CHANNEL);
  nextRadioTry = now;
  ensureRadio(records.active, now);
  Serial.printf("pair: %s\n", records.activeFault ? "storage fault" :
                               records.hasActive ? "paired" : "unpaired");
}

void peerPoll() {
  const uint32_t now = millis();
  enroll::Record active;
  enroll::ClearOnExit<enroll::Record> wipe{active};
  const uint8_t channel = readActive(active) ? active.channel : PEER_FALLBACK_CHANNEL;
  // Apply an offline rotation's fallback before re-associating, never while joined or scanning.
  static uint8_t dwellChannel = channel;
  if (stationLink == Link::Dwell && channel != dwellChannel) enterDwell(now, channel);
  dwellChannel = channel;
  ensureRadio(active, now);
  serviceLink(now, channel);
  Packet packet;
  while (pop(packet)) {
    rx::Frame frame;
    if (decodePeerFrame(packet.bytes, packet.len, frame) == rx::Reject::None) {
      onPeerFrame(frame, packet.generation, packet.arrival);
    }
  }
}

void pairConnected(PubSubClient& mqtt) {
  activeAck = stagedAck = 0;
  if (!store.writable) return;
  static const char hex[] = "0123456789abcdef";
  for (size_t i = 0; i < enroll::kNonceChars; i += 2) {
    const auto byte = static_cast<uint8_t>(esp_random());
    nonce[i] = hex[byte >> 4];
    nonce[i + 1] = hex[byte & 0xf];
  }
  nonce[enroll::kNonceChars] = '\0';
  if (mqtt.subscribe(TOPIC_PAIR_CONFIG)) publishHello(mqtt);
  else helloAt = millis();
}

void pairPoll(PubSubClient& mqtt) {
  if (!store.writable) return;
  publishAck(mqtt, stagedAck, "staged");
  if (activeAck == registeredGeneration.load()) publishAck(mqtt, activeAck, "active");
  if (millis() - helloAt >= kHelloMs) {
    if (mqtt.subscribe(TOPIC_PAIR_CONFIG)) publishHello(mqtt);
    else helloAt = millis();
  }
}

void pairConfig(uint8_t* payload, size_t len) {
  enroll::Config config;
  enroll::ClearOnExit<enroll::Config> wipe{config};
  const auto parsed = enroll::parseConfig(reinterpret_cast<const char*>(payload), len, config);
  enroll::clear(payload, len);
  if (!store.writable) return;
  if (parsed != enroll::Reject::None) {
    Serial.printf("pair: config rejected (%s)\n", enroll::rejectName(parsed));
    return;
  }
  const auto decision = enroll::decide(config, stationMac, nonce,
      records.hasActive ? &records.active : nullptr, records.hasStaged ? &records.staged : nullptr);
  switch (decision.plan) {
    case enroll::Plan::Stage:
      if (!store.write(enroll::kKeyStaged, config.record)) break;
      records.staged = config.record;
      records.hasStaged = true;
      stagedAck = config.generation;
      return;
    case enroll::Plan::AckStaged:
      stagedAck = config.generation;
      return;
    case enroll::Plan::Activate: {
      enroll::Record next = records.staged;
      enroll::ClearOnExit<enroll::Record> wipeNext{next};
      const auto result = enroll::persistActivation(store,
          records.hasActive ? &records.active : nullptr, next);
      if (result == enroll::ActivationWrite::ActiveFailed) commitActive(nullptr);
      if (result != enroll::ActivationWrite::Complete) break;
      commitActive(&next);
      if (!store.remove(enroll::kKeyStaged)) Serial.println("pair: stale stage cleanup failed");
      activeAck = config.generation;
      return;
    }
    case enroll::Plan::AckActive:
      if (!store.markInstalled()) break;
      activeAck = config.generation;
      return;
    default:
      Serial.printf("pair: config rejected (%s)\n", enroll::rejectName(decision.reject));
      return;
  }
  store.writable = false;
  Serial.println("pair: storage fault, enrollment disabled until reboot");
}
