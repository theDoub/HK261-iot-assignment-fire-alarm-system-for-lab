#include <peer_smoke.h>
#include <unity.h>

#include <cstring>

namespace {
constexpr uint32_t kGeneration = 7;
constexpr uint32_t kWindowMs = 5000;
constexpr int kHigh = 450;
constexpr int kLow = 100;
constexpr AlarmConfig kConfig{400, 15000, 3};

struct Rig {
  explicit Rig(uint32_t bootMs = 0) : alarm(kConfig, bootMs), smoke(alarm, kWindowMs, bootMs),
                                     edge(bootMs) {
    smoke.install(kGeneration);
  }

  rx::Frame frame(int mv, const char* boot = "01234567") {
    rx::Frame f;
    std::memcpy(f.boot, boot, sizeof f.boot);
    f.seq = ++seq;
    f.hasSmoke = mv >= 0;
    f.smokeMv = mv;
    f.fault = f.hasSmoke ? rx::SmokeFault::None : rx::SmokeFault::Invalid;
    return f;
  }

  void receive(int mv, uint32_t at) {
    TEST_ASSERT_TRUE(smoke.accept(frame(mv), kGeneration, at, at));
  }

  void window(int mv) {
    receive(mv, edge + 2500);
    receive(mv, edge + 4999);
    edge += kWindowMs;
    smoke.tick(edge);
  }

  AlarmLogic alarm;
  PeerSmoke smoke;
  uint32_t edge;
  uint32_t seq = 0;
};

void test_delivery_evidence_ignores_duplicates_and_repeated_conversions() {
  Rig r;
  auto frame = r.frame(kLow);
  frame.hasAht = true;
  frame.ahtMs = 42;
  bool fresh = false;
  uint32_t gap = 0;
  TEST_ASSERT_TRUE(r.smoke.accept(frame, kGeneration, 100, 100, &fresh, &gap));
  TEST_ASSERT_TRUE(fresh);
  TEST_ASSERT_EQUAL_UINT32(0, gap);
  TEST_ASSERT_FALSE(r.smoke.accept(frame, kGeneration, 600, 600, &fresh, &gap));
  ++frame.seq;
  TEST_ASSERT_TRUE(r.smoke.accept(frame, kGeneration, 1100, 1100, &fresh, &gap));
  TEST_ASSERT_FALSE(fresh);
  TEST_ASSERT_EQUAL_UINT32(1000, gap);
  ++frame.seq;
  TEST_ASSERT_TRUE(r.smoke.accept(frame, kGeneration, 6100, 6100));
  const auto& counts = r.smoke.session().counters();
  TEST_ASSERT_EQUAL_UINT32(100, counts.firstAt);
  TEST_ASSERT_EQUAL_UINT32(3, counts.accepted);
  TEST_ASSERT_EQUAL_UINT32(1, counts.gaps);
  r.smoke.install(kGeneration + 1);
  TEST_ASSERT_EQUAL_UINT32(0, counts.accepted);
  TEST_ASSERT_EQUAL_UINT32(0, counts.gaps);
}

void test_healthy_peer_raises_local_alarm_at_heartbeat_boundary() {
  Rig r;
  r.window(kHigh);
  r.window(kHigh);
  r.window(kHigh);
  TEST_ASSERT_FALSE(r.alarm.gatewayOnline(15000));
  TEST_ASSERT_FALSE(r.alarm.outputs().buzzer);
  r.smoke.tick(15001);
  TEST_ASSERT_FALSE(r.alarm.gatewayOnline(15001));
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.alarm.fireStatus());
  TEST_ASSERT_TRUE(r.alarm.outputs().buzzer);
}

void test_exact_peer_timeout_discards_highs_even_with_recovery_before_decision() {
  Rig r;
  r.window(kHigh);
  r.window(kHigh);
  r.smoke.tick(14998);
  TEST_ASSERT_FALSE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL_UINT32(1, r.smoke.nextDeadlineIn(14998));
  r.smoke.tick(14999);
  TEST_ASSERT_TRUE(r.smoke.health().linkFault);
  r.receive(kHigh, 14999);
  r.smoke.tick(15000);
  r.smoke.tick(15001);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
  r.edge = 15000;
  r.window(kHigh);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
  r.window(kHigh);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.alarm.fireStatus());
}

