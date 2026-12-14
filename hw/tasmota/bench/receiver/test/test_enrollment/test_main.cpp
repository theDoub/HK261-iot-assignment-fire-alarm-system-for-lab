// Host tests for pair records and enrollment decisions: malformed storage, replay, interrupted
// rotation, idempotent re-delivery and unpaired operation. No hardware or broker is involved.

#include <cstdio>
#include <cstring>

#include <unity.h>

#include <enrollment.h>
#include <radio_session.h>

namespace {

constexpr char kLocalMac[] = "aabbccddeeff";
constexpr char kNonce[] = "0123456789abcdef0123456789abcdef";
constexpr char kOtherNonce[] = "fedcba9876543210fedcba9876543210";
constexpr char kPeerMac[] = "020000000001";

enroll::Record makeRecord(uint32_t generation, uint8_t channel, uint8_t seed) {
  enroll::Record r;
  r.generation = generation;
  r.channel = channel;
  for (int i = 0; i < 6; ++i) r.peer[i] = (uint8_t)(0x02 + i + seed);
  r.peer[0] = 0x02;
  for (int i = 0; i < 16; ++i) {
    r.pmk[i] = (uint8_t)(seed + i);
    r.lmk[i] = (uint8_t)(0x80 + seed + i);
  }
  return r;
}

void keyHex(const uint8_t key[16], char out[33]) {
  static const char hex[] = "0123456789abcdef";
  for (int i = 0; i < 16; ++i) {
    out[i * 2] = hex[key[i] >> 4];
    out[i * 2 + 1] = hex[key[i] & 0x0F];
  }
  out[32] = '\0';
}

void macHex(const uint8_t mac[6], char out[13]) {
  static const char hex[] = "0123456789abcdef";
  for (int i = 0; i < 6; ++i) {
    out[i * 2] = hex[mac[i] >> 4];
    out[i * 2 + 1] = hex[mac[i] & 0x0F];
  }
  out[12] = '\0';
}

int stageJson(char* out, size_t cap, const enroll::Record& r, const char* nonce = kNonce,
              const char* mac = kLocalMac) {
  char pmk[33];
  char lmk[33];
  char peer[13];
  keyHex(r.pmk, pmk);
  keyHex(r.lmk, lmk);
  macHex(r.peer, peer);
  return snprintf(out, cap,
                  "{\"v\":1,\"nonce\":\"%s\",\"mac\":\"%s\",\"action\":\"stage\","
                  "\"peer\":\"%s\",\"generation\":%lu,\"channel\":%u,\"pmk\":\"%s\","
                  "\"lmk\":\"%s\"}",
                  nonce, mac, peer, (unsigned long)r.generation, (unsigned)r.channel, pmk, lmk);
}

int activateJson(char* out, size_t cap, uint32_t generation, const char* nonce = kNonce,
                 const char* mac = kLocalMac) {
  return snprintf(out, cap,
                  "{\"v\":1,\"nonce\":\"%s\",\"mac\":\"%s\",\"generation\":%lu,"
                  "\"action\":\"activate\"}",
                  nonce, mac, (unsigned long)generation);
}

enroll::Config parseOk(const char* text) {
  enroll::Config cfg;
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::None),
                    static_cast<int>(enroll::parseConfig(text, std::strlen(text), cfg)));
  return cfg;
}

uint8_t localMac[6];

}  // namespace

void setUp() {
  TEST_ASSERT_TRUE(enroll::parseMac(kLocalMac, localMac));
}

void tearDown() {}

void test_record_roundtrip() {
  const enroll::Record r = makeRecord(7, 6, 1);
  uint8_t buf[enroll::kRecordBytes];
  TEST_ASSERT_EQUAL(enroll::kRecordBytes, enroll::encodeRecord(r, buf, sizeof buf));
  enroll::Record back;
  TEST_ASSERT_TRUE(enroll::decodeRecord(buf, sizeof buf, back));
  TEST_ASSERT_TRUE(enroll::sameRecord(r, back));
}

void test_record_rejects_corruption() {
  enroll::Record r = makeRecord(7, 6, 1);
  uint8_t buf[enroll::kRecordBytes];
  TEST_ASSERT_EQUAL(enroll::kRecordBytes, enroll::encodeRecord(r, buf, sizeof buf));

  uint8_t bad[enroll::kRecordBytes];
  enroll::Record back;

  std::memcpy(bad, buf, sizeof bad);
  bad[0] ^= 0xFF;  // magic
  TEST_ASSERT_FALSE(enroll::decodeRecord(bad, sizeof bad, back));

  std::memcpy(bad, buf, sizeof bad);
  bad[25] ^= 0x01;  // one key byte
  TEST_ASSERT_FALSE(enroll::decodeRecord(bad, sizeof bad, back));

  TEST_ASSERT_FALSE(enroll::decodeRecord(buf, sizeof buf - 1, back));  // truncated blob
}

