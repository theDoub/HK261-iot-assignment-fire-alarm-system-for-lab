#include "provision.h"

#include <esp_mac.h>
#include <nvs.h>

#include <string.h>

namespace {

constexpr char kNamespace[] = "cfg";
constexpr char kKeySsid[] = "ssid";
constexpr char kKeyWpass[] = "wpass";
constexpr char kKeyHost[] = "host";
constexpr char kKeyUser[] = "user";
constexpr char kKeyMpass[] = "mpass";
constexpr char kKeyForce[] = "force";

constexpr bool sameString(const char* left, const char* right) {
  return *left == *right && (*left == '\0' || sameString(left + 1, right + 1));
}
static_assert(sameString(MQTT_USERNAME, "node2"),
              "the production broker login must use user node2 (MQTT_USERNAME)");

provision::Config activeConfig;
bool setupMode = false;

void copySnprintf(char* dst, size_t cap, const char* src) { snprintf(dst, cap, "%s", src); }

provision::Config defaultConfig() {
  provision::Config cfg;
  copySnprintf(cfg.ssid, sizeof cfg.ssid, WIFI_SSID);
  copySnprintf(cfg.wpass, sizeof cfg.wpass, WIFI_PASSWORD);
  copySnprintf(cfg.host, sizeof cfg.host, MQTT_HOST_DEFAULT);
  copySnprintf(cfg.user, sizeof cfg.user, MQTT_USERNAME);
  copySnprintf(cfg.mpass, sizeof cfg.mpass, MQTT_PASSWORD);
  return cfg;
}

// Reads one string key into buf; false when missing or it does not fit.
bool readStr(nvs_handle_t handle, const char* key, char* buf, size_t cap) {
  size_t len = 0;
  if (nvs_get_str(handle, key, nullptr, &len) != ESP_OK || len > cap) return false;
  return nvs_get_str(handle, key, buf, &len) == ESP_OK;
}

bool readForce(nvs_handle_t handle) {
  uint8_t value = 0;
  return nvs_get_u8(handle, kKeyForce, &value) == ESP_OK && value != 0;
}

bool loadNvsConfig(nvs_handle_t handle, provision::Config& out) {
  provision::Config cfg;
  if (!readStr(handle, kKeySsid, cfg.ssid, sizeof cfg.ssid)) return false;
  if (!readStr(handle, kKeyWpass, cfg.wpass, sizeof cfg.wpass)) return false;
  if (!readStr(handle, kKeyHost, cfg.host, sizeof cfg.host)) return false;
  if (!readStr(handle, kKeyUser, cfg.user, sizeof cfg.user)) return false;
  if (!readStr(handle, kKeyMpass, cfg.mpass, sizeof cfg.mpass)) return false;
  if (!provision::valid(cfg)) return false;
  out = cfg;
  return true;
}

bool sameConfig(const provision::Config& a, const provision::Config& b) {
  return strcmp(a.ssid, b.ssid) == 0 && strcmp(a.wpass, b.wpass) == 0 &&
         strcmp(a.host, b.host) == 0 && strcmp(a.user, b.user) == 0 &&
         strcmp(a.mpass, b.mpass) == 0;
}

}  // namespace

void provisionBegin() {
  bool force = false;
  bool haveNvs = false;
  provision::Config nvsConfig;
  nvs_handle_t handle;
  if (nvs_open(kNamespace, NVS_READWRITE, &handle) == ESP_OK) {
    force = readForce(handle);
    haveNvs = loadNvsConfig(handle, nvsConfig);
    nvs_close(handle);
  }
  const provision::Config defaults = defaultConfig();
  setupMode = provision::needsSetup(force, haveNvs, provision::valid(defaults));
  activeConfig = haveNvs ? nvsConfig : defaults;
}

const provision::Config& provisionConfig() { return activeConfig; }

bool provisionIsSetupMode() { return setupMode; }

bool provisionSaveConfig(const provision::Config& cfg) {
  // A reset during any write or test must return to setup, even on first boot.
  if (!provision::valid(cfg) || !provisionSetForce(true)) return false;
  nvs_handle_t handle;
  if (nvs_open(kNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
  bool ok = nvs_set_str(handle, kKeySsid, cfg.ssid) == ESP_OK &&
            nvs_set_str(handle, kKeyWpass, cfg.wpass) == ESP_OK &&
            nvs_set_str(handle, kKeyHost, cfg.host) == ESP_OK &&
            nvs_set_str(handle, kKeyUser, cfg.user) == ESP_OK &&
            nvs_set_str(handle, kKeyMpass, cfg.mpass) == ESP_OK &&
            nvs_commit(handle) == ESP_OK;
  if (ok) {
    provision::Config check;
    ok = loadNvsConfig(handle, check) && sameConfig(check, cfg);
  }
  nvs_close(handle);
  return ok;
}

bool provisionSetForce(bool force) {
  nvs_handle_t handle;
  if (nvs_open(kNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
  const uint8_t want = force ? 1 : 0;
  bool ok = nvs_set_u8(handle, kKeyForce, want) == ESP_OK && nvs_commit(handle) == ESP_OK;
  if (ok) {
    uint8_t got = 0;
    ok = nvs_get_u8(handle, kKeyForce, &got) == ESP_OK && got == want;
  }
  nvs_close(handle);
  return ok;
}

String provisionApSsid() {
  uint8_t mac[6] = {};
  if (esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP) != ESP_OK &&
      esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) {
    memset(mac, 0, sizeof mac);
  }
  char suffix[7];
  provision::apSuffix(mac, suffix);
  char buf[32];
  snprintf(buf, sizeof buf, "FireAlarm-Node2-%s", suffix);
  return String(buf);
}
