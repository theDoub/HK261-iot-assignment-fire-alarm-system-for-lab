// Host tests for the frozen v1 decoder and session gate, including bytes from the sender patch.
// No hardware, broker or network is involved.

#include <cstdio>
#include <cstring>
#include <initializer_list>

#include <unity.h>

#include <fire-snapshot.h>
#include <frame_v1.h>
#include <peer_session.h>
#include <records.h>

namespace {

constexpr char kBoot[] = "7ab032cf";
constexpr char kNextBoot[] = "00112233";

rx::Reject parseText(const char* text, rx::Frame& f) {
  return rx::parseFrameV1(text, std::strlen(text), f);
}

rx::Reject parseBytes(const char* data, size_t len, rx::Frame& f) {
  return rx::parseFrameV1(data, len, f);
}

void assertReject(rx::Reject expected, const char* text) {
  rx::Frame f;
  TEST_ASSERT_EQUAL(static_cast<int>(expected), static_cast<int>(parseText(text, f)));
}

rx::Frame decodeOk(const char* text) {
  rx::Frame f;
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::None), static_cast<int>(parseText(text, f)));
  return f;
}

// A healthy snapshot with a fresh AHT conversion.
void snapshot(char* out, size_t cap, const char* boot, uint32_t seq, uint32_t ahtMs) {
  std::snprintf(out, cap,
                "{\"v\":1,\"boot\":\"%s\",\"seq\":%lu,\"ms\":%lu,\"smoke\":420,"
                "\"ahtMs\":%lu,\"temperature\":31.5,\"humidity\":55.0}",
                boot, (unsigned long)seq, (unsigned long)(42000 + seq), (unsigned long)ahtMs);
}

// The same snapshot with the AHT channel omitted because no conversion succeeded.
void snapshotNoAht(char* out, size_t cap, const char* boot, uint32_t seq) {
  std::snprintf(out, cap,
                "{\"v\":1,\"boot\":\"%s\",\"seq\":%lu,\"ms\":%lu,\"smoke\":420}", boot,
                (unsigned long)seq, (unsigned long)(42000 + seq));
}

void faultFrame(char* out, size_t cap, const char* boot, uint32_t seq, const char* fault) {
  std::snprintf(out, cap,
                "{\"v\":1,\"boot\":\"%s\",\"seq\":%lu,\"ms\":%lu,\"smokeFault\":\"%s\"}", boot,
                (unsigned long)seq, (unsigned long)(42000 + seq), fault);
}

void acceptOk(rx::PeerSession& s, const rx::Frame& f, uint32_t atMs, bool* ahtNew = nullptr) {
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::None),
                    static_cast<int>(s.accept(f, atMs, ahtNew)));
}

uint32_t rejectCount(const rx::PeerSession& s, rx::Reject r) {
  return s.counters().rejects[static_cast<size_t>(r)];
}

}  // namespace

// --- decoder: accepted shapes ---------------------------------------------------------------

void test_accepts_reference_frame() {
  const char* text =
      "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":42,\"ms\":42000,\"smoke\":420,\"ahtMs\":40000,"
      "\"temperature\":31.5,\"humidity\":55.0}";
  const rx::Frame f = decodeOk(text);
  TEST_ASSERT_EQUAL_STRING(kBoot, f.boot);
  TEST_ASSERT_EQUAL_UINT32(42, f.seq);
  TEST_ASSERT_EQUAL_UINT32(42000, f.ms);
  TEST_ASSERT_TRUE(f.hasSmoke);
  TEST_ASSERT_EQUAL_INT32(420, f.smokeMv);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::SmokeFault::None), static_cast<int>(f.fault));
  TEST_ASSERT_TRUE(f.hasAht);
  TEST_ASSERT_EQUAL_UINT32(40000, f.ahtMs);
  TEST_ASSERT_EQUAL_FLOAT(31.5f, f.temperature);
  TEST_ASSERT_EQUAL_FLOAT(55.0f, f.humidity);
}

void test_accepts_smoke_only_at_minimum_mv() {
  const rx::Frame f = decodeOk("{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1000,\"smoke\":1}");
  TEST_ASSERT_TRUE(f.hasSmoke);
  TEST_ASSERT_EQUAL_INT32(1, f.smokeMv);
  TEST_ASSERT_FALSE(f.hasAht);
}