void test_record_rejects_unusable_material() {
  enroll::Record r = makeRecord(1, 6, 1);
  TEST_ASSERT_TRUE(enroll::recordUsable(r));

  enroll::Record z = r;
  z.generation = 0;
  TEST_ASSERT_FALSE(enroll::recordUsable(z));

  z = r;
  std::memset(z.pmk, 0, sizeof z.pmk);
  TEST_ASSERT_FALSE(enroll::recordUsable(z));

  z = r;
  std::memcpy(z.lmk, z.pmk, sizeof z.pmk);
  TEST_ASSERT_FALSE(enroll::recordUsable(z));

  z = r;
  z.peer[0] |= 0x01;  // multicast
  TEST_ASSERT_FALSE(enroll::recordUsable(z));

  z = r;
  z.channel = 0;
  TEST_ASSERT_FALSE(enroll::recordUsable(z));
  z.channel = 14;
  TEST_ASSERT_FALSE(enroll::recordUsable(z));
}

void test_stage_parse_accepts_contract_message() {
  const enroll::Record r = makeRecord(3, 11, 2);
  char text[512];
  TEST_ASSERT_GREATER_THAN(0, stageJson(text, sizeof text, r));
  const enroll::Config cfg = parseOk(text);
  TEST_ASSERT_FALSE(cfg.activate);
  TEST_ASSERT_EQUAL_UINT32(3, cfg.generation);
  TEST_ASSERT_EQUAL_STRING(kNonce, cfg.nonce);
  TEST_ASSERT_TRUE(enroll::sameRecord(r, cfg.record));
}

void test_parse_rejects_malformed_and_replayed_fields() {
  const enroll::Record r = makeRecord(3, 6, 2);
  char text[512];
  enroll::Config cfg;

  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Malformed),
                    static_cast<int>(enroll::parseConfig("not json", 8, cfg)));
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Malformed),
                    static_cast<int>(enroll::parseConfig("", 0, cfg)));

  char big[enroll::kMaxConfigBytes + 1];
  std::memset(big, ' ', sizeof big);
  big[0] = '{';
  big[sizeof big - 1] = '\0';
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Oversize),
                    static_cast<int>(enroll::parseConfig(big, enroll::kMaxConfigBytes + 1, cfg)));

  stageJson(text, sizeof text, r);
  text[std::strlen(text) - 1] = '\0';  // drop closing brace
  TEST_ASSERT_NOT_EQUAL(static_cast<int>(enroll::Reject::None),
                        static_cast<int>(enroll::parseConfig(text, std::strlen(text), cfg)));

  stageJson(text, sizeof text, r, kNonce, kLocalMac);
  char* v = std::strstr(text, "\"v\":1");
  TEST_ASSERT_NOT_NULL(v);
  v[4] = '2';
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Version),
                    static_cast<int>(enroll::parseConfig(text, std::strlen(text), cfg)));

  // Uppercase MAC is not the literal contract spelling.
  char upper[512];
  stageJson(upper, sizeof upper, r, kNonce, "AABBCCDDEEFF");
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Mac),
                    static_cast<int>(enroll::parseConfig(upper, std::strlen(upper), cfg)));

  // Channel outside 1-13.
  const enroll::Record badChannel = makeRecord(3, 14, 2);
  stageJson(text, sizeof text, badChannel);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Channel),
                    static_cast<int>(enroll::parseConfig(text, std::strlen(text), cfg)));

  // Keys on activate are ambiguous and refused.
  snprintf(text, sizeof text,
           "{\"v\":1,\"nonce\":\"%s\",\"mac\":\"%s\",\"generation\":4,"
           "\"action\":\"activate\",\"pmk\":\"000102030405060708090a0b0c0d0e0f\"}",
           kNonce, kLocalMac);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Key),
                    static_cast<int>(enroll::parseConfig(text, std::strlen(text), cfg)));

  activateJson(text, sizeof text, 0);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Generation),
                    static_cast<int>(enroll::parseConfig(text, std::strlen(text), cfg)));
}

