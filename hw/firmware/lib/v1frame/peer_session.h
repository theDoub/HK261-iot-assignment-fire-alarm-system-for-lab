#pragma once

#include <stdint.h>

#include <frame_v1.h>

namespace rx {

// A frame older than this ends contact with the peer: the sender publishes every second, so a live
// peer shows up well inside one timeout.
constexpr uint32_t kPeerTimeoutMs = 5000;

// True only for material the receiver can use: a unicast six-byte peer MAC, two non-zero 16-byte keys
// that differ from each other. Lengths are checked here as well as at compile time, so any caller
// fails closed instead of registering a zero-padded key or falling back to plaintext or broadcast.
bool keysUsable(const uint8_t* peerMac, size_t macLen, const uint8_t* pmk, size_t pmkLen,
                const uint8_t* lmk, size_t lmkLen);

struct RxCounters {
  uint32_t accepted = 0;
  uint32_t firstAt = 0;
  uint32_t gaps = 0;        // completed inter-frame gaps at least kPeerTimeoutMs long
  uint32_t boots = 0;       // distinct boots accepted
  uint32_t ahtUpdates = 0;  // accepted frames whose ahtMs was newer than the last one
  uint32_t rejects[(size_t)Reject::Count] = {};
};

// Ordering, duplicate and freshness gate for one configured peer. Uses the receiver's own clock for
// arrival times and never compares it with the sender's uptime.
class PeerSession {
 public:
  // Records one decoded frame that arrived at arrivalMs. Returns Reject::None when the frame is
  // fresh and should be emitted, Reject::Duplicate when seq repeats for the same boot,
  // Reject::OutOfOrder when seq regressed, and Reject::StaleBoot when the frame belongs to the boot
  // that was already replaced. ahtNew tells the caller that ahtMs advanced, so a repeated
  // timestamp is not counted as a new temperature measurement.
  Reject accept(const Frame& f, uint32_t arrivalMs, bool* ahtNew = nullptr);

  // Transport-level rejection (unexpected source, handoff overflow) counted alongside the decodes.
  void noteRejects(Reject r, uint32_t n = 1);

  const RxCounters& counters() const { return c_; }
  bool peerSeen() const { return peerSeen_; }
  uint32_t lastAcceptMs() const { return lastAcceptMs_; }

  // Time since the last accepted frame on the receiver's own clock; 0 before the first one.
  uint32_t peerAgeMs(uint32_t nowMs) const { return peerSeen_ ? nowMs - lastAcceptMs_ : 0; }

  // True while the last accepted frame is younger than timeoutMs. A frame the sender marked with a
  // smokeFault is accepted, so an unavailable sensor still counts as contact.
  bool peerLive(uint32_t nowMs, uint32_t timeoutMs = kPeerTimeoutMs) const {
    return peerSeen_ && peerAgeMs(nowMs) < timeoutMs;
  }

 private:
  RxCounters c_{};
  char boot_[kBootIdChars + 1] = {};      // boot of the accepted stream
  char prevBoot_[kBootIdChars + 1] = {};  // boot it replaced, still rejected as late
  bool peerSeen_ = false;
  bool hasSeq_ = false;
  uint32_t lastSeq_ = 0;
  bool hasAht_ = false;
  uint32_t lastAhtMs_ = 0;
  uint32_t lastAcceptMs_ = 0;
};

}  // namespace rx
