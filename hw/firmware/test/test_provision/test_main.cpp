// Native tests for the provisioning config: validation rules, JSON errors and roundtrip.

// src/provision.h shadows lib/provision/provision.h on the include path; test the pure library.
#include "../../lib/provision/provision.h"
#include "../../lib/provision/serial_line.h"

#include <string.h>

#include <string>
#include <utility>

#include <unity.h>

namespace {

const char* kValidJson =
    "{\"ssid\":\"LabHotspot\",\"wpass\":\"secret-pass\",\"host\":\"192.168.1.10\","
    "\"user\":\"node2\",\"mpass\":\"broker-pass\"}";

std::string jsonWith(const char* ssid, const char* wpass, const char* host, const char* user,
                     const char* mpass) {
  std::string s = "{\"ssid\":\"";
  s += ssid;
  s += "\",\"wpass\":\"";
  s += wpass;
  s += "\",\"host\":\"";
  s += host;
  s += "\",\"user\":\"";
  s += user;
  s += "\",\"mpass\":\"";
  s += mpass;
  s += "\"}";
  return s;
}

std::string repeat(char c, size_t n) { return std::string(n, c); }

bool parse(const std::string& json, provision::Config& out, std::string& err) {
  char errBuf[64] = {};
  const bool ok = provision::fromJson(json.c_str(), json.size(), out, errBuf, sizeof errBuf);
  err = errBuf;
  return ok;
}

bool parseRejected(const std::string& json) {
  provision::Config out;
  std::string err;
  return !parse(json, out, err) && !err.empty();
}

void test_valid_parse_fills_all_fields() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(parse(kValidJson, cfg, err));
  TEST_ASSERT_EQUAL_STRING("LabHotspot", cfg.ssid);
  TEST_ASSERT_EQUAL_STRING("secret-pass", cfg.wpass);
  TEST_ASSERT_EQUAL_STRING("192.168.1.10", cfg.host);
  TEST_ASSERT_EQUAL_STRING("node2", cfg.user);
  TEST_ASSERT_EQUAL_STRING("broker-pass", cfg.mpass);
  TEST_ASSERT_TRUE(provision::valid(cfg));
}

void test_missing_each_field_rejected() {
  const char* fields[] = {"ssid", "wpass", "host", "user", "mpass"};
  const char* pairs[][2] = {
      {"\"ssid\":\"LabHotspot\",", ""},
      {"\"wpass\":\"secret-pass\",", ""},
      {"\"host\":\"192.168.1.10\",", ""},
      {"\"user\":\"node2\",", ""},
      {"\"mpass\":\"broker-pass\"", ""},
  };
  std::string base = kValidJson;
  for (size_t i = 0; i < 5; i++) {
    std::string json = base;
    const size_t pos = json.find(pairs[i][0]);
    TEST_ASSERT_TRUE(pos != std::string::npos);
    json.erase(pos, strlen(pairs[i][0]));
    // Remove a dangling comma before the closing brace if the last field went missing.
    if (json.find(",}") != std::string::npos) json.erase(json.find(",}"), 1);
    provision::Config cfg;
    std::string err;
    TEST_ASSERT_FALSE_MESSAGE(parse(json, cfg, err), fields[i]);
    TEST_ASSERT_FALSE(err.empty());
  }
}

void test_malformed_and_non_object_json_rejected() {
  TEST_ASSERT_TRUE(parseRejected("not json"));
  TEST_ASSERT_TRUE(parseRejected("{\"ssid\":"));
  TEST_ASSERT_TRUE(parseRejected("[]"));
  TEST_ASSERT_TRUE(parseRejected(""));
}

void test_wrong_field_type_rejected() {
  TEST_ASSERT_TRUE(parseRejected(
      "{\"ssid\":123,\"wpass\":\"secret-pass\",\"host\":\"192.168.1.10\","
      "\"user\":\"node2\",\"mpass\":\"broker-pass\"}"));
  TEST_ASSERT_TRUE(parseRejected(
      "{\"ssid\":\"LabHotspot\",\"wpass\":\"secret-pass\",\"host\":\"192.168.1.10\","
      "\"user\":\"node2\",\"mpass\":null}"));
}

