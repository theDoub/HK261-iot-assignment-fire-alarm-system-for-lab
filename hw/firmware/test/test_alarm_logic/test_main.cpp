// Native tests for the alarm logic: the command contract and the alarm state table.

#include <alarm_logic.h>
#include <sampling.h>

#include <string.h>

#include <string>

#include <unity.h>

namespace {

constexpr int HIGH = 450;  // above the 400 mV local threshold
constexpr int LOW = 100;
constexpr uint32_t BOOT_MS = 1000;
const AlarmConfig CFG{400, 15000, 3, 32};

struct Rig {
  AlarmLogic logic;
  uint32_t now;

  explicit Rig(uint32_t bootMs = BOOT_MS) : logic(CFG, bootMs), now(bootMs + 1000) {}

  // Feeds n smoke cycles, 5 s apart.
  void cycle(int smokeMv, int n = 1) {
    for (int i = 0; i < n; i++, now += 5000) logic.onSmokeCycle(smokeMv, now);
  }

  bool outputsAre(bool buzzer, bool led) const {
    const Outputs o = logic.outputs();
    return o.buzzer == buzzer && o.led == led;
  }

  std::string ack(const char* payload) {
    applied = logic.handleCommand(payload, strlen(payload), buf, sizeof buf);
    return buf;
  }

  bool applied = false;
  char buf[192];
};

void raiseLocalAlarm(Rig& r) {
  r.cycle(HIGH, 3);
  r.now += 10000;  // past the 15 s gateway timeout
  r.cycle(HIGH);
}

}  // namespace

// --- Boot and the command contract ---

void test_boot_starts_off_and_online() {
  Rig r;
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL_STRING("NORMAL", fireStatusName(r.logic.fireStatus()));
  TEST_ASSERT_FALSE(r.logic.muted());
  TEST_ASSERT_EQUAL(0, r.logic.revision());
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(BOOT_MS));
  r.logic.refreshGateway(BOOT_MS + 15000);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(BOOT_MS + 15000));
  r.logic.refreshGateway(BOOT_MS + 15001);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(BOOT_MS + 15001));
}

void test_status_names() {
  TEST_ASSERT_EQUAL_STRING("FIRE_ALARM", fireStatusName(FireStatus::FireAlarm));
  TEST_ASSERT_EQUAL_STRING("LOCAL_ALARM", fireStatusName(FireStatus::LocalAlarm));
}

void test_set_alarm_applies_both_outputs() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING(
      "{\"id\":17,\"success\":true,\"buzzerStatus\":true,\"ledStatus\":true}",
      r.ack("{\"id\":17,\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}").c_str());
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_EQUAL(FireStatus::FireAlarm, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(1, r.logic.revision());

  r.ack("{\"id\":1,\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":false}}");
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(2, r.logic.revision());
}

void test_set_buzzer_true_leaves_the_led_alone() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING("{\"id\":18,\"success\":true,\"buzzerStatus\":true,\"ledStatus\":false}",
                           r.ack("{\"id\":18,\"method\":\"setBuzzer\",\"params\":true}").c_str());
  TEST_ASSERT_TRUE(r.outputsAre(true, false));
  TEST_ASSERT_EQUAL(FireStatus::FireAlarm, r.logic.fireStatus());
}

void test_buzzer_off_during_an_alarm_mutes() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  const uint32_t revision = r.logic.revision();

  TEST_ASSERT_EQUAL_STRING("{\"id\":2,\"success\":true,\"buzzerStatus\":false,\"ledStatus\":true}",
                           r.ack("{\"id\":2,\"method\":\"setBuzzer\",\"params\":false}").c_str());
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  TEST_ASSERT_TRUE(r.logic.muted());
  TEST_ASSERT_EQUAL(FireStatus::FireAlarm, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(revision + 1, r.logic.revision());
}

void test_web_mute_matches_buzzer_off() {
  Rig r;
  r.ack("{\"method\":\"setBuzzer\",\"params\":true}");
  r.logic.mute();
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_TRUE(r.logic.muted());
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
}

void test_buzzer_off_while_normal_sets_no_latch() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING("{\"id\":null,\"success\":true,\"buzzerStatus\":false,\"ledStatus\":false}",
                           r.ack("{\"method\":\"setBuzzer\",\"params\":false}").c_str());
  TEST_ASSERT_FALSE(r.logic.muted());
  TEST_ASSERT_EQUAL(0, r.logic.revision());
}

void test_mute_while_normal_sets_no_latch() {
  Rig r;
  r.logic.mute();
  TEST_ASSERT_FALSE(r.logic.muted());
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(0, r.logic.revision());
}