void test_decide_nonce_and_mac_binding() {
  const enroll::Record r = makeRecord(2, 6, 3);
  char text[512];
  stageJson(text, sizeof text, r);
  enroll::Config cfg = parseOk(text);
  enroll::Decision d = enroll::decide(cfg, localMac, kOtherNonce, nullptr, nullptr);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Nonce), static_cast<int>(d.reject));

  uint8_t otherMac[6];
  TEST_ASSERT_TRUE(enroll::parseMac("aabbccddee00", otherMac));
  stageJson(text, sizeof text, r);
  cfg = parseOk(text);
  d = enroll::decide(cfg, otherMac, kNonce, nullptr, nullptr);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Mac), static_cast<int>(d.reject));

  // The peer may not be this station itself.
  enroll::Record self = r;
  TEST_ASSERT_TRUE(enroll::parseMac(kLocalMac, self.peer));
  stageJson(text, sizeof text, self);
  cfg = parseOk(text);
  d = enroll::decide(cfg, localMac, kNonce, nullptr, nullptr);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Peer), static_cast<int>(d.reject));
}

void test_unpaired_stage_then_activate() {
  const enroll::Record r = makeRecord(1, 6, 4);
  char text[512];
  stageJson(text, sizeof text, r);
  enroll::Config cfg = parseOk(text);

  enroll::Decision d = enroll::decide(cfg, localMac, kNonce, nullptr, nullptr);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::Stage), static_cast<int>(d.plan));

  // Re-delivery of the identical stage is idempotent.
  d = enroll::decide(cfg, localMac, kNonce, nullptr, &r);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::AckStaged), static_cast<int>(d.plan));

  activateJson(text, sizeof text, 1);
  cfg = parseOk(text);
  d = enroll::decide(cfg, localMac, kNonce, nullptr, &r);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::Activate), static_cast<int>(d.plan));

  // After promotion a repeated activate only re-acks the active generation.
  d = enroll::decide(cfg, localMac, kNonce, &r, nullptr);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::AckActive), static_cast<int>(d.plan));
}

void test_same_generation_conflicts() {
  const enroll::Record active = makeRecord(5, 6, 5);
  const enroll::Record staged = makeRecord(6, 6, 6);
  char text[512];

  stageJson(text, sizeof text, active);
  enroll::Config cfg = parseOk(text);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::AckActive),
                    static_cast<int>(enroll::decide(cfg, localMac, kNonce, &active, &staged).plan));

  enroll::Record conflicting = active;
  conflicting.pmk[0] ^= 0xFF;
  stageJson(text, sizeof text, conflicting);
  cfg = parseOk(text);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Conflict),
                    static_cast<int>(enroll::decide(cfg, localMac, kNonce, &active, &staged).reject));

  stageJson(text, sizeof text, staged);
  cfg = parseOk(text);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::AckStaged),
                    static_cast<int>(enroll::decide(cfg, localMac, kNonce, &active, &staged).plan));
}

void test_replay_and_older_generation_rejected() {
  const enroll::Record active = makeRecord(5, 6, 7);
  const enroll::Record staged = makeRecord(6, 6, 8);
  const enroll::Record old = makeRecord(4, 6, 9);
  char text[512];

  stageJson(text, sizeof text, old);
  enroll::Config cfg = parseOk(text);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Older),
                    static_cast<int>(enroll::decide(cfg, localMac, kNonce, &active, &staged).reject));

  // A replayed activation from the previous generation cannot roll the pair back.
  activateJson(text, sizeof text, 4);
  cfg = parseOk(text);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::Older),
                    static_cast<int>(enroll::decide(cfg, localMac, kNonce, &active, &staged).reject));

  // An activation without a matching staged record is refused, never guessed.
  activateJson(text, sizeof text, 9);
  cfg = parseOk(text);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Reject::MissingStage),
                    static_cast<int>(enroll::decide(cfg, localMac, kNonce, &active, &staged).reject));
}

struct TestDisk {
  struct Blob {
    uint8_t bytes[enroll::kRecordBytes];
    size_t len = 0;

    void write(const enroll::Record& record) {
      len = enroll::encodeRecord(record, bytes, sizeof bytes);
    }

    enroll::Stored read(enroll::Record& record) const {
      if (len == 0) return enroll::Stored::Missing;
      return enroll::decodeRecord(bytes, len, record) ? enroll::Stored::Valid : enroll::Stored::Fault;
    }
  } active, staged, previous;

