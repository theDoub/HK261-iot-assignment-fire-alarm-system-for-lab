#pragma once

#include <stddef.h>
#include <stdint.h>

// Decoder for the frozen v1 ESP-NOW frame shared with the Tasmota sender. Free of Arduino calls so
// the native tests can exercise every rejection. One bounded UTF-8 JSON object, at most 250 bytes,
// no terminating NUL:
//   {"v":1,"boot":"7ab032cf","seq":42,"ms":42000,"smoke":420,"ahtMs":40000,"temperature":31.5,"humidity":55.0}
// A snapshot without a usable smoke channel carries smokeFault instead of smoke, and may omit
// ahtMs, temperature and humidity. Values illustrate the schema; they are not measurements.

namespace rx {

constexpr size_t kMaxFrameBytes = 250;
constexpr size_t kBootIdChars = 8;

enum class Reject : uint8_t {
  None = 0,
  Empty,       // zero-length frame
  Oversize,    // longer than the v1 limit
  Malformed,   // not exactly one JSON object
  Version,     // v is not 1
  Boot,        // boot is not eight lowercase hexadecimal digits
  Number,      // a number field has the wrong type or an out-of-range value
  Channel,     // smoke/smokeFault/ahtMs/temperature/humidity disagree with the contract
  Peer,        // source station is not the configured peer
  Duplicate,   // seq was already accepted for this boot
  OutOfOrder,  // seq is older than the last accepted one
  StaleBoot,   // frame from the boot that was already replaced
  QueueFull,   // the callback-to-loop handoff had no free slot
  Count
};

// "empty", "oversize", ... ; "" for None.
const char* rejectName(Reject r);

enum class SmokeFault : uint8_t { None = 0, Warming, Invalid, Saturated };

// "warming", "invalid", "saturated"; "" for None.
const char* smokeFaultName(SmokeFault f);

struct Frame {
  char boot[kBootIdChars + 1] = {};
  uint32_t seq = 0;
  uint32_t ms = 0;
  bool hasSmoke = false;
  int32_t smokeMv = 0;
  SmokeFault fault = SmokeFault::None;
  bool hasAht = false;
  uint32_t ahtMs = 0;
  float temperature = 0;
  float humidity = 0;
};

// Decodes one received frame. Returns Reject::None and fills out when the frame satisfies the v1
// contract; ordering, duplicate and freshness checks belong to PeerSession.
Reject parseFrameV1(const char* data, size_t len, Frame& out);

}  // namespace rx