void test_set_alarm_keeps_a_mute_while_the_alarm_stays_on() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  r.logic.mute();
  // A repeated restore from the cloud carries no `muted`, so it must not undo the mute every time.
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  TEST_ASSERT_TRUE(r.logic.muted());
}

void test_set_alarm_clear_drops_the_mute() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  r.logic.mute();
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":false}}");
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_FALSE(r.logic.muted());
}

void test_restore_with_muted_silences_without_an_audible_step() {
  Rig r;
  // One atomic command restores the alarm and its mute. A buzzer that was never on and never
  // released between two commands cannot sound in between.
  const uint32_t revision = r.logic.revision();
  TEST_ASSERT_EQUAL_STRING(
      "{\"id\":7,\"success\":true,\"buzzerStatus\":false,\"ledStatus\":true}",
      r.ack("{\"id\":7,\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true,"
            "\"muted\":true}}")
          .c_str());
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  TEST_ASSERT_TRUE(r.logic.muted());
  TEST_ASSERT_EQUAL(FireStatus::FireAlarm, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(revision + 1, r.logic.revision());
}

void test_set_alarm_with_explicit_muted_false_clears_a_mute() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  r.logic.mute();
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true,\"muted\":false}}");
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_FALSE(r.logic.muted());
}

void test_set_alarm_rejects_a_non_boolean_muted() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING("{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}",
                           r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,"
                                 "\"ledStatus\":true,\"muted\":\"yes\"}}")
                               .c_str());
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(0, r.logic.revision());
}

// --- Command parsing ---