  bool marked = false;
  bool failErase = false;
  bool failActiveWrite = false;

  bool markInstalled() { return marked = true; }

  bool write(const char* key, const enroll::Record& record) {
    if (!std::strcmp(key, enroll::kKeyActive)) {
      if (failActiveWrite) return false;
      active.write(record);
    } else {
      previous.write(record);
    }
    return true;
  }

  bool remove(const char*) {
    if (failErase) return false;
    previous.len = 0;
    return true;
  }

  enroll::Installed reboot() const {
    enroll::Installed r;
    enroll::resolveStored(r, active.read(r.active), marked || previous.len != 0,
                          staged.read(r.staged));
    return r;
  }
};

void test_rotation_fences_queued_and_inflight_frames_even_with_the_same_mac() {
  const uint8_t mac[] = {2, 1, 2, 3, 4, 5};
  const uint8_t oldFrame[] = {'o'};
  const uint8_t freshFrame[] = {'n'};
  rx::RadioSession radio;
  TEST_ASSERT_TRUE(radio.replace(1, mac, [] { return true; }));
  const auto oldTicket = radio.ticket();
  rx::Frame sample;
  std::strcpy(sample.boot, "00000001");
  sample.seq = 8;
  sample.hasAht = true;
  sample.ahtMs = 6000;
  TEST_ASSERT_TRUE(radio.peer().accept(sample, 7000) == rx::Reject::None);
  TEST_ASSERT_TRUE(radio.push(oldTicket, mac, oldFrame, sizeof oldFrame, 8000) == rx::Reject::None);

  TEST_ASSERT_FALSE(radio.replace(2, mac, [&] {
    TEST_ASSERT_FALSE(radio.ready(1));
    TEST_ASSERT_FALSE(radio.ready(2));
    return false;
  }));
  TEST_ASSERT_FALSE(radio.ready(1));
  TEST_ASSERT_FALSE(radio.ready(2));
  TEST_ASSERT_FALSE(radio.peer().peerLive(8001));
  TEST_ASSERT_EQUAL_UINT32(0, radio.peer().peerAgeMs(8001));

  TEST_ASSERT_TRUE(radio.replace(2, mac, [&] {
    TEST_ASSERT_FALSE(radio.ready(2));
    return true;
  }));
  TEST_ASSERT_TRUE(radio.ready(2));
  radio.push(oldTicket, mac, oldFrame, sizeof oldFrame, 8000);
  TEST_ASSERT_TRUE(radio.push(radio.ticket(), mac, freshFrame, sizeof freshFrame, 9000) ==
                   rx::Reject::None);
  unsigned seen = 0;
  radio.drain([&](const char* data, size_t, uint32_t arrivalMs) {
    TEST_ASSERT_EQUAL_CHAR('n', data[0]);
    TEST_ASSERT_EQUAL_UINT32(0, radio.peer().peerAgeMs(arrivalMs));
    bool ahtNew = false;
    --sample.seq;  // Lower sequence and repeated ahtMs belong to the replacement session now.
    TEST_ASSERT_TRUE(radio.peer().accept(sample, arrivalMs, &ahtNew) == rx::Reject::None);
    TEST_ASSERT_TRUE(ahtNew);
    ++seen;
  });
  TEST_ASSERT_EQUAL_UINT(1, seen);

  // A same-generation radio restart does not make a duplicate measurement fresh again.
  TEST_ASSERT_TRUE(radio.replace(2, mac, [] { return true; }));
  TEST_ASSERT_TRUE(radio.peer().accept(sample, 10000) == rx::Reject::Duplicate);
}