void test_accepts_each_fault_code_without_smoke() {
  struct Case {
    const char* text;
    rx::SmokeFault fault;
  };
  const Case cases[] = {
      {"{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1000,\"smokeFault\":\"warming\"}",
       rx::SmokeFault::Warming},
      {"{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1000,\"smokeFault\":\"invalid\"}",
       rx::SmokeFault::Invalid},
      {"{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1000,\"smokeFault\":\"saturated\"}",
       rx::SmokeFault::Saturated},
  };
  for (const Case& c : cases) {
    const rx::Frame f = decodeOk(c.text);
    TEST_ASSERT_FALSE(f.hasSmoke);
    TEST_ASSERT_EQUAL(static_cast<int>(c.fault), static_cast<int>(f.fault));
    TEST_ASSERT_FALSE(f.hasAht);
  }
}

void test_highest_legal_field_width_stays_within_budget() {
  char text[320];
  const int n = std::snprintf(
      text, sizeof text,
      "{\"v\":1,\"boot\":\"ffffffff\",\"seq\":4294967295,\"ms\":4294967295,"
      "\"smoke\":3099,\"ahtMs\":4294967295,\"temperature\":-1234567.5,"
      "\"humidity\":1234567.5}");
  TEST_ASSERT_GREATER_THAN_INT(0, n);
  TEST_ASSERT_TRUE((size_t)n <= rx::kMaxFrameBytes);
  const rx::Frame f = decodeOk(text);
  TEST_ASSERT_EQUAL_UINT32(0xFFFFFFFFu, f.seq);
  TEST_ASSERT_EQUAL_UINT32(0xFFFFFFFFu, f.ms);
  TEST_ASSERT_EQUAL_INT32(3099, f.smokeMv);
  TEST_ASSERT_EQUAL_UINT32(0xFFFFFFFFu, f.ahtMs);
}

void test_exact_250_byte_frame_is_accepted_and_251_rejected() {
  char buf[320];
  int n = std::snprintf(buf, sizeof buf,
                        "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":42,\"ms\":42000,\"smoke\":420,"
                        "\"ahtMs\":40000,\"temperature\":31.5,\"humidity\":55.0,\"pad\":\"");
  TEST_ASSERT_GREATER_THAN_INT(0, n);
  while (n < 248) buf[n++] = 'a';  // unknown keys are ignored; only the length matters here
  buf[n++] = '"';
  buf[n++] = '}';
  buf[n] = '\0';
  TEST_ASSERT_EQUAL_INT(250, n);

  rx::Frame f;
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::None),
                    static_cast<int>(parseBytes(buf, static_cast<size_t>(n), f)));
  TEST_ASSERT_TRUE(f.hasSmoke);

  buf[n] = ' ';  // one byte of padding past the contract ceiling
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::Oversize),
                    static_cast<int>(parseBytes(buf, static_cast<size_t>(n) + 1, f)));
}

// --- decoder: rejections ---------------------------------------------------------------------

void test_rejects_empty_and_missing_buffer() {
  rx::Frame f;
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::Empty),
                    static_cast<int>(rx::parseFrameV1(nullptr, 0, f)));
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::Empty),
                    static_cast<int>(parseBytes("", 0, f)));
}

void test_rejects_malformed_input() {
  assertReject(rx::Reject::Malformed, "{\"v\":1,\"boot\":\"7ab032cf\"");
  assertReject(rx::Reject::Malformed,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1}trailing");
  assertReject(rx::Reject::Malformed,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1}"
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":2,\"ms\":2}");
  assertReject(rx::Reject::Malformed, "[1,2,3]");
  assertReject(rx::Reject::Malformed, "42");
  assertReject(rx::Reject::Malformed, "not json");

  // The contract has no terminating NUL; a buffer that carries one is not a valid frame.
  const char text[] = "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1}";
  rx::Frame f;
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::Malformed),
                    static_cast<int>(parseBytes(text, sizeof text, f)));
}