void test_set_alarm_rejects_bad_params() {
  const char* cases[] = {
      "{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true}}",
      "{\"method\":\"setAlarm\",\"params\":{\"ledStatus\":true}}",
      "{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":1}}",
      "{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":\"true\",\"ledStatus\":true}}",
      "{\"method\":\"setAlarm\",\"params\":true}",
      "{\"method\":\"setAlarm\"}",
  };
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_TRUE(r.outputsAre(false, false));
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_set_buzzer_rejects_non_boolean_params() {
  const char* cases[] = {
      "{\"method\":\"setBuzzer\",\"params\":\"true\"}",
      "{\"method\":\"setBuzzer\",\"params\":1}",
      "{\"method\":\"setBuzzer\",\"params\":null}",
      "{\"method\":\"setBuzzer\"}",
  };
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_unknown_method_is_rejected() {
  Rig r;
  const std::string invalid = "{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}";
  // A valid id is echoed even when the command is rejected.
  TEST_ASSERT_EQUAL_STRING("{\"id\":5,\"success\":false,\"error\":\"Invalid RPC command\"}",
                           r.ack("{\"id\":5,\"method\":\"toggleLed\",\"params\":true}").c_str());
  TEST_ASSERT_EQUAL_STRING(invalid.c_str(), r.ack("{\"params\":true}").c_str());
  TEST_ASSERT_EQUAL_STRING(invalid.c_str(), r.ack("{\"method\":5,\"params\":true}").c_str());
  TEST_ASSERT_EQUAL_STRING(invalid.c_str(), r.ack("{}").c_str());
  TEST_ASSERT_EQUAL(0, r.logic.revision());
}

void test_unparseable_json_is_rejected() {
  const char* cases[] = {"", "{", "{\"method\":", "setBuzzer", "{\"a\":1,}"};
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":null,\"success\":false,\"error\":\"Invalid JSON request\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_non_object_json_root_is_rejected() {
  const char* cases[] = {"[]", "[{\"method\":\"setBuzzer\",\"params\":true}]", "5", "\"x\"", "true", "null"};
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":null,\"success\":false,\"error\":\"Invalid JSON request\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_text_after_the_json_value_is_rejected() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING("{\"id\":null,\"success\":false,\"error\":\"Invalid JSON request\"}",
                           r.ack("{\"method\":\"setBuzzer\",\"params\":true} extra").c_str());
  TEST_ASSERT_EQUAL(0, r.logic.revision());
  TEST_ASSERT_EQUAL_STRING("{\"id\":null,\"success\":true,\"buzzerStatus\":true,\"ledStatus\":false}",
                           r.ack(" \n{\"method\":\"setBuzzer\",\"params\":true}\r\n").c_str());
}

// The text payload carries an escaped NUL, which the parser decodes into the method string.
void test_method_with_characters_after_a_nul_is_rejected() {
  const char* cases[] = {
      "{\"id\":1,\"method\":\"setAlarm\\u0000x\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}",
      "{\"id\":1,\"method\":\"setBuzzer\\u0000\",\"params\":true}",
  };
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":1,\"success\":false,\"error\":\"Invalid RPC command\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_FALSE(r.applied);
    TEST_ASSERT_TRUE(r.outputsAre(false, false));
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_id_is_echoed_as_integer_or_string() {
  Rig r;
  const char* ok = "\"success\":true,\"buzzerStatus\":false,\"ledStatus\":false}";
  TEST_ASSERT_EQUAL_STRING(("{\"id\":0," + std::string(ok)).c_str(),
                           r.ack("{\"id\":0,\"method\":\"setBuzzer\",\"params\":false}").c_str());
  TEST_ASSERT_EQUAL_STRING(("{\"id\":-4," + std::string(ok)).c_str(),
                           r.ack("{\"id\":-4,\"method\":\"setBuzzer\",\"params\":false}").c_str());
  TEST_ASSERT_EQUAL_STRING(("{\"id\":\"req-7\"," + std::string(ok)).c_str(),
                           r.ack("{\"id\":\"req-7\",\"method\":\"setBuzzer\",\"params\":false}").c_str());
  // 32 characters: the longest id accepted.
  TEST_ASSERT_EQUAL_STRING(
      "{\"id\":\"01234567890123456789012345678901\",\"success\":true,\"buzzerStatus\":false,\"ledStatus\":false}",
      r.ack("{\"id\":\"01234567890123456789012345678901\",\"method\":\"setBuzzer\",\"params\":false}").c_str());
}

void test_missing_id_is_echoed_as_null() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING("{\"id\":null,\"success\":true,\"buzzerStatus\":true,\"ledStatus\":false}",
                           r.ack("{\"method\":\"setBuzzer\",\"params\":true}").c_str());
  TEST_ASSERT_TRUE(r.outputsAre(true, false));
}

void test_explicit_null_id_fails_the_command() {
  Rig r;
  TEST_ASSERT_EQUAL_STRING("{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}",
                           r.ack("{\"id\":null,\"method\":\"setBuzzer\",\"params\":true}").c_str());
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(0, r.logic.revision());
}

void test_out_of_bounds_or_non_scalar_id_fails_the_command() {
  const char* cases[] = {
      "{\"id\":\"012345678901234567890123456789012\",\"method\":\"setBuzzer\",\"params\":true}",
      "{\"id\":{},\"method\":\"setBuzzer\",\"params\":true}",
      "{\"id\":[1],\"method\":\"setBuzzer\",\"params\":true}",
      "{\"id\":1.5,\"method\":\"setBuzzer\",\"params\":true}",
      "{\"id\":true,\"method\":\"setBuzzer\",\"params\":true}",
  };
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_TRUE(r.outputsAre(false, false));
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_string_id_must_be_1_to_32_printable_ascii_characters() {
  const char* rejected[] = {
      "{\"id\":\"\",\"method\":\"setBuzzer\",\"params\":true}",                        // empty
      "{\"id\":\"a\\u0000\",\"method\":\"setBuzzer\",\"params\":true}",                 // NUL
      "{\"id\":\"ab\\u0000cd\",\"method\":\"setBuzzer\",\"params\":true}",              // NUL inside
      "{\"id\":\"a\\u0001b\",\"method\":\"setBuzzer\",\"params\":true}",                // control byte
      "{\"id\":\"a\\nb\",\"method\":\"setBuzzer\",\"params\":true}",                    // newline
      "{\"id\":\"a\\u007fb\",\"method\":\"setBuzzer\",\"params\":true}",                // DEL
      "{\"id\":\"caf\\u00e9\",\"method\":\"setBuzzer\",\"params\":true}",               // non-ASCII
      "{\"id\":\"\\u0e01\",\"method\":\"setBuzzer\",\"params\":true}",                  // non-ASCII
  };
  for (const char* payload : rejected) {
    Rig r;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("{\"id\":null,\"success\":false,\"error\":\"Invalid RPC command\"}",
                                     r.ack(payload).c_str(), payload);
    TEST_ASSERT_FALSE_MESSAGE(r.applied, payload);
    TEST_ASSERT_TRUE(r.outputsAre(false, false));
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }

  Rig r;
  // Space and tilde are the first and last printable ASCII characters.
  TEST_ASSERT_EQUAL_STRING("{\"id\":\" ~\",\"success\":true,\"buzzerStatus\":false,\"ledStatus\":false}",
                           r.ack("{\"id\":\" ~\",\"method\":\"setBuzzer\",\"params\":false}").c_str());
  TEST_ASSERT_TRUE(r.applied);
}

void test_integer_id_is_echoed_exactly_across_64_bits() {
  const char* values[] = {"-9223372036854775808", "9223372036854775807", "9223372036854775808",
                          "18446744073709551615"};
  for (const char* value : values) {
    Rig r;
    const std::string payload =
        "{\"id\":" + std::string(value) + ",\"method\":\"setBuzzer\",\"params\":false}";
    TEST_ASSERT_EQUAL_STRING_MESSAGE(
        ("{\"id\":" + std::string(value) +
         ",\"success\":true,\"buzzerStatus\":false,\"ledStatus\":false}")
            .c_str(),
        r.ack(payload.c_str()).c_str(), value);
    TEST_ASSERT_TRUE_MESSAGE(r.applied, value);
  }
}

void test_rejected_commands_return_false() {
  const char* cases[] = {
      "{\"id\":5,\"method\":\"toggleLed\",\"params\":true}",
      "{\"id\":\"\",\"method\":\"setBuzzer\",\"params\":true}",
      "{\"method\":\"setBuzzer\",\"params\":1}",
      "{",
      "[]",
  };
  for (const char* payload : cases) {
    Rig r;
    TEST_ASSERT_FALSE_MESSAGE(r.applied = r.logic.handleCommand(payload, strlen(payload), r.buf, sizeof r.buf),
                              payload);
    TEST_ASSERT_TRUE_MESSAGE(strstr(r.buf, "\"success\":false") != nullptr, r.buf);
    TEST_ASSERT_TRUE(r.outputsAre(false, false));
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_repeated_buzzer_off_succeeds_without_a_change() {
  Rig r;
  for (int i = 0; i < 2; i++) {
    TEST_ASSERT_EQUAL_STRING("{\"id\":9,\"success\":true,\"buzzerStatus\":false,\"ledStatus\":false}",
                             r.ack("{\"id\":9,\"method\":\"setBuzzer\",\"params\":false}").c_str());
    TEST_ASSERT_EQUAL(0, r.logic.revision());
  }
}

void test_handle_command_reports_success_and_an_unfittable_ack() {
  Rig r;
  const char* payload = "{\"id\":1,\"method\":\"setBuzzer\",\"params\":true}";
  char buf[192];
  TEST_ASSERT_TRUE(r.logic.handleCommand(payload, strlen(payload), buf, sizeof buf));
  TEST_ASSERT_EQUAL_STRING("{\"id\":1,\"success\":true,\"buzzerStatus\":true,\"ledStatus\":false}", buf);

  char small[8];
  TEST_ASSERT_FALSE(r.logic.handleCommand(payload, strlen(payload), small, sizeof small));
  TEST_ASSERT_EQUAL_STRING("", small);
  TEST_ASSERT_EQUAL(1, r.logic.revision());
  TEST_ASSERT_FALSE(r.logic.handleCommand("[", 1, buf, 0));
}

// --- Mute lifecycle ---

void test_mute_while_normal_lets_a_later_local_alarm_sound() {
  Rig r;
  r.logic.mute();
  raiseLocalAlarm(r);
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_FALSE(r.logic.muted());
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_cloud_clear_after_a_mute_lets_a_local_alarm_sound() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  r.logic.mute();
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":false}}");
  TEST_ASSERT_FALSE(r.logic.muted());
  raiseLocalAlarm(r);
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_gateway_loss_after_a_cloud_mute_raises_a_sounding_local_alarm() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  r.logic.mute();
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  raiseLocalAlarm(r);
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_FALSE(r.logic.muted());
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_muted_local_alarm_stays_silent_on_further_highs() {
  Rig r;
  raiseLocalAlarm(r);
  r.logic.mute();
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  TEST_ASSERT_TRUE(r.logic.muted());
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  const uint32_t revision = r.logic.revision();

  r.cycle(HIGH, 5);
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  TEST_ASSERT_TRUE(r.logic.muted());
  TEST_ASSERT_EQUAL(revision, r.logic.revision());
}

// --- Local fallback ---

void test_heartbeat_refreshes_gateway_liveness() {
  Rig r;
  r.now = BOOT_MS + 15001;
  r.cycle(LOW);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(1, r.logic.revision());  // the gateway went offline

  r.logic.onGatewayHeartbeat(r.now);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now + 15000));
  TEST_ASSERT_EQUAL(2, r.logic.revision());
  r.logic.refreshGateway(r.now + 15001);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(r.now + 15001));
  TEST_ASSERT_EQUAL(3, r.logic.revision());  // stale again
  r.logic.onGatewayHeartbeat(r.now + 15002);
  TEST_ASSERT_EQUAL(4, r.logic.revision());  // back online
  r.logic.onGatewayHeartbeat(r.now + 20000);
  TEST_ASSERT_EQUAL(4, r.logic.revision());  // still online: nothing changed
}

void test_getter_shows_the_last_refresh_not_the_live_age() {
  Rig r;
  r.logic.refreshGateway(BOOT_MS + 15000);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(BOOT_MS + 15001));  // still what the last refresh saw
  TEST_ASSERT_EQUAL(0, r.logic.revision());
  r.logic.onGatewayHeartbeat(BOOT_MS + 15001);
  TEST_ASSERT_EQUAL(0, r.logic.revision());  // online before and after: nothing changed
}