void test_rebooted_generation_reacks_only_after_radio_recovery() {
  TestDisk disk;
  const auto old = makeRecord(1, 6, 10);
  const auto next = makeRecord(2, 6, 11);
  disk.active.write(old);
  disk.staged.write(next);
  TEST_ASSERT_TRUE(enroll::persistActivation(disk, &old, next) == enroll::ActivationWrite::Complete);
  const auto boot = disk.reboot();
  TEST_ASSERT_TRUE(boot.hasActive);
  TEST_ASSERT_FALSE(boot.hasStaged);
  rx::RadioSession radio;

  char text[512];
  activateJson(text, sizeof text, next.generation, kOtherNonce);
  const auto cfg = parseOk(text);
  TEST_ASSERT_TRUE(enroll::decide(cfg, localMac, kNonce, &boot.active, nullptr).reject ==
                   enroll::Reject::Nonce);
  const auto decision = enroll::decide(cfg, localMac, kOtherNonce, &boot.active, nullptr);
  TEST_ASSERT_TRUE(decision.plan == enroll::Plan::AckActive);
  TEST_ASSERT_FALSE(radio.ready(cfg.generation));
  TEST_ASSERT_FALSE(radio.replace(boot.active.generation, boot.active.peer, [] { return false; }));
  TEST_ASSERT_FALSE(radio.ready(cfg.generation));
  TEST_ASSERT_TRUE(radio.replace(boot.active.generation, boot.active.peer, [] { return true; }));
  TEST_ASSERT_TRUE(radio.ready(cfg.generation));
  TEST_ASSERT_FALSE(radio.ready(old.generation));
  const uint8_t packet[] = {'x'};
  TEST_ASSERT_TRUE(radio.push(radio.ticket(), old.peer, packet, sizeof packet, 1000) ==
                   rx::Reject::Peer);
}

void test_interrupted_stage_preserves_active() {
  TestDisk disk;
  const enroll::Record active = makeRecord(1, 6, 10);
  const enroll::Record staged = makeRecord(2, 11, 11);
  disk.active.write(active);
  disk.staged.write(staged);
  --disk.staged.len;
  auto r = disk.reboot();
  TEST_ASSERT_TRUE(r.hasActive);
  TEST_ASSERT_TRUE(enroll::sameRecord(active, r.active));
  TEST_ASSERT_FALSE(r.hasStaged);
  TEST_ASSERT_FALSE(r.activeFault);

  disk.staged.write(staged);
  r = disk.reboot();
  TEST_ASSERT_TRUE(r.hasStaged);
  TEST_ASSERT_TRUE(enroll::sameRecord(staged, r.staged));
  char text[512];
  stageJson(text, sizeof text, staged);
  auto d = enroll::decide(parseOk(text), localMac, kNonce, &r.active, &r.staged);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::AckStaged), static_cast<int>(d.plan));
  activateJson(text, sizeof text, staged.generation);
  d = enroll::decide(parseOk(text), localMac, kNonce, &r.active, &r.staged);
  TEST_ASSERT_EQUAL(static_cast<int>(enroll::Plan::Activate), static_cast<int>(d.plan));
}

void test_replacement_retires_previous_and_blocks_replay_after_reboot() {
  TestDisk disk;
  const enroll::Record retired = makeRecord(1, 6, 10);
  enroll::Record rotation = makeRecord(2, 6, 11);
  std::memcpy(rotation.peer, retired.peer, sizeof rotation.peer);
  const enroll::Record replacement = makeRecord(3, 11, 12);
  using enroll::ActivationWrite;
  disk.active.write(retired);
  TEST_ASSERT_TRUE(enroll::persistActivation(disk, &retired, rotation) == ActivationWrite::Complete);
  enroll::Record backup;
  TEST_ASSERT_TRUE(disk.previous.read(backup) == enroll::Stored::Valid);
  TEST_ASSERT_TRUE(enroll::sameRecord(retired, backup));

  disk.failErase = true;
  disk.staged.write(replacement);
  TEST_ASSERT_TRUE(enroll::persistActivation(disk, &rotation, replacement) == ActivationWrite::BackupFailed);
  TEST_ASSERT_TRUE(enroll::sameRecord(rotation, disk.reboot().active));
  disk.failErase = false;
  disk.failActiveWrite = true;
  TEST_ASSERT_TRUE(enroll::persistActivation(disk, &rotation, replacement) == ActivationWrite::ActiveFailed);
  auto r = disk.reboot();
  TEST_ASSERT_TRUE(r.hasStaged);
  TEST_ASSERT_TRUE(enroll::sameRecord(rotation, r.active));
  TEST_ASSERT_TRUE(enroll::sameRecord(replacement, r.staged));

  disk.failActiveWrite = false;
  TEST_ASSERT_TRUE(enroll::persistActivation(disk, &rotation, replacement) == ActivationWrite::Complete);
  TEST_ASSERT_TRUE(disk.previous.read(backup) == enroll::Stored::Missing);
  r = disk.reboot();
  TEST_ASSERT_TRUE(enroll::sameRecord(replacement, r.active));
  TEST_ASSERT_FALSE(r.hasStaged);  // a cut before deleting the now-obsolete stage
  char text[512];
  stageJson(text, sizeof text, rotation);
  auto reject = enroll::decide(parseOk(text), localMac, kNonce, &r.active, nullptr).reject;
  TEST_ASSERT_TRUE(reject == enroll::Reject::Older);
  activateJson(text, sizeof text, rotation.generation);
  reject = enroll::decide(parseOk(text), localMac, kNonce, &r.active, nullptr).reject;
  TEST_ASSERT_TRUE(reject == enroll::Reject::Older);

  disk.active.len = 0;  // even if NVS reports a damaged active key as absent
  r = disk.reboot();
  TEST_ASSERT_TRUE(r.activeFault);
  TEST_ASSERT_FALSE(r.hasActive);
  TEST_ASSERT_FALSE(r.hasStaged);
}