void test_ssid_limits() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(parse(jsonWith("A", "secret-pass", "192.168.1.10", "node2", "pw"), cfg, err));
  TEST_ASSERT_TRUE(parse(jsonWith(repeat('A', 32).c_str(), "secret-pass", "192.168.1.10", "node2",
                                   "pw"),
                          cfg, err));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("", "secret-pass", "192.168.1.10", "node2", "pw")));
  TEST_ASSERT_TRUE(parseRejected(jsonWith(repeat('A', 33).c_str(), "secret-pass", "192.168.1.10",
                                           "node2", "pw")));
}

void test_wifi_password_limits() {
  provision::Config cfg;
  std::string err;
  // Empty password is allowed (open Wi-Fi).
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", "", "192.168.1.10", "node2", "pw"), cfg, err));
  TEST_ASSERT_EQUAL_STRING("", cfg.wpass);
  TEST_ASSERT_TRUE(provision::valid(cfg));
  // 1-7 rejected, 8 and 63 accepted, 64 rejected.
  for (size_t n = 1; n < 8; n++) {
    TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", repeat('p', n).c_str(),
                                            "192.168.1.10", "node2", "pw")));
  }
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", repeat('p', 8).c_str(), "192.168.1.10", "node2",
                                   "pw"),
                          cfg, err));
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", repeat('p', 63).c_str(), "192.168.1.10", "node2",
                                   "pw"),
                          cfg, err));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", repeat('p', 64).c_str(), "192.168.1.10",
                                           "node2", "pw")));
}

void test_host_limits_and_whitespace() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(
      parse(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "node2", "pw"), cfg, err));
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", "secret-pass", repeat('h', 63).c_str(), "node2",
                                   "pw"),
                          cfg, err));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", "secret-pass", "", "node2", "pw")));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", "secret-pass", repeat('h', 64).c_str(),
                                           "node2", "pw")));
  TEST_ASSERT_TRUE(parseRejected(
      jsonWith("LabHotspot", "secret-pass", "192.168.1.10 x", "node2", "pw")));
  TEST_ASSERT_TRUE(parseRejected(
      jsonWith("LabHotspot", "secret-pass", "bad\thost", "node2", "pw")));
}

void test_user_limits() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(
      parse(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "u", "pw"), cfg, err));
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", "secret-pass", "192.168.1.10",
                                   repeat('u', 32).c_str(), "pw"),
                          cfg, err));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "", "pw")));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", "secret-pass", "192.168.1.10",
                                           repeat('u', 33).c_str(), "pw")));
}

void test_mqtt_password_limits() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(
      parse(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "node2", "p"), cfg, err));
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "node2",
                                   repeat('m', 64).c_str()),
                          cfg, err));
  TEST_ASSERT_TRUE(
      parseRejected(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "node2", "")));
  TEST_ASSERT_TRUE(parseRejected(jsonWith("LabHotspot", "secret-pass", "192.168.1.10", "node2",
                                           repeat('m', 65).c_str())));
}

void test_valid_rejects_invalid_struct_fields() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(parse(kValidJson, cfg, err));
  provision::Config empty;
  TEST_ASSERT_FALSE(provision::valid(empty));
  provision::Config bad = cfg;
  bad.ssid[0] = '\0';
  TEST_ASSERT_FALSE(provision::valid(bad));
  bad = cfg;
  bad.wpass[0] = 'x';
  bad.wpass[1] = '\0';
  TEST_ASSERT_FALSE(provision::valid(bad));  // 1-char wpass
  bad = cfg;
  strcpy(bad.host, "has space");
  TEST_ASSERT_FALSE(provision::valid(bad));
}