void test_refresh_bumps_the_revision_once_at_the_stale_boundary_and_on_the_next_heartbeat() {
  Rig r;
  r.logic.refreshGateway(BOOT_MS + 15000);  // still fresh
  TEST_ASSERT_EQUAL(0, r.logic.revision());
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(BOOT_MS + 15000));

  r.logic.refreshGateway(BOOT_MS + 15001);
  TEST_ASSERT_EQUAL(1, r.logic.revision());
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(BOOT_MS + 15001));
  r.logic.refreshGateway(BOOT_MS + 60000);
  TEST_ASSERT_EQUAL(1, r.logic.revision());  // already offline

  r.logic.onGatewayHeartbeat(BOOT_MS + 60001);
  TEST_ASSERT_EQUAL(2, r.logic.revision());
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(BOOT_MS + 60001));
  r.logic.refreshGateway(BOOT_MS + 60002);
  TEST_ASSERT_EQUAL(2, r.logic.revision());  // already online
}

void test_invalid_reading_during_a_local_alarm_does_not_clear_it() {
  Rig r;
  raiseLocalAlarm(r);
  r.cycle(LOW, 2);  // one more normal cycle would clear it
  const uint32_t revision = r.logic.revision();

  r.cycle(-1, 5);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_EQUAL(revision, r.logic.revision());

  r.cycle(LOW);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
}

