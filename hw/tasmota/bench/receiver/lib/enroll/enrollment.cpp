#include <enrollment.h>

#include <cstddef>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <new>

#include <ArduinoJson.h>

namespace enroll {

namespace {

constexpr char kRecordMagic[4] = {'F', 'R', 'X', '1'};
constexpr uint8_t kRecordVersion = 1;
constexpr size_t kRecordBody = 4 + 1 + 4 + 6 + 16 + 16 + 1 + 1;  // magic..reserved
static_assert(kRecordBody + 4 == kRecordBytes, "encoded record length must match kRecordBytes");

bool allZero(const uint8_t* p, size_t n) {
  for (size_t i = 0; i < n; ++i)
    if (p[i] != 0) return false;
  return true;
}

uint32_t crc32(const uint8_t* data, size_t len) {
  uint32_t crc = 0xFFFFFFFFu;
  for (size_t i = 0; i < len; ++i) {
    crc ^= data[i];
    for (int bit = 0; bit < 8; ++bit) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}

bool isLowerHex(const char* s, size_t n) {
  if (s == nullptr || std::strlen(s) != n) return false;
  for (size_t i = 0; i < n; ++i) {
    const char c = s[i];
    if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
  }
  return true;
}

int hexValue(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

bool parseHex(const char* text, size_t chars, uint8_t* out, size_t bytes) {
  if (chars != bytes * 2 || !isLowerHex(text, chars)) return false;
  for (size_t i = 0; i < bytes; ++i) {
    const int hi = hexValue(text[i * 2]);
    const int lo = hexValue(text[i * 2 + 1]);
    if (hi < 0 || lo < 0) return false;
    out[i] = (uint8_t)((hi << 4) | lo);
  }
  return true;
}

void put32(uint8_t* out, uint32_t v) {
  for (int i = 0; i < 4; ++i) out[i] = (uint8_t)(v >> (8 * i));
}

uint32_t get32(const uint8_t* in) {
  uint32_t v = 0;
  for (int i = 0; i < 4; ++i) v |= (uint32_t)in[i] << (8 * i);
  return v;
}

bool parseKey(JsonVariantConst v, uint8_t out[16]) {
  const char* text = v.as<const char*>();
  return text != nullptr && parseHex(text, kKeyChars, out, 16);
}

// ArduinoJson owns copies of decoded key strings, even on a failed parse.
class ClearingAllocator final : public ArduinoJson::Allocator {
  struct alignas(std::max_align_t) Block { size_t size; };

 public:
  void* allocate(size_t size) override {
    auto* block = static_cast<Block*>(std::malloc(sizeof(Block) + size));
    if (!block) return nullptr;
    new (block) Block{size};
    return block + 1;
  }

  void deallocate(void* ptr) override {
    if (!ptr) return;
    auto* block = static_cast<Block*>(ptr) - 1;
    clear(ptr, block->size);
    std::free(block);
  }

  void* reallocate(void* ptr, size_t size) override {
    if (!ptr) return allocate(size);
    const size_t oldSize = (static_cast<Block*>(ptr) - 1)->size;
    if (size <= oldSize) return ptr;
    void* next = allocate(size);
    if (!next) return nullptr;
    std::memcpy(next, ptr, oldSize);
    deallocate(ptr);
    return next;
  }
};

}  // namespace

bool sameRecord(const Record& a, const Record& b) {
  return a.generation == b.generation && a.channel == b.channel &&
         std::memcmp(a.peer, b.peer, sizeof a.peer) == 0 &&
         std::memcmp(a.pmk, b.pmk, sizeof a.pmk) == 0 &&
         std::memcmp(a.lmk, b.lmk, sizeof a.lmk) == 0;
}

bool recordUsable(const Record& r) {
  if (r.generation == 0) return false;
  if (r.channel < 1 || r.channel > 13) return false;
  if ((r.peer[0] & 0x01) != 0 || allZero(r.peer, sizeof r.peer)) return false;
  if (allZero(r.pmk, sizeof r.pmk) || allZero(r.lmk, sizeof r.lmk)) return false;
  return std::memcmp(r.pmk, r.lmk, sizeof r.pmk) != 0;
}

size_t encodeRecord(const Record& r, uint8_t* out, size_t cap) {
  if (out == nullptr || cap < kRecordBytes) return 0;
  size_t i = 0;
  std::memcpy(out + i, kRecordMagic, sizeof kRecordMagic);
  i += sizeof kRecordMagic;
  out[i++] = kRecordVersion;
  put32(out + i, r.generation);
  i += 4;
  std::memcpy(out + i, r.peer, sizeof r.peer);
  i += sizeof r.peer;
  std::memcpy(out + i, r.pmk, sizeof r.pmk);
  i += sizeof r.pmk;
  std::memcpy(out + i, r.lmk, sizeof r.lmk);
  i += sizeof r.lmk;
  out[i++] = r.channel;
  out[i++] = 0;  // reserved
  put32(out + i, crc32(out, i));
  i += 4;
  return i;
}

bool decodeRecord(const uint8_t* in, size_t len, Record& out) {
  out = Record{};
  if (in == nullptr || len != kRecordBytes) return false;
  if (std::memcmp(in, kRecordMagic, sizeof kRecordMagic) != 0) return false;
  if (in[4] != kRecordVersion) return false;
  if (get32(in + kRecordBody) != crc32(in, kRecordBody)) return false;
  size_t i = sizeof kRecordMagic + 1;
  out.generation = get32(in + i);
  i += 4;
  std::memcpy(out.peer, in + i, sizeof out.peer);
  i += sizeof out.peer;
  std::memcpy(out.pmk, in + i, sizeof out.pmk);
  i += sizeof out.pmk;
  std::memcpy(out.lmk, in + i, sizeof out.lmk);
  i += sizeof out.lmk;
  out.channel = in[i];
  return recordUsable(out);
}

bool formatMac(const uint8_t mac[6], char out[kMacChars + 1]) {
  static const char hex[] = "0123456789abcdef";
  for (int i = 0; i < 6; ++i) {
    out[i * 2] = hex[mac[i] >> 4];
    out[i * 2 + 1] = hex[mac[i] & 0x0F];
  }
  out[kMacChars] = '\0';
  return true;
}

bool parseMac(const char* text, uint8_t out[6]) { return parseHex(text, kMacChars, out, 6); }

bool parseNonce(const char* text, char out[kNonceChars + 1]) {
  if (!isLowerHex(text, kNonceChars)) return false;
  std::memcpy(out, text, kNonceChars + 1);
  return true;
}

const char* rejectName(Reject r) {
  switch (r) {
    case Reject::None: return "";
    case Reject::Malformed: return "malformed";
    case Reject::Oversize: return "oversize";
    case Reject::Version: return "version";
    case Reject::Nonce: return "nonce";
    case Reject::Mac: return "mac";
    case Reject::Action: return "action";
    case Reject::Generation: return "generation";
    case Reject::Channel: return "channel";
    case Reject::Peer: return "peer";
    case Reject::Key: return "key";
    case Reject::Conflict: return "conflict";
    case Reject::Older: return "older";
    case Reject::MissingStage: return "missingStage";
    case Reject::Count: break;
  }
  return "";
}

void resolveStored(Installed& records, Stored active, bool previouslyInstalled, Stored staged) {
  records.hasActive = active == Stored::Valid;
  records.activeFault = active == Stored::Fault || (active == Stored::Missing && previouslyInstalled);
  records.hasStaged = !records.activeFault && staged == Stored::Valid &&
                      (!records.hasActive || records.staged.generation > records.active.generation);
  if (!records.hasActive) clear(&records.active, sizeof records.active);
  if (!records.hasStaged) clear(&records.staged, sizeof records.staged);
}

Reject parseConfig(const char* payload, size_t len, Config& out) {
  out = Config{};
  if (payload == nullptr || len == 0) return Reject::Malformed;
  if (len > kMaxConfigBytes) return Reject::Oversize;

  ClearingAllocator allocator;
  JsonDocument doc(&allocator);
  if (deserializeJson(doc, payload, len)) return Reject::Malformed;
  JsonObjectConst o = doc.as<JsonObjectConst>();
  if (o.isNull()) return Reject::Malformed;

  const JsonVariantConst ver = o["v"];
  if (!ver.is<uint32_t>() || ver.as<uint32_t>() != 1) return Reject::Version;

  if (!parseMac(o["mac"].as<const char*>(), out.mac)) return Reject::Mac;
  if (!parseNonce(o["nonce"].as<const char*>(), out.nonce)) return Reject::Nonce;

  const JsonVariantConst generation = o["generation"];
  if (!generation.is<uint32_t>() || generation.as<uint32_t>() == 0) return Reject::Generation;
  out.generation = generation.as<uint32_t>();

  const char* action = o["action"].as<const char*>();
  if (action == nullptr) return Reject::Action;
  if (std::strcmp(action, "activate") == 0) {
    out.activate = true;
    // Activation carries no key material; a payload that does is ambiguous, so it is refused.
    if (!o["peer"].isNull() || !o["pmk"].isNull() || !o["lmk"].isNull() ||
        !o["channel"].isNull())
      return Reject::Key;
    return Reject::None;
  }
  if (std::strcmp(action, "stage") != 0) return Reject::Action;

  Record& r = out.record;
  r.generation = out.generation;
  if (!parseMac(o["peer"].as<const char*>(), r.peer)) return Reject::Peer;

  const JsonVariantConst channel = o["channel"];
  if (!channel.is<uint32_t>() || channel.as<uint32_t>() < 1 || channel.as<uint32_t>() > 13)
    return Reject::Channel;
  r.channel = (uint8_t)channel.as<uint32_t>();

  if (!parseKey(o["pmk"], r.pmk) || !parseKey(o["lmk"], r.lmk)) return Reject::Key;
  if (!recordUsable(r)) return Reject::Key;
  return Reject::None;
}

Decision decide(const Config& cfg, const uint8_t localMac[6], const char* expectedNonce,
                const Record* active, const Record* staged) {
  Decision d;
  if (std::memcmp(cfg.mac, localMac, 6) != 0) {
    d.reject = Reject::Mac;
    return d;
  }
  if (expectedNonce == nullptr || std::strcmp(cfg.nonce, expectedNonce) != 0) {
    d.reject = Reject::Nonce;
    return d;
  }
  const uint32_t activeGen = active != nullptr ? active->generation : 0;
  const uint32_t stagedGen = staged != nullptr ? staged->generation : 0;

  if (cfg.activate) {
    if (active != nullptr && cfg.generation == activeGen) {
      d.plan = Plan::AckActive;
    } else if (cfg.generation < activeGen) {
      d.reject = Reject::Older;
    } else if (staged != nullptr && cfg.generation == stagedGen) {
      d.plan = Plan::Activate;
    } else if (cfg.generation < stagedGen) {
      d.reject = Reject::Older;
    } else {
      d.reject = Reject::MissingStage;
    }
    return d;
  }

  if (std::memcmp(cfg.record.peer, localMac, 6) == 0) {
    d.reject = Reject::Peer;
    return d;
  }
  if (active != nullptr && cfg.generation == activeGen) {
    if (sameRecord(*active, cfg.record)) {
      d.plan = Plan::AckActive;
    } else {
      d.reject = Reject::Conflict;
    }
    return d;
  }
  if (staged != nullptr && cfg.generation == stagedGen) {
    if (sameRecord(*staged, cfg.record)) {
      d.plan = Plan::AckStaged;
    } else {
      d.reject = Reject::Conflict;
    }
    return d;
  }
  if (cfg.generation < activeGen || cfg.generation < stagedGen) {
    d.reject = Reject::Older;
    return d;
  }
  d.plan = Plan::Stage;
  return d;
}

namespace {

bool appendf(char* out, size_t cap, int* n, const char* fmt, ...) {
  va_list args;
  va_start(args, fmt);
  const int written = std::vsnprintf(out + *n, cap - (size_t)*n, fmt, args);
  va_end(args);
  if (written < 0 || (size_t)written >= cap - (size_t)*n) return false;
  *n += written;
  return true;
}

}  // namespace

bool formatHello(char* out, size_t cap, const uint8_t mac[6], const char* nonce,
                 uint32_t generation) {
  char macText[kMacChars + 1];
  if (out == nullptr || nonce == nullptr || cap == 0) return false;
  formatMac(mac, macText);
  int n = 0;
  if (!appendf(out, cap, &n, "{\"v\":1,\"mac\":\"%s\",\"nonce\":\"%s\",\"generation\":%lu}",
               macText, nonce, (unsigned long)generation))
    return false;
  return true;
}

bool formatAck(char* out, size_t cap, const char* nonce, uint32_t generation, const char* state) {
  if (out == nullptr || nonce == nullptr || state == nullptr || cap == 0) return false;
  int n = 0;
  if (!appendf(out, cap, &n, "{\"v\":1,\"nonce\":\"%s\",\"generation\":%lu,\"state\":\"%s\"}",
               nonce, (unsigned long)generation, state))
    return false;
  return true;
}

}  // namespace enroll