void test_json_roundtrip() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(parse(kValidJson, cfg, err));
  char buf[512];
  const size_t len = provision::toJson(cfg, buf, sizeof buf);
  TEST_ASSERT_GREATER_THAN(0, len);
  provision::Config again;
  TEST_ASSERT_TRUE(parse(std::string(buf, len), again, err));
  TEST_ASSERT_EQUAL_STRING(cfg.ssid, again.ssid);
  TEST_ASSERT_EQUAL_STRING(cfg.wpass, again.wpass);
  TEST_ASSERT_EQUAL_STRING(cfg.host, again.host);
  TEST_ASSERT_EQUAL_STRING(cfg.user, again.user);
  TEST_ASSERT_EQUAL_STRING(cfg.mpass, again.mpass);
}

void test_roundtrip_preserves_empty_wpass() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(parse(jsonWith("LabHotspot", "", "192.168.1.10", "node2", "pw"), cfg, err));
  char buf[512];
  const size_t len = provision::toJson(cfg, buf, sizeof buf);
  TEST_ASSERT_GREATER_THAN(0, len);
  provision::Config again;
  TEST_ASSERT_TRUE(parse(std::string(buf, len), again, err));
  TEST_ASSERT_EQUAL_STRING("", again.wpass);
  TEST_ASSERT_TRUE(provision::valid(again));
}

void test_to_json_rejects_short_buffer() {
  provision::Config cfg;
  std::string err;
  TEST_ASSERT_TRUE(parse(kValidJson, cfg, err));
  char small[8];
  TEST_ASSERT_EQUAL_UINT32(0, provision::toJson(cfg, small, sizeof small));
  TEST_ASSERT_EQUAL_STRING("", small);
}

void test_ap_suffix_formats_last_three_bytes() {
  const uint8_t mac[6] = {0x11, 0x22, 0x33, 0xa1, 0xb2, 0xc3};
  char out[7] = {};
  provision::apSuffix(mac, out);
  TEST_ASSERT_EQUAL_STRING("a1b2c3", out);
  const uint8_t zeros[6] = {0, 0, 0, 0x00, 0x0a, 0xff};
  provision::apSuffix(zeros, out);
  TEST_ASSERT_EQUAL_STRING("000aff", out);
  const uint8_t empty[6] = {};
  provision::apSuffix(empty, out);
  TEST_ASSERT_EQUAL_STRING("000000", out);
}

void test_setup_status_json_exact() {
  char buf[128];
  size_t len = provision::setupStatusJson("testing", "", "node2", "a1b2c3", buf, sizeof buf);
  TEST_ASSERT_EQUAL_STRING("{\"wifi\":\"testing\",\"ip\":\"\",\"role\":\"node2\",\"id\":\"a1b2c3\"}", buf);
  TEST_ASSERT_EQUAL_UINT32(strlen(buf), len);
  len = provision::setupStatusJson("ok", "192.168.8.2", "node1", "0a0b0c", buf, sizeof buf);
  TEST_ASSERT_EQUAL_STRING(
      "{\"wifi\":\"ok\",\"ip\":\"192.168.8.2\",\"role\":\"node1\",\"id\":\"0a0b0c\"}", buf);
  TEST_ASSERT_EQUAL_UINT32(strlen(buf), len);
}

void test_setup_status_json_rejects_short_buffer() {
  char small[16];
  TEST_ASSERT_EQUAL_UINT32(
      0, provision::setupStatusJson("testing", "", "node2", "a1b2c3", small, sizeof small));
  TEST_ASSERT_EQUAL_STRING("", small);
}

void feedLine(provision::SerialLine& line, const std::string& input) {
  for (char byte : input) TEST_ASSERT_FALSE(line.push(byte));
  TEST_ASSERT_TRUE(line.push('\n'));
}