void test_rejects_unknown_version() {
  assertReject(rx::Reject::Version, "{\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Version,
               "{\"v\":2,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Version,
               "{\"v\":0,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Version,
               "{\"v\":\"1\",\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Version,
               "{\"v\":1.0,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Version, "{}");
}

void test_rejects_bad_boot_id() {
  assertReject(rx::Reject::Boot, "{\"v\":1,\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Boot, "{\"v\":1,\"boot\":\"7AB032CF\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Boot, "{\"v\":1,\"boot\":\"7ab032c\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Boot, "{\"v\":1,\"boot\":\"7ab032cff\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Boot, "{\"v\":1,\"boot\":\"7ab032cg\",\"seq\":1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Boot, "{\"v\":1,\"boot\":42,\"seq\":1,\"ms\":1,\"smoke\":1}");
}

void test_rejects_invalid_numbers() {
  // Required counters, with a valid smoke channel so only the counter can fail.
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"smoke\":1}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":-1,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":4294967296,\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":\"1\",\"ms\":1,\"smoke\":1}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1.5,\"ms\":1,\"smoke\":1}");

  // The sender only puts an integer in the usable mV range on the wire.
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":0}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":3100}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":-1}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":420.5}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":\"420\"}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":3000000000}");

  // AHT timestamp and values must be numbers.
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":-1,\"temperature\":31.5,\"humidity\":55.0}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":\"40000\",\"temperature\":31.5,\"humidity\":55.0}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":40000,\"temperature\":\"31.5\",\"humidity\":55.0}");
  assertReject(rx::Reject::Number,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":40000,\"temperature\":31.5,\"humidity\":1e400}");
}

void test_rejects_channel_mismatch() {
  // Exactly one smoke channel, and it must be usable.
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":420,"
               "\"smokeFault\":\"invalid\"}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smokeFault\":\"ok\"}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smokeFault\":1}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smokeFault\":null}");

  // AHT values and timestamp travel together or not at all.
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":40000}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"temperature\":31.5,\"humidity\":55.0}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":40000,\"temperature\":31.5}");
  assertReject(rx::Reject::Channel,
               "{\"v\":1,\"boot\":\"7ab032cf\",\"seq\":1,\"ms\":1,\"smoke\":1,"
               "\"ahtMs\":40000,\"temperature\":null,\"humidity\":55.0}");
}

void test_reject_names_are_stable() {
  TEST_ASSERT_EQUAL_STRING("", rx::rejectName(rx::Reject::None));
  TEST_ASSERT_EQUAL_STRING("empty", rx::rejectName(rx::Reject::Empty));
  TEST_ASSERT_EQUAL_STRING("oversize", rx::rejectName(rx::Reject::Oversize));
  TEST_ASSERT_EQUAL_STRING("malformed", rx::rejectName(rx::Reject::Malformed));
  TEST_ASSERT_EQUAL_STRING("version", rx::rejectName(rx::Reject::Version));
  TEST_ASSERT_EQUAL_STRING("boot", rx::rejectName(rx::Reject::Boot));
  TEST_ASSERT_EQUAL_STRING("number", rx::rejectName(rx::Reject::Number));
  TEST_ASSERT_EQUAL_STRING("channel", rx::rejectName(rx::Reject::Channel));
  TEST_ASSERT_EQUAL_STRING("peer", rx::rejectName(rx::Reject::Peer));
  TEST_ASSERT_EQUAL_STRING("duplicate", rx::rejectName(rx::Reject::Duplicate));
  TEST_ASSERT_EQUAL_STRING("outOfOrder", rx::rejectName(rx::Reject::OutOfOrder));
  TEST_ASSERT_EQUAL_STRING("staleBoot", rx::rejectName(rx::Reject::StaleBoot));
  TEST_ASSERT_EQUAL_STRING("queueFull", rx::rejectName(rx::Reject::QueueFull));
  TEST_ASSERT_EQUAL_STRING("warming", rx::smokeFaultName(rx::SmokeFault::Warming));
  TEST_ASSERT_EQUAL_STRING("invalid", rx::smokeFaultName(rx::SmokeFault::Invalid));
  TEST_ASSERT_EQUAL_STRING("saturated", rx::smokeFaultName(rx::SmokeFault::Saturated));
  TEST_ASSERT_EQUAL_STRING("", rx::smokeFaultName(rx::SmokeFault::None));
}

// --- ordering gate: duplicates, late frames, reboot, wrap, stale AHT ---------------------------