void test_invalid_reading_during_a_high_run_does_not_count() {
  Rig r;
  r.cycle(HIGH, 2);
  r.cycle(-1);  // 11 s after boot: the gateway is still online
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(0, r.logic.revision());

  r.now = BOOT_MS + 16001;  // the gateway is now stale
  r.cycle(-1);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());  // still only two highs
  TEST_ASSERT_EQUAL(1, r.logic.revision());                     // but the gateway went offline

  r.cycle(HIGH);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_invalid_cycle_at_the_stale_transition_defers_the_fallback() {
  Rig r;
  r.cycle(HIGH, 3);
  r.now = BOOT_MS + 15001;  // the gateway goes stale between two cycles
  r.cycle(-1);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(r.now));  // the gateway state is still updated
  TEST_ASSERT_EQUAL(1, r.logic.revision());
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_TRUE(r.outputsAre(false, false));

  r.logic.refreshGateway(r.now);  // the next refresh applies the waiting fallback
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(2, r.logic.revision());

  Rig s;
  s.cycle(HIGH, 3);
  s.now = BOOT_MS + 15001;
  s.cycle(-1);
  TEST_ASSERT_EQUAL(FireStatus::Normal, s.logic.fireStatus());
  s.cycle(HIGH);  // the next valid cycle applies it too
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, s.logic.fireStatus());

  Rig t;
  t.cycle(HIGH, 3);
  t.now = BOOT_MS + 15001;
  t.cycle(-1);
  t.cycle(LOW);  // a valid normal cycle resets the count instead
  TEST_ASSERT_EQUAL(FireStatus::Normal, t.logic.fireStatus());
  t.logic.refreshGateway(t.now);
  TEST_ASSERT_EQUAL(FireStatus::Normal, t.logic.fireStatus());
}

void test_offline_gateway_stays_offline_across_a_counter_wrap_without_a_heartbeat() {
  const uint32_t boot = 0xFFFFF000u;
  Rig r(boot);
  r.now = boot + 16000;  // past the stale time, shortly before the counter wraps
  r.logic.refreshGateway(r.now);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(1, r.logic.revision());

  // 5 s after boot by plain arithmetic, because the counter has wrapped past zero.
  r.now = boot + 5000;
  r.logic.refreshGateway(r.now);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(1, r.logic.revision());
  r.cycle(HIGH, 3);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());

  r.logic.onGatewayHeartbeat(r.now);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now));
}