void test_a_fault_between_windows_cannot_hide_behind_recovery() {
  Rig r;
  r.window(kHigh);
  r.window(kHigh);
  auto fault = r.frame(-1);
  fault.fault = rx::SmokeFault::Warming;
  TEST_ASSERT_TRUE(r.smoke.accept(fault, kGeneration, 11000, 11000));
  TEST_ASSERT_FALSE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL(rx::SmokeFault::Warming, r.smoke.health().sensorFault);
  r.window(kHigh);
  r.smoke.tick(15001);
  TEST_ASSERT_FALSE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL(rx::SmokeFault::None, r.smoke.health().sensorFault);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
}

void test_saturation_counts_as_high_and_stops_recovery() {
  Rig r;
  auto clipped = [&]() {
    auto frame = r.frame(-1);
    frame.fault = rx::SmokeFault::Saturated;
    for (uint32_t offset : {2500u, 4999u}) {
      frame.seq = ++r.seq;
      const auto at = r.edge + offset;
      TEST_ASSERT_TRUE(r.smoke.accept(frame, kGeneration, at, at));
    }
    r.edge += kWindowMs;
    r.smoke.tick(r.edge);
  };
  r.window(2189);
  clipped();
  TEST_ASSERT_FALSE(r.alarm.outputs().buzzer);
  clipped();
  r.smoke.tick(15001);
  TEST_ASSERT_EQUAL(rx::SmokeFault::Saturated, r.smoke.health().sensorFault);
  TEST_ASSERT_TRUE(r.alarm.outputs().buzzer && r.alarm.outputs().led);
  r.window(kLow);
  r.window(kLow);
  clipped();
  r.window(kLow);
  r.window(kLow);
  TEST_ASSERT_TRUE(r.alarm.outputs().buzzer);
  r.window(kLow);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
}

void test_fault_frames_keep_contact_replays_and_stale_queue_do_not() {
  Rig r;
  auto frame = r.frame(-1);
  frame.fault = rx::SmokeFault::Saturated;
  TEST_ASSERT_TRUE(r.smoke.accept(frame, kGeneration, 1000, 1000));
  TEST_ASSERT_FALSE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL(rx::SmokeFault::Saturated, r.smoke.health().sensorFault);
  TEST_ASSERT_FALSE(r.smoke.accept(frame, kGeneration, 5999, 5999));
  TEST_ASSERT_FALSE(r.smoke.accept(r.frame(kLow), kGeneration, 1000, 6000));
  r.smoke.tick(6000);
  TEST_ASSERT_TRUE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL(rx::SmokeFault::None, r.smoke.health().sensorFault);
  r.receive(-1, 7000);
  TEST_ASSERT_FALSE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL(rx::SmokeFault::Invalid, r.smoke.health().sensorFault);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
}

void test_silence_does_not_clear_alarm_or_undo_mute_on_gateway_return() {
  Rig r;
  r.window(kHigh);
  r.window(kHigh);
  r.window(kHigh);
  r.smoke.tick(15001);
  r.window(kLow);
  r.window(kLow);
  r.smoke.tick(30000);
  TEST_ASSERT_TRUE(r.smoke.health().linkFault);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.alarm.fireStatus());
  TEST_ASSERT_TRUE(r.alarm.outputs().buzzer);
  r.alarm.mute();
  r.alarm.onGatewayHeartbeat(30000);
  const char clear[] = "{\"id\":1,\"method\":\"setAlarm\",\"params\":{\"buzzerStatus\":false,\"ledStatus\":false}}";
  char ack[128];
  AlarmCommand command(clear, sizeof clear - 1, 32);
  TEST_ASSERT_TRUE(command.apply(r.alarm));
  TEST_ASSERT_TRUE(command.writeAck(r.alarm.outputs(), ack, sizeof ack));
  TEST_ASSERT_EQUAL_STRING("{\"id\":1,\"success\":true,\"buzzerStatus\":false,\"ledStatus\":true}", ack);
  TEST_ASSERT_TRUE(r.alarm.muted());
  r.edge = 30000;
  r.window(kLow);
  r.window(kLow);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.alarm.fireStatus());
  TEST_ASSERT_FALSE(r.alarm.outputs().buzzer);
  r.window(kLow);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
  TEST_ASSERT_FALSE(r.alarm.outputs().led);
}