void test_serial_query_and_settings_in_one_read() {
  using provision::SerialCommand;
  provision::SerialLine line;
  provision::Config cfg;
  char reason[64];
  char reply[96];
  const std::string batch = std::string("FireProvision\r\nFireProvision ") + kValidJson + "\n";
  size_t received = 0;
  for (char byte : batch) {
    if (!line.push(byte)) continue;
    if (received++ == 0) {
      TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                       SerialCommand::Query);
      provision::serialReply("node2", reply, sizeof reply);
      TEST_ASSERT_EQUAL_STRING("{\"FireProvision\":\"node2\"}", reply);
    } else {
      TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                       SerialCommand::Settings);
      TEST_ASSERT_EQUAL_STRING("LabHotspot", cfg.ssid);
      provision::serialReply("ok", reply, sizeof reply);
      TEST_ASSERT_EQUAL_STRING("{\"FireProvision\":\"ok\"}", reply);
    }
    line.wipe();
    TEST_ASSERT_EQUAL_UINT32(0, line.size());
    TEST_ASSERT_EQUAL_STRING("", line.data());
  }
  TEST_ASSERT_EQUAL_UINT32(2, received);
}

void test_serial_discards_overlong_line_and_recovers() {
  using provision::SerialCommand;
  provision::SerialLine line;
  provision::Config cfg;
  char reason[64];
  std::string limit = std::string("FireProvision ") + kValidJson;
  limit.resize(provision::SerialLine::kLimit, ' ');
  feedLine(line, limit);
  TEST_ASSERT_EQUAL_UINT32(800, line.size());
  TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                   SerialCommand::Settings);
  line.wipe();
  for (char byte : limit + " \n") TEST_ASSERT_FALSE(line.push(byte));
  TEST_ASSERT_EQUAL_UINT32(0, line.size());
  feedLine(line, "FireProvision");
  TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                   SerialCommand::Query);
}

void test_serial_ignores_unrelated_lines() {
  provision::SerialLine line;
  provision::Config cfg;
  char reason[64];
  for (const char* text : {"", "status", "FireProvisionExtra"}) {
    feedLine(line, text);
    TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                     provision::SerialCommand::Unrelated);
    line.wipe();
  }
}

void test_serial_decodes_unicode_escapes() {
  provision::SerialLine line;
  provision::Config cfg;
  char reason[64];
  feedLine(line, "FireProvision " + jsonWith("Lab\\u00e9", "", "broker", "node2", "test"));
  TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                   provision::SerialCommand::Settings);
  TEST_ASSERT_EQUAL_STRING("Lab\xc3\xa9", cfg.ssid);
}

void test_serial_errors_reply_with_only_fixed_reasons() {
  provision::SerialLine line;
  provision::Config cfg;
  char reason[64];
  char reply[96];
  const std::pair<std::string, const char*> cases[] = {
      {"", "invalid JSON"},
      {"?", "invalid JSON"},
      {"bad-value-marker", "invalid JSON"},
      {"{}", "missing ssid"},
      {"{\"ssid\":\"x\"}", "missing wpass"},
      {"{\"ssid\":\"x\",\"wpass\":\"\"}", "missing host"},
      {"{\"ssid\":\"x\",\"wpass\":\"\",\"host\":\"x\"}", "missing user"},
      {"{\"ssid\":\"x\",\"wpass\":\"\",\"host\":\"x\",\"user\":\"x\"}", "missing mpass"},
      {jsonWith("", "", "broker", "node2", "test"), "ssid must be 1-32 chars"},
      {jsonWith("Lab", "short", "broker", "node2", "test"),
       "wifi password must be empty or 8-63 chars"},
      {jsonWith("Lab", "", "", "node2", "test"), "host must be 1-63 chars"},
      {jsonWith("Lab", "", "some host", "node2", "test"), "host must not contain whitespace"},
      {jsonWith("Lab", "", "broker", "", "test"), "username must be 1-32 chars"},
      {jsonWith("Lab", "", "broker", "node2", ""), "mqtt password must be 1-64 chars"},
  };
  for (const auto& item : cases) {
    feedLine(line, "FireProvision " + item.first);
    TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                     provision::SerialCommand::Invalid);
    provision::serialReply(reason, reply, sizeof reply);
    const std::string expected = std::string("{\"FireProvision\":\"") + item.second + "\"}";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), reply);
    line.wipe();
  }

  const char* fields[] = {"ssid", "wpass", "host", "user", "mpass"};
  for (const char* field : fields) {
    std::string json = kValidJson;
    const size_t start = json.find(':', json.find(field)) + 1;
    json.replace(start, json.find('"', start + 1) - start + 1, "7");
    feedLine(line, "FireProvision " + json);
    TEST_ASSERT_TRUE(provision::parseSerialCommand(line, cfg, reason, sizeof reason) ==
                     provision::SerialCommand::Invalid);
    provision::serialReply(reason, reply, sizeof reply);
    const std::string expected = std::string("{\"FireProvision\":\"invalid ") + field + "\"}";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), reply);
    line.wipe();
  }
}

}  // namespace