void test_corrupt_active_fails_closed_even_with_same_peer_backup() {
  TestDisk disk;
  const auto previous = makeRecord(4, 6, 13);
  auto active = previous;
  active.generation++;
  disk.active.write(active);
  disk.active.bytes[20] ^= 1;
  disk.previous.write(previous);
  disk.staged.write(makeRecord(6, 11, 14));
  for (int i = 0; i < 2; ++i) {
    const auto r = disk.reboot();
    TEST_ASSERT_TRUE(r.activeFault);
    TEST_ASSERT_FALSE(r.hasActive);
    TEST_ASSERT_FALSE(r.hasStaged);
    disk.active.len = 0;
  }
}

void test_fresh_storage_can_resume_first_stage() {
  TestDisk disk;
  auto r = disk.reboot();
  TEST_ASSERT_FALSE(r.hasActive);
  TEST_ASSERT_FALSE(r.hasStaged);
  TEST_ASSERT_FALSE(r.activeFault);
  const auto pending = makeRecord(1, 6, 11);
  disk.staged.write(pending);
  r = disk.reboot();
  TEST_ASSERT_FALSE(r.hasActive);
  TEST_ASSERT_TRUE(r.hasStaged);
  TEST_ASSERT_FALSE(r.activeFault);
  TEST_ASSERT_TRUE(enroll::persistActivation(disk, nullptr, r.staged) == enroll::ActivationWrite::Complete);
  r = disk.reboot();
  TEST_ASSERT_TRUE(enroll::sameRecord(pending, r.active));
  TEST_ASSERT_FALSE(r.hasStaged);
}

void test_hello_and_ack_formats() {
  char text[192];
  TEST_ASSERT_TRUE(enroll::formatHello(text, sizeof text, localMac, kNonce, 0));
  TEST_ASSERT_NOT_NULL(std::strstr(text, "\"mac\":\"aabbccddeeff\""));
  TEST_ASSERT_NOT_NULL(std::strstr(text, "\"generation\":0"));
  TEST_ASSERT_NOT_NULL(std::strstr(text, "\"nonce\":\"0123456789abcdef0123456789abcdef\""));

  TEST_ASSERT_TRUE(enroll::formatAck(text, sizeof text, kNonce, 6, "staged"));
  TEST_ASSERT_NOT_NULL(std::strstr(text, "\"state\":\"staged\""));
  TEST_ASSERT_NULL(std::strstr(text, "pmk"));
  TEST_ASSERT_NULL(std::strstr(text, "lmk"));

  char tiny[8];
  TEST_ASSERT_FALSE(enroll::formatAck(tiny, sizeof tiny, kNonce, 6, "active"));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_record_roundtrip);
  RUN_TEST(test_record_rejects_corruption);
  RUN_TEST(test_record_rejects_unusable_material);
  RUN_TEST(test_stage_parse_accepts_contract_message);
  RUN_TEST(test_parse_rejects_malformed_and_replayed_fields);
  RUN_TEST(test_decide_nonce_and_mac_binding);
  RUN_TEST(test_unpaired_stage_then_activate);
  RUN_TEST(test_same_generation_conflicts);
  RUN_TEST(test_replay_and_older_generation_rejected);
  RUN_TEST(test_rotation_fences_queued_and_inflight_frames_even_with_the_same_mac);
  RUN_TEST(test_rebooted_generation_reacks_only_after_radio_recovery);
  RUN_TEST(test_interrupted_stage_preserves_active);
  RUN_TEST(test_replacement_retires_previous_and_blocks_replay_after_reboot);
  RUN_TEST(test_corrupt_active_fails_closed_even_with_same_peer_backup);
  RUN_TEST(test_fresh_storage_can_resume_first_stage);
  RUN_TEST(test_hello_and_ack_formats);
  return UNITY_END();
}