void test_sender_reboot_restarts_evidence_and_rejects_the_retired_boot() {
  Rig r;
  r.window(kHigh);
  r.window(kHigh);
  auto restarted = r.frame(kHigh, "89abcdef");
  restarted.seq = 0;
  TEST_ASSERT_TRUE(r.smoke.accept(restarted, kGeneration, 11000, 11000));
  TEST_ASSERT_FALSE(r.smoke.accept(r.frame(kHigh), kGeneration, 12000, 12000));
  r.smoke.tick(15000);
  r.smoke.tick(15001);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
  TEST_ASSERT_FALSE(r.smoke.health().linkFault);
}

void test_rotation_restarts_evidence_and_fences_queued_old_generation() {
  Rig r;
  r.window(kHigh);
  r.window(kHigh);
  const auto queued = r.frame(kHigh);
  r.smoke.install(kGeneration + 1);
  TEST_ASSERT_TRUE(r.smoke.health().linkFault);
  TEST_ASSERT_FALSE(r.smoke.accept(queued, kGeneration, 11000, 12000));
  auto rotated = queued;
  rotated.seq = 1;  // Same boot identity as the old stream, restarted sequence accepted here.
  TEST_ASSERT_TRUE(r.smoke.accept(rotated, kGeneration + 1, 12001, 12001));
  TEST_ASSERT_FALSE(r.smoke.accept(queued, kGeneration, 12002, 12002));
  r.smoke.tick(15000);
  r.smoke.tick(15001);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
}

void test_aht_expires_at_30_seconds_across_wrap_without_invalidating_smoke() {
  const char fresh[] = "{\"v\":1,\"boot\":\"01234567\",\"seq\":1,\"ms\":250,\"smoke\":450,"
                       "\"ahtMs\":4294937547,\"temperature\":30,\"humidity\":50}";
  const char stale[] = "{\"v\":1,\"boot\":\"01234567\",\"seq\":2,\"ms\":250,\"smoke\":450,"
                       "\"ahtMs\":4294937546,\"temperature\":30,\"humidity\":50}";
  rx::Frame frame;
  TEST_ASSERT_EQUAL(rx::Reject::None, decodePeerFrame(fresh, sizeof fresh - 1, frame));
  TEST_ASSERT_TRUE(frame.hasAht);
  TEST_ASSERT_EQUAL(rx::Reject::None, decodePeerFrame(stale, sizeof stale - 1, frame));
  TEST_ASSERT_FALSE(frame.hasAht);
  TEST_ASSERT_TRUE(frame.hasSmoke);
  TEST_ASSERT_EQUAL_INT(kHigh, frame.smokeMv);
}

void test_multiple_frames_in_one_window_are_only_one_decision_across_wrap() {
  constexpr uint32_t boot = 0xfffff000u;
  Rig r(boot);
  r.edge = boot + 20000;
  r.smoke.tick(r.edge);
  TEST_ASSERT_FALSE(r.alarm.gatewayOnline(r.edge));
  for (uint32_t offset = 1000; offset < kWindowMs; offset += 1000) {
    r.receive(kHigh, r.edge + offset);
    r.smoke.tick(r.edge + offset);
    TEST_ASSERT_FALSE(r.alarm.outputs().buzzer);
  }
  r.edge += kWindowMs;
  r.smoke.tick(r.edge);
  r.window(kHigh);
  TEST_ASSERT_EQUAL(FireStatus::Normal, r.alarm.fireStatus());
  r.window(kHigh);
  TEST_ASSERT_EQUAL(FireStatus::LocalAlarm, r.alarm.fireStatus());
}
}  // namespace

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_delivery_evidence_ignores_duplicates_and_repeated_conversions);
  RUN_TEST(test_healthy_peer_raises_local_alarm_at_heartbeat_boundary);
  RUN_TEST(test_exact_peer_timeout_discards_highs_even_with_recovery_before_decision);
  RUN_TEST(test_a_fault_between_windows_cannot_hide_behind_recovery);
  RUN_TEST(test_saturation_counts_as_high_and_stops_recovery);
  RUN_TEST(test_fault_frames_keep_contact_replays_and_stale_queue_do_not);
  RUN_TEST(test_silence_does_not_clear_alarm_or_undo_mute_on_gateway_return);
  RUN_TEST(test_sender_reboot_restarts_evidence_and_rejects_the_retired_boot);
  RUN_TEST(test_rotation_restarts_evidence_and_fences_queued_old_generation);
  RUN_TEST(test_aht_expires_at_30_seconds_across_wrap_without_invalidating_smoke);
  RUN_TEST(test_multiple_frames_in_one_window_are_only_one_decision_across_wrap);
  return UNITY_END();
}