void test_failed_test_reboot_stays_in_setup_until_activation() {
  TEST_ASSERT_TRUE(provision::needsSetup(false, false, false));
  TEST_ASSERT_TRUE(provision::needsSetup(true, true, false));
  TEST_ASSERT_TRUE(provision::needsSetup(true, false, true));
  TEST_ASSERT_FALSE(provision::needsSetup(false, true, false));
  TEST_ASSERT_FALSE(provision::needsSetup(false, false, true));
}

void test_retry_requires_new_live_link() {
  using provision::WifiTest;
  using provision::pollWifi;
  auto state = pollWifi(WifiTest::Testing, 1200, true);
  TEST_ASSERT_TRUE(state == WifiTest::Ok);
  TEST_ASSERT_TRUE(pollWifi(state, 25000, true) == WifiTest::Ok);
  TEST_ASSERT_TRUE(pollWifi(state, 25000, false) == WifiTest::Fail);
  TEST_ASSERT_TRUE(pollWifi(WifiTest::Idle, 0, true) == WifiTest::Idle);
  state = pollWifi(WifiTest::Testing, 19999, false);
  TEST_ASSERT_TRUE(state == WifiTest::Testing);
  state = pollWifi(state, 20000, false);
  TEST_ASSERT_TRUE(state == WifiTest::Fail);
  TEST_ASSERT_TRUE(pollWifi(state, 20001, true) == WifiTest::Fail);
}

void setUp() {}
void tearDown() {}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_failed_test_reboot_stays_in_setup_until_activation);
  RUN_TEST(test_retry_requires_new_live_link);
  RUN_TEST(test_valid_parse_fills_all_fields);
  RUN_TEST(test_missing_each_field_rejected);
  RUN_TEST(test_malformed_and_non_object_json_rejected);
  RUN_TEST(test_wrong_field_type_rejected);
  RUN_TEST(test_ssid_limits);
  RUN_TEST(test_wifi_password_limits);
  RUN_TEST(test_host_limits_and_whitespace);
  RUN_TEST(test_user_limits);
  RUN_TEST(test_mqtt_password_limits);
  RUN_TEST(test_valid_rejects_invalid_struct_fields);
  RUN_TEST(test_json_roundtrip);
  RUN_TEST(test_roundtrip_preserves_empty_wpass);
  RUN_TEST(test_to_json_rejects_short_buffer);
  RUN_TEST(test_ap_suffix_formats_last_three_bytes);
  RUN_TEST(test_setup_status_json_exact);
  RUN_TEST(test_setup_status_json_rejects_short_buffer);
  RUN_TEST(test_serial_query_and_settings_in_one_read);
  RUN_TEST(test_serial_discards_overlong_line_and_recovers);
  RUN_TEST(test_serial_ignores_unrelated_lines);
  RUN_TEST(test_serial_decodes_unicode_escapes);
  RUN_TEST(test_serial_errors_reply_with_only_fixed_reasons);
  return UNITY_END();
}
