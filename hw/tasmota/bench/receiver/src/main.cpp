// Isolated bench receiver for the v1 ESP-NOW frame: registers one encrypted peer, follows the AP's
// channel, hands frames from the radio callback to the loop through a bounded ring, and prints one
// sanitized record per accepted frame plus periodic counters. It drives no output and speaks no MQTT.

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include <atomic>
#include <cstdio>
#include <cstring>

#include <frame_v1.h>
#include <peer_session.h>
#include <records.h>

#if __has_include("secrets.h")
#include "secrets.h"
#endif

#ifndef RX_PEER_MAC
// Placeholders only: the radio stays unconfigured until the operator supplies real material.
#define RX_PEER_MAC {0x00, 0x00, 0x00, 0x00, 0x00, 0x00}
#define RX_PMK {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}
#define RX_LMK {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}
#define RX_FALLBACK_CHANNEL 6
#define RX_WIFI_SSID ""
#define RX_WIFI_PASS ""
#endif

namespace {

// Unsized arrays plus these checks make a short or long initializer a compile error instead of a
// silently zero-padded MAC or key.
static constexpr uint8_t kPeerMac[] = RX_PEER_MAC;
static_assert(sizeof kPeerMac == 6, "RX_PEER_MAC must list exactly 6 station MAC bytes");
static constexpr uint8_t kPmk[] = RX_PMK;
static_assert(sizeof kPmk == 16, "RX_PMK must list exactly 16 bytes");
static constexpr uint8_t kLmk[] = RX_LMK;
static_assert(sizeof kLmk == 16, "RX_LMK must list exactly 16 bytes");
static constexpr uint8_t kFallbackChannel = RX_FALLBACK_CHANNEL;
static_assert(kFallbackChannel >= 1 && kFallbackChannel <= 13,
              "RX_FALLBACK_CHANNEL must be 1-13");
static constexpr char kSsid[] = RX_WIFI_SSID;
static_assert(sizeof kSsid <= 33, "RX_WIFI_SSID must be at most 32 characters");
static constexpr char kPass[] = RX_WIFI_PASS;
static_assert(sizeof kPass <= 65, "RX_WIFI_PASS must be at most 64 characters");

constexpr size_t kRecordCap = 512;  // fits one full stats line
constexpr size_t kRingSlots = 4;    // the callback never waits for the loop
constexpr uint32_t kStatsPeriodMs = 5000;
constexpr uint32_t kFallbackDwellMs = 3000;  // real listening on the fallback channel
constexpr uint32_t kAssocFirstMs = 5000;     // one bounded association attempt
constexpr uint32_t kAssocMaxMs = 30000;
constexpr uint32_t kRadioFirstRetryMs = 1000;
constexpr uint32_t kRadioMaxRetryMs = 30000;

// Fails closed: anything the bench record did not fill in exactly leaves the radio unregistered.
bool isConfigured() {
  return rx::keysUsable(kPeerMac, sizeof kPeerMac, kPmk, sizeof kPmk, kLmk, sizeof kLmk);
}

// Callback-to-loop handoff. The radio task only writes a slot with its own arrival time and advances
// the head; the loop only drains from the tail, so neither blocks the other and a full ring drops
// the newest frame.
struct Slot {
  uint32_t arrivalMs;
  uint16_t len;
  char data[rx::kMaxFrameBytes];
};

Slot sSlots[kRingSlots];
uint8_t sStationMac[6] = {};             // this station, written once in setup()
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

void emit(const char* line) { Serial.println(line); }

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
  if (std::memcmp(info->src_addr, kPeerMac, sizeof kPeerMac) != 0) {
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
bool forceFallbackChannel() {
  if (esp_wifi_set_channel(kFallbackChannel, WIFI_SECOND_CHAN_NONE) == ESP_OK) return true;
  ++sChannelFails;
  return false;
}

void enterDwell(uint32_t now) {
  WiFi.disconnect(false, false);
  forceFallbackChannel();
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
      WiFi.begin(kSsid, kPass, kFallbackChannel);
      emitLink(now, linkName());
      return;
  }
}

// A station restart drops the ESP-NOW registration, so the peer is re-added with its key after every
// init, and a lost registration is rebuilt here. The peer follows the station channel.
void ensureRadio(uint32_t now) {
  if (!isConfigured()) return;
  if (esp_now_is_peer_exist(kPeerMac)) {
    if (sRadio != Radio::Up) {
      sRadio = Radio::Up;
      sRadioRetryMs = kRadioFirstRetryMs;
      ++sRadioStarts;
      emitRadio("up", nullptr);
    }
    return;
  }
  sPeerReady.store(false, std::memory_order_release);
  if (sRadio == Radio::Up) {  // registration was lost with a radio restart
    sRadio = Radio::Down;
    sNextRadioTry = now;
    emitRadio("lost", nullptr);
  }
  if ((int32_t)(now - sNextRadioTry) < 0) return;
  esp_now_deinit();
  esp_err_t err = esp_now_init();
  if (err == ESP_OK) err = esp_now_set_pmk(kPmk);
  if (err == ESP_OK) err = esp_now_register_recv_cb(onRecv);
  esp_now_peer_info_t peer{};
  std::memcpy(peer.peer_addr, kPeerMac, sizeof kPeerMac);
  std::memcpy(peer.lmk, kLmk, sizeof kLmk);
  peer.channel = 0;  // follow the station channel, so an AP channel change needs no re-add
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = true;
  if (err == ESP_OK) err = esp_now_add_peer(&peer);
  if (err == ESP_OK || err == ESP_ERR_ESPNOW_EXIST) {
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

}  // namespace

void setup() {
  Serial.begin(115200);

  const bool configured = isConfigured();
  char line[176];
  snprintf(line, sizeof line,
           "{\"ev\":\"boot\",\"at\":%lu,\"fw\":\"bench-receiver\",\"config\":\"%s\",\"fallbackCh\":%u}",
           (unsigned long)millis(), configured ? "ok" : "invalid", (unsigned)kFallbackChannel);
  emit(line);

  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  esp_wifi_set_ps(WIFI_PS_NONE);  // a sleeping station misses peer frames
  WiFi.macAddress(sStationMac);

  enterDwell(millis());  // disconnected and listening on the fallback channel before any attempt
  emitLink(millis(), linkName());

  sRadio = configured ? Radio::Down : Radio::Unconfigured;
  sRadioRetryMs = kRadioFirstRetryMs;
  sNextRadioTry = millis();
  sStatsAt = millis();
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
