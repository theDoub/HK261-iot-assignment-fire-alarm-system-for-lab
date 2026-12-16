#include <peer_session.h>

#include <cstring>

namespace rx {

namespace {

bool allZero(const uint8_t* p, size_t n) {
  if (p == nullptr) return true;
  for (size_t i = 0; i < n; ++i)
    if (p[i] != 0) return false;
  return true;
}

}  // namespace

bool keysUsable(const uint8_t* peerMac, size_t macLen, const uint8_t* pmk, size_t pmkLen,
                const uint8_t* lmk, size_t lmkLen) {
  if (peerMac == nullptr || pmk == nullptr || lmk == nullptr) return false;
  if (macLen != 6 || pmkLen != 16 || lmkLen != 16) return false;
  if ((peerMac[0] & 0x01) != 0) return false;  // multicast or broadcast is never a station peer
  if (allZero(peerMac, macLen)) return false;
  if (allZero(pmk, pmkLen) || allZero(lmk, lmkLen)) return false;
  return std::memcmp(pmk, lmk, pmkLen) != 0;
}

Reject PeerSession::accept(const Frame& f, uint32_t arrivalMs, bool* ahtNew) {
  if (ahtNew) *ahtNew = false;

  if (std::strcmp(f.boot, boot_) != 0) {
    if (boot_[0] != '\0' && std::strcmp(f.boot, prevBoot_) == 0) {
      ++c_.rejects[(size_t)Reject::StaleBoot];
      return Reject::StaleBoot;
    }
    std::memcpy(prevBoot_, boot_, sizeof prevBoot_);
    std::memcpy(boot_, f.boot, sizeof boot_);
    // History restarts with the new boot; the sender's seq is per boot.
    hasSeq_ = false;
    hasAht_ = false;
    ++c_.boots;
  }

  // seq is a 32-bit counter, so ordering is modular: a repeat is late by zero, and only a frame that
  // trails the last one by half the range or more is out of order. That keeps the frames straddling
  // the 0xFFFFFFFF -> 0 wrap accepting while a late pre-wrap frame is still rejected.
  const uint32_t delta = f.seq - lastSeq_;
  if (hasSeq_ && (delta == 0 || delta >= 0x80000000u)) {
    const Reject r = delta == 0 ? Reject::Duplicate : Reject::OutOfOrder;
    ++c_.rejects[(size_t)r];
    return r;
  }
  hasSeq_ = true;
  lastSeq_ = f.seq;

  if (f.hasAht && (!hasAht_ || f.ahtMs != lastAhtMs_)) {
    hasAht_ = true;
    lastAhtMs_ = f.ahtMs;
    ++c_.ahtUpdates;
    if (ahtNew) *ahtNew = true;
  }

  if (!peerSeen_) c_.firstAt = arrivalMs;
  else if (!peerLive(arrivalMs)) ++c_.gaps;
  ++c_.accepted;
  peerSeen_ = true;
  lastAcceptMs_ = arrivalMs;
  return Reject::None;
}

void PeerSession::noteRejects(Reject r, uint32_t n) {
  if (r != Reject::None) c_.rejects[(size_t)r] += n;
}

}  // namespace rx
