#pragma once

// Included by Xdrv98 after Tasmota's web and settings implementations.
#include "../firmware/src/setup_page.h"
#include "../firmware/src/setup_wifi.h"

namespace fire_setup {
static TasmotaWebServer *portal;
static SetupWifi test;
static provision::Config candidate;

inline bool setForce(bool force) {
  nvs_handle_t handle;
  if (nvs_open("fire_setup", NVS_READWRITE, &handle) != ESP_OK) return false;
  uint8_t actual;
  bool ok = nvs_set_u8(handle, "force", force) == ESP_OK && nvs_commit(handle) == ESP_OK &&
            nvs_get_u8(handle, "force", &actual) == ESP_OK && actual == force;
  nvs_close(handle);
  return ok;
}

inline bool forced() {
  nvs_handle_t handle;
  if (nvs_open("fire_setup", NVS_READONLY, &handle) != ESP_OK) return false;
  uint8_t value = 0;
  nvs_get_u8(handle, "force", &value);
  nvs_close(handle);
  return value != 0;
}

inline void error(int code, const char *message) {
  JsonDocument doc;
  doc["error"] = message;
  String body;
  serializeJson(doc, body);
  portal->send(code, "application/json", body);
}

inline void configure() {
  test.invalidate();
  String body = portal->arg("plain");
  if (body.length() > 512) return error(413, "payload too large");
  char reason[64];
  if (!provision::fromJson(body.c_str(), body.length(), candidate, reason, sizeof reason)) {
    return error(400, reason);
  }
  portal->send(200, "application/json", "{\"saved\":true}");
  test.start(candidate);
}

inline const char* apply(const provision::Config& cfg) {
  // Tasmota periodically saves its text pool. Persist setup mode before touching it.
  if (!setForce(true)) return "cannot persist setup mode";
  if (!SettingsUpdateText(SET_MQTT_HOST, cfg.host) ||
      !SettingsUpdateText(SET_MQTT_USER, cfg.user) ||
      !SettingsUpdateText(SET_MQTT_PWD, cfg.mpass) ||
      !SettingsUpdateText(SET_MQTT_TOPIC, "lab_node1") ||
      !SettingsUpdateText(SET_MQTT_CLIENT, "lab_node1") ||
      !SettingsUpdateText(SET_APBSSID1, "") ||
      !SettingsUpdateText(SET_STAPWD1, cfg.wpass) ||
      !SettingsUpdateText(SET_STASSID1, cfg.ssid)) {
    return "cannot save settings";
  }
  Settings->sta_active = 0;
  Settings->wifi_channel = 0;
  Settings->sta_config = WIFI_RETRY;
  Settings->flag4.network_wifi = true;
  Settings->flag.mqtt_enabled = true;
  Settings->mqtt_port = 8883;
  Settings->tele_period = 10;
  SettingsSave(0);
  if (!setForce(false)) return "cannot activate production";
  return nullptr;
}

inline void activate() {
  if (!test.connected()) return error(409, "Wi-Fi test not connected");
  if (const char* reason = apply(candidate)) return error(500, reason);
  portal->send(200, "application/json", "{\"rebooting\":true}");
  delay(300);
  ESP.restart();
}

inline void provisionCommand() {
  const bool fromConsole = fireProvisionConsole;
  fireProvisionConsole = false;
  if (!fromConsole) return ResponseCmndChar("refused");
  if (!XdrvMailbox.data_len) return ResponseCmndChar("node1");

  provision::Config cfg;
  char reason[64];
  if (!provision::fromJson(XdrvMailbox.data, XdrvMailbox.data_len, cfg, reason, sizeof reason)) {
    return ResponseCmndChar(reason);
  }
  if (const char* failure = apply(cfg)) return ResponseCmndChar(failure);
  ResponseCmndChar("ok");
  TasmotaGlobal.restart_flag = 2;
}

inline bool command() {
  static const char names[] PROGMEM = "|FireProvision";
  static void (*const handlers[])() = {provisionCommand};
  return DecodeCommand(names, handlers);
}

inline bool begin() {
  if (!forced() && (*SettingsText(SET_STASSID1) || *SettingsText(SET_STASSID2))) return false;
  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_AP);
  uint8_t mac[6];
  esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
  char suffix[7];
  provision::apSuffix(mac, suffix);
  char ssid[32];
  snprintf(ssid, sizeof ssid, "FireAlarm-Node1-%s", suffix);
  if (!WiFi.softAP(ssid, nullptr, 1, 0, 4)) {
    AddLog(LOG_LEVEL_ERROR, PSTR("FIR: setup AP failed; retrying"));
    return true;
  }
  portal = new TasmotaWebServer(80);
  const char *keys[] = {"Content-Type"};
  portal->collectHeaders(keys, 1);
  portal->onNotFound([]() {
    if (portal->client().localIP() != WiFi.softAPIP()) return error(404, "not found");
    const String path = portal->uri();
    if (portal->method() == HTTP_GET) {
      if (path == "/") return portal->send_P(200, "text/html", SETUP_PAGE_HTML);
      if (path == "/api/setup-status") return portal->send(200, "application/json", test.statusJson());
    } else if (portal->method() == HTTP_POST) {
      if (portal->header("Content-Type") != "application/json") return error(415, "expected JSON");
      if (path == "/api/config") return configure();
      if (path == "/api/production") return activate();
    }
    error(404, "not found");
  });
  portal->begin();
  return true;
}

inline void reconfigure() {
  if (!HttpCheckPriviledgedAccess()) return;
  if (!setForce(true)) return Webserver->send(500, "text/plain", "Cannot save setup mode");
  Webserver->send(200, "text/plain", "Rebooting. Join FireAlarm-Node1-xxxxxx and open http://192.168.4.1");
  TasmotaGlobal.restart_flag = 2;
}

inline bool handle(uint32_t function) {
  if (fireSetupActive) {
    if (!portal && function == FUNC_EVERY_SECOND && !TasmotaGlobal.restart_flag) {
      begin();
    }
    if (function == FUNC_LOOP && portal) {
      test.connected();
      portal->handleClient();
    }
    return true;
  }
  if (function == FUNC_WEB_ADD_HANDLER) {
    WebServer_on(PSTR("/fire-setup"), reconfigure, HTTP_POST);
  } else if (function == FUNC_WEB_ADD_MAIN_BUTTON && Web.state == HTTP_ADMIN) {
    WSContentSend_P(PSTR("<form action='/fire-setup' method='post' onsubmit=\"return confirm('Stop sensor reporting and open setup Wi-Fi?')\"><button>Reconfigure (AP mode)</button></form>"));
  }
  return false;
}
}  // namespace fire_setup