void test_duplicate_sequence_is_counted_once() {
  char text[192];
  snapshot(text, sizeof text, kBoot, 42, 40000);
  const rx::Frame f = decodeOk(text);
  rx::PeerSession s;
  bool ahtNew = false;
  acceptOk(s, f, 1000, &ahtNew);
  TEST_ASSERT_TRUE(ahtNew);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::Duplicate),
                    static_cast<int>(s.accept(f, 1500, &ahtNew)));
  TEST_ASSERT_FALSE(ahtNew);
  TEST_ASSERT_EQUAL_UINT32(1, s.counters().accepted);
  TEST_ASSERT_EQUAL_UINT32(1, s.counters().boots);
  TEST_ASSERT_EQUAL_UINT32(1, rejectCount(s, rx::Reject::Duplicate));
  // The duplicate is not contact: the last accepted arrival still owns peer age.
  TEST_ASSERT_EQUAL_UINT32(1000, s.lastAcceptMs());
}

void test_late_frame_is_rejected_then_stream_recovers() {
  char text[192];
  rx::PeerSession s;
  snapshot(text, sizeof text, kBoot, 5, 40000);
  acceptOk(s, decodeOk(text), 1000);
  snapshot(text, sizeof text, kBoot, 4, 40000);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::OutOfOrder),
                    static_cast<int>(s.accept(decodeOk(text), 2000)));
  TEST_ASSERT_EQUAL_UINT32(1, rejectCount(s, rx::Reject::OutOfOrder));
  snapshot(text, sizeof text, kBoot, 6, 40000);
  acceptOk(s, decodeOk(text), 3000);
  TEST_ASSERT_EQUAL_UINT32(1, s.counters().boots);
}

void test_sequence_wrap_accepts_new_frames_and_rejects_late_ones() {
  const uint32_t order[] = {0xFFFFFFFEu, 0xFFFFFFFFu, 0u, 1u};
  char text[192];
  rx::PeerSession s;
  for (const uint32_t seq : order) {
    snapshot(text, sizeof text, kBoot, seq, 40000);
    acceptOk(s, decodeOk(text), 1000 + seq);
  }
  TEST_ASSERT_EQUAL_UINT32(4, s.counters().accepted);

  snapshot(text, sizeof text, kBoot, 0xFFFFFFFFu, 40000);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::OutOfOrder),
                    static_cast<int>(s.accept(decodeOk(text), 9000)));
  snapshot(text, sizeof text, kBoot, 2u, 40000);
  acceptOk(s, decodeOk(text), 10000);
}

void test_reboot_resets_history_and_rejects_the_previous_boot() {
  char text[192];
  rx::PeerSession s;
  snapshot(text, sizeof text, kBoot, 100, 40000);
  acceptOk(s, decodeOk(text), 1000);
  snapshot(text, sizeof text, kBoot, 101, 41000);
  acceptOk(s, decodeOk(text), 2000);

  // A new boot starts its own sequence space, so a small seq is not "late".
  snapshot(text, sizeof text, kNextBoot, 0, 50000);
  acceptOk(s, decodeOk(text), 3000);
  TEST_ASSERT_EQUAL_UINT32(2, s.counters().boots);

  // The replaced boot is still running somewhere and must not revive history.
  snapshot(text, sizeof text, kBoot, 102, 42000);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::StaleBoot),
                    static_cast<int>(s.accept(decodeOk(text), 4000)));
  TEST_ASSERT_EQUAL_UINT32(1, rejectCount(s, rx::Reject::StaleBoot));

  snapshot(text, sizeof text, kNextBoot, 1, 50000);
  acceptOk(s, decodeOk(text), 5000);
}

void test_repeated_aht_timestamp_is_not_a_new_measurement() {
  char text[192];
  rx::PeerSession s;
  bool ahtNew = false;

  snapshot(text, sizeof text, kBoot, 1, 40000);
  acceptOk(s, decodeOk(text), 1000, &ahtNew);
  TEST_ASSERT_TRUE(ahtNew);

  snapshot(text, sizeof text, kBoot, 2, 40000);
  acceptOk(s, decodeOk(text), 2000, &ahtNew);
  TEST_ASSERT_FALSE(ahtNew);
  snapshot(text, sizeof text, kBoot, 3, 40000);
  acceptOk(s, decodeOk(text), 3000, &ahtNew);
  TEST_ASSERT_FALSE(ahtNew);
  TEST_ASSERT_EQUAL_UINT32(1, s.counters().ahtUpdates);

  // A smoke-only snapshot has no AHT timestamp and changes nothing.
  snapshotNoAht(text, sizeof text, kBoot, 4);
  acceptOk(s, decodeOk(text), 4000, &ahtNew);
  TEST_ASSERT_FALSE(ahtNew);
  TEST_ASSERT_EQUAL_UINT32(1, s.counters().ahtUpdates);

  snapshot(text, sizeof text, kBoot, 5, 41000);
  acceptOk(s, decodeOk(text), 5000, &ahtNew);
  TEST_ASSERT_TRUE(ahtNew);
  TEST_ASSERT_EQUAL_UINT32(2, s.counters().ahtUpdates);
  TEST_ASSERT_EQUAL_UINT32(5, s.counters().accepted);
}

