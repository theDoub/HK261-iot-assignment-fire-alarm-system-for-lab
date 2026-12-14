#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Enrollment messages and nonvolatile pair records for the node2 bench receiver. Arduino-free so the
// native tests cover every rejection, replay and interrupted-rotation case. The wire contract is the
// frozen Phase 1.5 one: lab/pair/v1/node2/{hello,ack,config}, compact JSON, QoS 0, keys only in
// config, never in hello or ack.

namespace enroll {

constexpr size_t kNonceChars = 32;
constexpr size_t kMacChars = 12;
constexpr size_t kKeyChars = 32;
constexpr size_t kMaxConfigBytes = 512;

// One installed pair: gateway generation, the peer station, both keys and the AP channel.
struct Record {
  uint32_t generation = 0;
  uint8_t peer[6] = {};
  uint8_t pmk[16] = {};
  uint8_t lmk[16] = {};
  uint8_t channel = 0;
};

bool sameRecord(const Record& a, const Record& b);

// True only for material the radio can use: a positive generation, a unicast non-zero peer MAC, two
// non-zero 16-byte keys that differ, and a 2.4 GHz channel.
bool recordUsable(const Record& r);

// Encoded record, checksum included, for one NVS blob.
constexpr size_t kRecordBytes = 53;
size_t encodeRecord(const Record& r, uint8_t* out, size_t cap);
bool decodeRecord(const uint8_t* in, size_t len, Record& out);

bool formatMac(const uint8_t mac[6], char out[kMacChars + 1]);
// Exact 12 lowercase hex digits, as the contract spells a station MAC.
bool parseMac(const char* text, uint8_t out[6]);
// Exact 32 lowercase hex digits, kept as text because the nonce is only echoed.
bool parseNonce(const char* text, char out[kNonceChars + 1]);

constexpr char kKeyActive[] = "active";
constexpr char kKeyStaged[] = "staged";
constexpr char kKeyPrev[] = "prev";

enum class Stored { Missing, Valid, Fault };

struct Installed {
  Record active;
  Record staged;
  bool hasActive = false;
  bool hasStaged = false;
  bool activeFault = false;
};

// No previous record is ever a candidate for installation. Evidence of prior activation without
// an active record is lost state, not first enrollment.
void resolveStored(Installed& records, Stored active, bool previouslyInstalled, Stored staged);

enum class ActivationWrite { BackupFailed, ActiveFailed, Complete };

template<class Storage>
ActivationWrite persistActivation(Storage& store, const Record* active, const Record& next) {
  // Mark a known-good active before replacing it, including upgrades from the old NVS layout.
  if (active && !store.markInstalled()) return ActivationWrite::BackupFailed;
  const bool samePeer = active && memcmp(active->peer, next.peer, sizeof next.peer) == 0;
  // Retire the old backup before replacing active; a failed erase must not install the new peer.
  if (!(samePeer ? store.write(kKeyPrev, *active) : store.remove(kKeyPrev)))
    return ActivationWrite::BackupFailed;
  if (!store.write(kKeyActive, next) || !store.markInstalled()) return ActivationWrite::ActiveFailed;
  return ActivationWrite::Complete;
}

inline void clear(void* data, size_t size) {
  auto* bytes = static_cast<volatile unsigned char*>(data);
  while (size--) *bytes++ = 0;
}

template<class T>
struct ClearOnExit {
  T& data;
  ~ClearOnExit() { clear(&data, sizeof data); }
};

struct Config {
  bool activate = false;
  uint32_t generation = 0;
  uint8_t mac[6] = {};
  char nonce[kNonceChars + 1] = {};
  Record record{};  // stage only; empty on activate
};

enum class Reject : uint8_t {
  None = 0,
  Malformed,
  Oversize,
  Version,
  Nonce,
  Mac,
  Action,
  Generation,
  Channel,
  Peer,
  Key,
  Conflict,
  Older,
  MissingStage,
  Count
};

const char* rejectName(Reject r);

// Structural validation only: version, mac, nonce, action, generation and (for stage) a usable
// record. Session, replay and generation-order checks belong to decide().
Reject parseConfig(const char* payload, size_t len, Config& out);

// What the receiver does with one config message.
enum class Plan : uint8_t {
  None = 0,
  Stage,      // persist the new staged record, then ack staged
  AckStaged,  // identical stage already stored
  Activate,   // promote the staged record, then ack active
  AckActive,  // this generation is already active
  Count
};

struct Decision {
  Plan plan = Plan::None;
  Reject reject = Reject::None;
};

// Applies the session nonce, local MAC and generation-order rules against the installed records.
// active/staged are null when that record is absent. Same-generation identical material is
// idempotent; a conflicting or older generation is rejected without touching storage.
Decision decide(const Config& cfg, const uint8_t localMac[6], const char* expectedNonce,
                const Record* active, const Record* staged);

bool formatHello(char* out, size_t cap, const uint8_t mac[6], const char* nonce,
                 uint32_t generation);
bool formatAck(char* out, size_t cap, const char* nonce, uint32_t generation, const char* state);

}  // namespace enroll