void test_local_alarm_starts_at_the_refresh_where_the_gateway_goes_stale() {
  Rig r;
  r.cycle(HIGH, 3);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());

  r.now = BOOT_MS + 15000;  // the last millisecond that still counts as online
  r.logic.refreshGateway(r.now);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(0, r.logic.revision());

  r.now = BOOT_MS + 15001;  // stale between two smoke cycles
  r.logic.refreshGateway(r.now);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_FALSE(r.logic.muted());
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(1, r.logic.revision());  // gateway offline and alarm, as one change
  r.logic.refreshGateway(r.now + 1);
  TEST_ASSERT_EQUAL(1, r.logic.revision());
}

void test_heartbeat_stamped_after_now_keeps_the_gateway_fresh() {
  Rig r;
  r.cycle(HIGH, 3);
  r.logic.onGatewayHeartbeat(r.now + 1);  // stamped by a caller that read the clock later
  r.logic.refreshGateway(r.now);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(0, r.logic.revision());
  r.cycle(HIGH);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
}

void test_cycle_right_after_a_newer_heartbeat_raises_no_false_alarm() {
  Rig r;
  r.cycle(HIGH, 3);
  r.logic.onGatewayHeartbeat(r.now);  // 12 s
  r.now = 20000;
  r.cycle(HIGH);  // three highs counted, gateway still online
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());

  r.logic.onGatewayHeartbeat(20001);
  r.now = 20000;
  r.cycle(HIGH);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(0, r.logic.revision());

  r.now = 25000;
  r.cycle(HIGH);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(r.now));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
}

void test_fresh_heartbeats_prevent_a_local_alarm() {
  Rig r;
  for (int i = 0; i < 8; i++) {
    r.logic.onGatewayHeartbeat(r.now);
    r.cycle(HIGH);
  }
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_EQUAL(0, r.logic.revision());
}

void test_no_local_alarm_before_the_gateway_is_stale() {
  Rig r;
  r.cycle(HIGH, 3);
  r.now = BOOT_MS + 14000;
  r.cycle(HIGH);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  r.now = BOOT_MS + 15000;  // the last millisecond that still counts as online
  r.cycle(HIGH);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());

  r.now = BOOT_MS + 15001;
  r.cycle(HIGH);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
}

void test_stale_gateway_raises_on_the_first_cycle_with_three_highs() {
  Rig r;
  r.cycle(HIGH, 3);  // counted while the gateway was still online
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  r.now = BOOT_MS + 15001;
  r.cycle(HIGH);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_boot_without_heartbeat_raises_a_local_alarm_after_fifteen_seconds() {
  Rig r(0);
  r.cycle(HIGH, 3);   // 1 s, 6 s, 11 s
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  r.cycle(HIGH);      // 16 s: the first cycle after the timeout
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
}

void test_flapping_heartbeat_does_not_reset_high_count() {
  Rig r;
  r.cycle(HIGH, 2);
  r.logic.onGatewayHeartbeat(r.now);  // 12 s
  r.cycle(HIGH, 4);  // 12 s to 27 s: all fresh, and the third high completes the count
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  r.cycle(HIGH);  // 32 s: the gateway goes stale 20 s after the heartbeat
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_normal_cycles_reset_high_count() {
  Rig r;
  r.cycle(HIGH, 3);
  r.now = BOOT_MS + 15000;  // the last millisecond that still counts as online
  r.cycle(LOW);
  r.now = BOOT_MS + 15001;
  r.cycle(HIGH);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  r.cycle(HIGH, 2);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

void test_three_normal_cycles_clear_a_local_alarm() {
  Rig r;
  raiseLocalAlarm(r);
  r.cycle(LOW, 2);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  r.cycle(LOW);
  TEST_ASSERT_TRUE(r.outputsAre(false, false));
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.logic.fireStatus());
  TEST_ASSERT_FALSE(r.logic.muted());
}

// --- Layering ---

void test_local_clear_during_a_cloud_alarm_keeps_the_led() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  raiseLocalAlarm(r);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
  r.cycle(LOW, 3);
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_EQUAL(FireStatus::FireAlarm, r.logic.fireStatus());
  TEST_ASSERT_EQUAL_STRING("FIRE_ALARM", fireStatusName(r.logic.fireStatus()));
}

void test_local_clear_leaves_only_the_led_when_the_cloud_buzzer_was_cleared() {
  Rig r;
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":true}}");
  raiseLocalAlarm(r);
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  r.cycle(LOW, 3);
  TEST_ASSERT_TRUE(r.outputsAre(false, true));
  TEST_ASSERT_EQUAL(FireStatus::FireAlarm, r.logic.fireStatus());
}