void test_aht_freshness_restarts_after_reboot() {
  char text[192];
  rx::PeerSession s;
  bool ahtNew = false;
  snapshot(text, sizeof text, kBoot, 1, 40000);
  acceptOk(s, decodeOk(text), 1000, &ahtNew);
  TEST_ASSERT_TRUE(ahtNew);

  // The same timestamp on the other side of a reboot is a new conversion, not a repeat.
  snapshot(text, sizeof text, kNextBoot, 0, 40000);
  acceptOk(s, decodeOk(text), 2000, &ahtNew);
  TEST_ASSERT_TRUE(ahtNew);
  TEST_ASSERT_EQUAL_UINT32(2, s.counters().ahtUpdates);
}

void test_fault_only_frames_keep_the_peer_live() {
  char text[192];
  rx::PeerSession s;
  TEST_ASSERT_FALSE(s.peerSeen());
  TEST_ASSERT_EQUAL_UINT32(0, s.peerAgeMs(5000));
  TEST_ASSERT_FALSE(s.peerLive(5000));

  snapshot(text, sizeof text, kBoot, 1, 40000);
  acceptOk(s, decodeOk(text), 1000);
  TEST_ASSERT_TRUE(s.peerLive(5999));
  TEST_ASSERT_FALSE(s.peerLive(6000));
  TEST_ASSERT_EQUAL_UINT32(5000, s.peerAgeMs(6000));

  faultFrame(text, sizeof text, kBoot, 2, "invalid");
  acceptOk(s, decodeOk(text), 7000);
  TEST_ASSERT_TRUE(s.peerLive(7000));
  TEST_ASSERT_TRUE(s.peerLive(11999));
  TEST_ASSERT_FALSE(s.peerLive(12000));

  // A frame from the wrong channel counts as a sensor problem, not lost radio contact.
  faultFrame(text, sizeof text, kBoot, 3, "saturated");
  const rx::Frame f = decodeOk(text);
  acceptOk(s, f, 8000);
  TEST_ASSERT_FALSE(f.hasSmoke);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::SmokeFault::Saturated),
                    static_cast<int>(f.fault));
}

void test_reject_counters_accumulate() {
  char text[192];
  rx::PeerSession s;
  snapshot(text, sizeof text, kBoot, 1, 40000);
  const rx::Frame f = decodeOk(text);
  acceptOk(s, f, 1000);
  TEST_ASSERT_EQUAL(static_cast<int>(rx::Reject::Duplicate), static_cast<int>(s.accept(f, 1100)));
  s.noteRejects(rx::Reject::Peer, 2);
  s.noteRejects(rx::Reject::QueueFull);
  s.noteRejects(rx::Reject::None, 5);  // None is not a rejection
  TEST_ASSERT_EQUAL_UINT32(2, rejectCount(s, rx::Reject::Peer));
  TEST_ASSERT_EQUAL_UINT32(1, rejectCount(s, rx::Reject::QueueFull));
  TEST_ASSERT_EQUAL_UINT32(1, s.counters().accepted);
}

// --- records ---------------------------------------------------------------------------------

