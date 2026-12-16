#include "peer_smoke.h"

rx::Reject decodePeerFrame(const char* data, size_t len, rx::Frame& frame) {
  const auto result = rx::parseFrameV1(data, len, frame);
  if (result == rx::Reject::None && frame.hasAht && frame.ms - frame.ahtMs >= 30000u) {
    frame.hasAht = false;
  }
  return result;
}

void PeerSmoke::interrupt() {
  pendingMv_ = -1;
  alarm_.interruptSmoke();
}

void PeerSmoke::install(uint32_t generation) {
  if (generation == generation_) return;
  generation_ = generation;
  session_ = {};
  health_ = {};
  interrupt();
}

void PeerSmoke::expire(uint32_t nowMs) {
  if (!health_.linkFault && !session_.peerLive(nowMs)) {
    health_ = {};
    interrupt();
  }
}

bool PeerSmoke::accept(const rx::Frame& frame, uint32_t generation, uint32_t arrivalMs,
                       uint32_t nowMs, bool* ahtNew, uint32_t* gapMs) {
  if (ahtNew) *ahtNew = false;
  if (gapMs) *gapMs = 0;
  if (!generation || generation != generation_ || nowMs - arrivalMs >= rx::kPeerTimeoutMs) {
    return false;
  }
  const auto boots = session_.counters().boots;
  const uint32_t ageMs = session_.peerAgeMs(arrivalMs);
  const bool gap = !session_.peerLive(arrivalMs);
  bool freshAht = false;
  if (session_.accept(frame, arrivalMs, &freshAht) != rx::Reject::None) return false;
  const bool saturated = frame.fault == rx::SmokeFault::Saturated;
  if (gap || boots != session_.counters().boots || (!frame.hasSmoke && !saturated)) interrupt();
  health_ = {false, frame.fault};
  pendingMv_ = frame.hasSmoke ? frame.smokeMv : -1;
  if (ahtNew) *ahtNew = freshAht;
  if (gapMs) *gapMs = ageMs;
  return true;
}

void PeerSmoke::tick(uint32_t nowMs) {
  expire(nowMs);
  const uint32_t elapsed = nowMs - lastCycleMs_;
  if (elapsed >= cycleMs_) {
    if (elapsed / cycleMs_ > 1) alarm_.interruptSmoke();
    lastCycleMs_ = nowMs;
    alarm_.onSmokeCycle(pendingMv_, nowMs, health_.sensorFault == rx::SmokeFault::Saturated);
    pendingMv_ = -1;
  }
  alarm_.refreshGateway(nowMs);
}

uint32_t PeerSmoke::nextDeadlineIn(uint32_t nowMs) const {
  const uint32_t cycleIn = cycleMs_ - (nowMs - lastCycleMs_);
  if (health_.linkFault) return cycleIn;
  const uint32_t expiryIn = rx::kPeerTimeoutMs - session_.peerAgeMs(nowMs);
  return cycleIn < expiryIn ? cycleIn : expiryIn;
}
