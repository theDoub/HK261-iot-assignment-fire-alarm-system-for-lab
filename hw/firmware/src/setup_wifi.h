#pragma once

#include <WiFi.h>
#include <esp_mac.h>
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
    const char* wifi = live ? "ok" : state == WifiTest::Testing ? "testing" :
                       state == WifiTest::Fail ? "fail" : "idle";
    const String ip = live ? WiFi.localIP().toString() : String("");
    uint8_t mac[6] = {};
    if (esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP) != ESP_OK &&
        esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) {
      memset(mac, 0, sizeof mac);
    }
    char id[7];
    provision::apSuffix(mac, id);
#ifdef USE_FIREALARM_NODE
    const char* role = "node1";
#else
    const char* role = "node2";
#endif
    char buf[128];
    const size_t len = provision::setupStatusJson(wifi, ip.c_str(), role, id, buf, sizeof buf);
    return len ? String(buf) : String();
  }

 private:
  provision::WifiTest state = provision::WifiTest::Idle;
  uint32_t started = 0;
  char ssid[provision::kSsidMax + 1] = {};
};