void test_rx_record_lines() {
  char text[192];
  char out[192];
  snapshot(text, sizeof text, kBoot, 42, 40000);
  const rx::Frame f = decodeOk(text);
  TEST_ASSERT_TRUE(rx::formatRxRecord(f, 1234, 1000, true, out, sizeof out));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "{\"ev\":\"rx\",\"at\":1234,\"boot\":\"7ab032cf\""));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"seq\":42"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ms\":42042"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"gapMs\":1000"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"smoke\":420"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ahtMs\":40000"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ahtNew\":true"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"temperature\":31.50"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"humidity\":55.00"));

  faultFrame(text, sizeof text, kBoot, 43, "invalid");
  const rx::Frame ff = decodeOk(text);
  TEST_ASSERT_TRUE(rx::formatRxRecord(ff, 2234, 1000, false, out, sizeof out));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ms\":42043"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"smokeFault\":\"invalid\""));
  TEST_ASSERT_NULL(std::strstr(out, "\"smoke\":"));
  TEST_ASSERT_NULL(std::strstr(out, "\"ahtMs\""));

  char tiny[24];
  TEST_ASSERT_FALSE(rx::formatRxRecord(f, 1234, 1000, true, tiny, sizeof tiny));
  TEST_ASSERT_FALSE(rx::formatRxRecord(f, 1234, 1000, true, out, 1));
}

void test_stats_record_line() {
  char text[192];
  char out[768];
  rx::PeerSession s;
  snapshot(text, sizeof text, kBoot, 1, 40000);
  acceptOk(s, decodeOk(text), 1000);
  s.noteRejects(rx::Reject::Peer, 2);

  TEST_ASSERT_TRUE(rx::formatStatsRecord(s, 60000, "up", "up", 0, out, sizeof out));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ev\":\"stats\",\"at\":60000,\"ch\":null"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"wifi\":\"up\",\"radio\":\"up\""));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"peer\":\"missing\""));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"peerAgeMs\":59000"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"accepted\":1"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"boots\":1"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ahtUpdates\":1"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"peer\":2"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"duplicate\":0"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"queueFull\":0"));

  TEST_ASSERT_TRUE(rx::formatStatsRecord(s, 2000, "up", "up", 6, out, sizeof out));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"ch\":6"));
  TEST_ASSERT_NOT_NULL(std::strstr(out, "\"peer\":\"ok\""));

  char tiny[16];
  TEST_ASSERT_FALSE(rx::formatStatsRecord(s, 2000, "up", "up", 6, tiny, sizeof tiny));
}

rx::Frame decodeSender(const FireSnapshot& snapshot, bool hasAht) {
  char bytes[251];
  const int len = snapshot.encode(bytes, true, hasAht);
  TEST_ASSERT_GREATER_THAN_INT(0, len);
  TEST_ASSERT_LESS_OR_EQUAL_INT(rx::kMaxFrameBytes, len);
  rx::Frame f;
  TEST_ASSERT_TRUE(rx::parseFrameV1(bytes, len, f) == rx::Reject::None);
  return f;
}

void test_sender_mv_faults_preserve_fresh_aht() {
  FireBatch batch;
  FireWarmup warmup;
  const auto decode = [&](uint32_t now) {
    FireSnapshot snap(0xffffffffu, 0xffffffffu, now, batch, warmup.update(now, batch));
    snap.ahtMs = now;
    snap.temperature = -40.0f;
    snap.humidity = 100.0f;
    const rx::Frame f = decodeSender(snap, snap.fresh(snap.ms));
    TEST_ASSERT_EQUAL_STRING("ffffffff", f.boot);
    TEST_ASSERT_EQUAL_UINT32(0xffffffffu, f.seq);
    TEST_ASSERT_TRUE(f.hasAht);
    TEST_ASSERT_EQUAL_UINT32(now, f.ahtMs);
    TEST_ASSERT_EQUAL_FLOAT(-40.0f, f.temperature);
    TEST_ASSERT_EQUAL_FLOAT(100.0f, f.humidity);
    return f;
  };

  batch.add(0, 3099);
  batch.add(100, 0);
  batch.add(100, -1);
  const auto invalid = decode(1000);
  TEST_ASSERT_FALSE(invalid.hasSmoke);
  TEST_ASSERT_TRUE(invalid.fault == rx::SmokeFault::Invalid);

  batch.add(4094, 3099);
  const auto warming = decode(2000);
  TEST_ASSERT_FALSE(warming.hasSmoke);
  TEST_ASSERT_TRUE(warming.fault == rx::SmokeFault::Warming);
  TEST_ASSERT_TRUE(decode(301999).fault == rx::SmokeFault::Warming);
  const auto usable = decode(302000);
  TEST_ASSERT_TRUE(usable.hasSmoke);
  TEST_ASSERT_EQUAL_INT32(3099, usable.smokeMv);

  for (const bool clipRaw : {false, true}) {
    auto saved = batch;
    batch.add(clipRaw ? 4095 : 4094, clipRaw ? 0 : 3100);
    const auto saturated = decode(303000);
    TEST_ASSERT_FALSE(saturated.hasSmoke);
    TEST_ASSERT_TRUE(saturated.fault == rx::SmokeFault::Saturated);
    batch = saved;
  }
}