void test_remote_clear_during_a_local_alarm_leaves_it_active() {
  Rig r;
  raiseLocalAlarm(r);
  TEST_ASSERT_EQUAL_STRING("{\"id\":3,\"success\":true,\"buzzerStatus\":true,\"ledStatus\":true}",
                           r.ack("{\"id\":3,\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":false}}").c_str());
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());
}

// --- Revision and time ---

void test_revision_tracks_each_derived_change_and_only_those() {
  Rig r;
  uint32_t expected = 0;
  auto step = [&](uint32_t revision) {
    TEST_ASSERT_EQUAL(expected, revision);
  };

  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":false}}");
  step(++expected);
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":false}}");
  step(expected);  // a repeated command changes nothing
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":true,\"ledStatus\":true}}");
  step(++expected);
  r.logic.mute();
  step(++expected);
  r.cycle(LOW);
  step(expected);  // the gateway is still online
  r.now = BOOT_MS + 15001;
  r.cycle(LOW);
  step(++expected);  // the gateway went offline
  r.logic.onGatewayHeartbeat(r.now);
  step(++expected);
  r.ack("{\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":false}}");
  step(++expected);
  r.cycle(HIGH, 3);
  step(expected);
  r.now += 10000;
  r.cycle(HIGH);
  step(++expected);  // local alarm
  r.logic.mute();
  step(++expected);
  r.cycle(HIGH);
  step(expected);
  r.cycle(LOW, 3);
  step(++expected);  // local alarm cleared
  r.cycle(LOW);
  step(expected);
  step(r.logic.revision());
}

void test_time_wrap_is_handled() {
  const uint32_t boot = 0xFFFFF000u;
  Rig r(boot);
  r.logic.refreshGateway(boot + 15000);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(boot + 15000));
  r.logic.refreshGateway(boot + 15001);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(boot + 15001));
  raiseLocalAlarm(r);
  TEST_ASSERT_TRUE(r.outputsAre(true, true));
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.logic.fireStatus());

  const uint32_t heartbeat = 0x7000u;  // after the counter wrapped past zero
  r.logic.onGatewayHeartbeat(heartbeat);
  TEST_ASSERT_TRUE(r.logic.gatewayOnline(heartbeat + 15000));
  r.logic.refreshGateway(heartbeat + 15001);
  TEST_ASSERT_FALSE(r.logic.gatewayOnline(heartbeat + 15001));
}

// --- Sampling clock ---

void test_cycle_for_sample_is_the_cycle_being_read() {
  // 5 s cycles from boot: the reading taken at 7 s belongs to the cycle started at 5 s.
  TEST_ASSERT_EQUAL_UINT32(0u, cycleForSample(0, 0, 5000));
  TEST_ASSERT_EQUAL_UINT32(5000u, cycleForSample(7000, 0, 5000));
  TEST_ASSERT_EQUAL_UINT32(5000u, cycleForSample(9999, 0, 5000));
  TEST_ASSERT_EQUAL_UINT32(10000u, cycleForSample(10000, 0, 5000));
  // A late wake advances by whole cycles, so one reading is never published under two ids.
  TEST_ASSERT_EQUAL_UINT32(18000u, cycleForSample(19000, 3000, 5000));
}

void test_cycle_for_sample_wraps_with_the_counter() {
  const uint32_t start = 0xFFFFF000u;
  TEST_ASSERT_EQUAL_UINT32(0xFFFFF000u, cycleForSample(start, start, 5000));
  TEST_ASSERT_EQUAL_UINT32(0x00000388u, cycleForSample(start + 6000, start, 5000));
}

