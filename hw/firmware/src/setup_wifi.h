#pragma once

#include <WiFi.h>
#include "../lib/provision/provision.h"

// Owned by the setup web loop. A previous connection must never authorize a retry.
class SetupWifi {
 public:
  void invalidate() { state = provision::WifiTest::Idle; }

  void start(const provision::Config& cfg) {
    // Wait for the old link to drop even on a same-SSID retry. Keep the AP running.
    const auto mode = WiFi.getMode();
    if (!(mode & WIFI_AP) || ((mode & WIFI_STA) && !WiFi.disconnect(false, false, 500))) {
      state = provision::WifiTest::Fail;
      return;
    }
    strcpy(ssid, cfg.ssid);
    started = millis();
    state = provision::WifiTest::Testing;
    WiFi.begin(cfg.ssid, cfg.wpass);
  }

  bool connected() {
    using provision::WifiTest;
    if (state != WifiTest::Testing && state != WifiTest::Ok) return false;
    const bool live = WiFi.isConnected() && WiFi.SSID() == ssid;
    state = provision::pollWifi(state, millis() - started, live);
    return state == WifiTest::Ok;
  }

  String statusJson() {
    using provision::WifiTest;
    const bool live = connected();
    JsonDocument doc;
    doc["wifi"] = live ? "ok" : state == WifiTest::Testing ? "testing" :
                  state == WifiTest::Fail ? "fail" : "idle";
    doc["ip"] = live ? WiFi.localIP().toString() : String("");
    String body;
    serializeJson(doc, body);
    return body;
  }

 private:
  provision::WifiTest state = provision::WifiTest::Idle;
  uint32_t started = 0;
  char ssid[provision::kSsidMax + 1] = {};
};