void test_sender_preserves_fractional_aht_and_smoke() {
  FireBatch batch;
  batch.add(2000, 2189);
  FireSnapshot snap(0x1edf21de, 55, 103123, batch, false);
  snap.ahtMs = 97052;
  snap.temperature = -0.046f;
  snap.humidity = 43.099f;
  const auto wire = decodeSender(snap, true);
  TEST_ASSERT_TRUE(wire.hasAht && wire.hasSmoke);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, -0.05f, wire.temperature);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 43.10f, wire.humidity);
  TEST_ASSERT_EQUAL_INT32(2189, wire.smokeMv);
}

void test_sender_aht_expiry_boundary_with_and_without_clock_wrap() {
  FireBatch batch;
  batch.add(800, 420);
  for (const uint32_t conversion : {40000u, 0xfffffff0u}) {
    for (const uint32_t age : {29999u, 30000u, 30001u, 0xffffffffu}) {
      FireSnapshot snap(0x7ab032cf, 42, conversion + age, batch, false);
      snap.ahtMs = conversion;
      snap.temperature = 31.5f;
      snap.humidity = 55.0f;
      const bool fresh = age < 30000u;
      TEST_ASSERT_EQUAL(fresh, snap.fresh(snap.ms));
      const auto wire = decodeSender(snap, snap.fresh(snap.ms));
      TEST_ASSERT_EQUAL(fresh, wire.hasAht);
      TEST_ASSERT_EQUAL_INT32(420, wire.smokeMv);

      // Drive the receiver with the actual serializer even if a sender forgot its age gate.
      const auto forced = decodeSender(snap, true);
      TEST_ASSERT_EQUAL(fresh, forced.hasAht);
      TEST_ASSERT_TRUE(forced.hasSmoke);
      TEST_ASSERT_EQUAL_INT32(420, forced.smokeMv);
      if (fresh) TEST_ASSERT_EQUAL_UINT32(conversion, forced.ahtMs);
    }
  }
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_accepts_reference_frame);
  RUN_TEST(test_accepts_smoke_only_at_minimum_mv);
  RUN_TEST(test_sender_mv_faults_preserve_fresh_aht);
  RUN_TEST(test_sender_preserves_fractional_aht_and_smoke);
  RUN_TEST(test_sender_aht_expiry_boundary_with_and_without_clock_wrap);
  RUN_TEST(test_accepts_each_fault_code_without_smoke);
  RUN_TEST(test_highest_legal_field_width_stays_within_budget);
  RUN_TEST(test_exact_250_byte_frame_is_accepted_and_251_rejected);
  RUN_TEST(test_rejects_empty_and_missing_buffer);
  RUN_TEST(test_rejects_malformed_input);
  RUN_TEST(test_rejects_unknown_version);
  RUN_TEST(test_rejects_bad_boot_id);
  RUN_TEST(test_rejects_invalid_numbers);
  RUN_TEST(test_rejects_channel_mismatch);
  RUN_TEST(test_reject_names_are_stable);
  RUN_TEST(test_duplicate_sequence_is_counted_once);
  RUN_TEST(test_late_frame_is_rejected_then_stream_recovers);
  RUN_TEST(test_sequence_wrap_accepts_new_frames_and_rejects_late_ones);
  RUN_TEST(test_reboot_resets_history_and_rejects_the_previous_boot);
  RUN_TEST(test_repeated_aht_timestamp_is_not_a_new_measurement);
  RUN_TEST(test_aht_freshness_restarts_after_reboot);
  RUN_TEST(test_fault_only_frames_keep_the_peer_live);
  RUN_TEST(test_reject_counters_accumulate);
  RUN_TEST(test_rx_record_lines);
  RUN_TEST(test_stats_record_line);
  return UNITY_END();
}