void test_sample_id_names_the_boot_and_the_cycle() {
  char id[32];
  formatSampleId(id, sizeof id, "a1", 5000);
  TEST_ASSERT_EQUAL_STRING("a1-5000", id);
  char other[32];
  formatSampleId(other, sizeof other, "a1", 10000);
  TEST_ASSERT_TRUE(strcmp(id, other) != 0);
  formatSampleId(other, sizeof other, "b2", 5000);
  TEST_ASSERT_TRUE(strcmp(id, other) != 0);  // another boot never repeats an id
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_boot_starts_off_and_online);
  RUN_TEST(test_status_names);
  RUN_TEST(test_set_alarm_applies_both_outputs);
  RUN_TEST(test_set_buzzer_true_leaves_the_led_alone);
  RUN_TEST(test_buzzer_off_during_an_alarm_mutes);
  RUN_TEST(test_web_mute_matches_buzzer_off);
  RUN_TEST(test_buzzer_off_while_normal_sets_no_latch);
  RUN_TEST(test_mute_while_normal_sets_no_latch);
  RUN_TEST(test_set_alarm_keeps_a_mute_while_the_alarm_stays_on);
  RUN_TEST(test_set_alarm_clear_drops_the_mute);
  RUN_TEST(test_restore_with_muted_silences_without_an_audible_step);
  RUN_TEST(test_set_alarm_with_explicit_muted_false_clears_a_mute);
  RUN_TEST(test_set_alarm_rejects_a_non_boolean_muted);
  RUN_TEST(test_set_alarm_rejects_bad_params);
  RUN_TEST(test_set_buzzer_rejects_non_boolean_params);
  RUN_TEST(test_unknown_method_is_rejected);
  RUN_TEST(test_unparseable_json_is_rejected);
  RUN_TEST(test_non_object_json_root_is_rejected);
  RUN_TEST(test_text_after_the_json_value_is_rejected);
  RUN_TEST(test_method_with_characters_after_a_nul_is_rejected);
  RUN_TEST(test_string_id_must_be_1_to_32_printable_ascii_characters);
  RUN_TEST(test_integer_id_is_echoed_exactly_across_64_bits);
  RUN_TEST(test_rejected_commands_return_false);
  RUN_TEST(test_id_is_echoed_as_integer_or_string);
  RUN_TEST(test_missing_id_is_echoed_as_null);
  RUN_TEST(test_explicit_null_id_fails_the_command);
  RUN_TEST(test_out_of_bounds_or_non_scalar_id_fails_the_command);
  RUN_TEST(test_repeated_buzzer_off_succeeds_without_a_change);
  RUN_TEST(test_handle_command_reports_success_and_an_unfittable_ack);
  RUN_TEST(test_mute_while_normal_lets_a_later_local_alarm_sound);
  RUN_TEST(test_cloud_clear_after_a_mute_lets_a_local_alarm_sound);
  RUN_TEST(test_gateway_loss_after_a_cloud_mute_raises_a_sounding_local_alarm);
  RUN_TEST(test_muted_local_alarm_stays_silent_on_further_highs);
  RUN_TEST(test_heartbeat_refreshes_gateway_liveness);
  RUN_TEST(test_fresh_heartbeats_prevent_a_local_alarm);
  RUN_TEST(test_refresh_bumps_the_revision_once_at_the_stale_boundary_and_on_the_next_heartbeat);
  RUN_TEST(test_getter_shows_the_last_refresh_not_the_live_age);
  RUN_TEST(test_invalid_reading_during_a_local_alarm_does_not_clear_it);
  RUN_TEST(test_invalid_reading_during_a_high_run_does_not_count);
  RUN_TEST(test_invalid_cycle_at_the_stale_transition_defers_the_fallback);
  RUN_TEST(test_offline_gateway_stays_offline_across_a_counter_wrap_without_a_heartbeat);
  RUN_TEST(test_local_alarm_starts_at_the_refresh_where_the_gateway_goes_stale);
  RUN_TEST(test_heartbeat_stamped_after_now_keeps_the_gateway_fresh);
  RUN_TEST(test_cycle_right_after_a_newer_heartbeat_raises_no_false_alarm);
  RUN_TEST(test_no_local_alarm_before_the_gateway_is_stale);
  RUN_TEST(test_stale_gateway_raises_on_the_first_cycle_with_three_highs);
  RUN_TEST(test_boot_without_heartbeat_raises_a_local_alarm_after_fifteen_seconds);
  RUN_TEST(test_flapping_heartbeat_does_not_reset_high_count);
  RUN_TEST(test_normal_cycles_reset_high_count);
  RUN_TEST(test_three_normal_cycles_clear_a_local_alarm);
  RUN_TEST(test_local_clear_during_a_cloud_alarm_keeps_the_led);
  RUN_TEST(test_local_clear_leaves_only_the_led_when_the_cloud_buzzer_was_cleared);
  RUN_TEST(test_remote_clear_during_a_local_alarm_leaves_it_active);
  RUN_TEST(test_revision_tracks_each_derived_change_and_only_those);
  RUN_TEST(test_time_wrap_is_handled);
  RUN_TEST(test_cycle_for_sample_is_the_cycle_being_read);
  RUN_TEST(test_cycle_for_sample_wraps_with_the_counter);
  RUN_TEST(test_sample_id_names_the_boot_and_the_cycle);
  return UNITY_END();
}
