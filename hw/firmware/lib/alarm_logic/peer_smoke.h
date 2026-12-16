#pragma once

#include <peer_session.h>

#include "alarm_logic.h"

rx::Reject decodePeerFrame(const char* data, size_t len, rx::Frame& frame);

struct PeerHealth {
  bool linkFault = true;
  rx::SmokeFault sensorFault = rx::SmokeFault::None;

  bool operator!=(const PeerHealth& other) const {
    return linkFault != other.linkFault || sensorFault != other.sensorFault;
  }
};

// Called serially under the actuator state lock. Frames have already been decoded and attributed
// to an encrypted registration; generation changes fence off frames queued before activation.
class PeerSmoke {
 public:
  PeerSmoke(AlarmLogic& alarm, uint32_t cycleMs, uint32_t bootMs)
      : alarm_(alarm), cycleMs_(cycleMs), lastCycleMs_(bootMs) {}

  void install(uint32_t generation);
  bool accept(const rx::Frame& frame, uint32_t generation, uint32_t arrivalMs, uint32_t nowMs,
              bool* ahtNew = nullptr, uint32_t* gapMs = nullptr);
  void tick(uint32_t nowMs);
  uint32_t nextDeadlineIn(uint32_t nowMs) const;
  PeerHealth health() const { return health_; }
  const rx::PeerSession& session() const { return session_; }

 private:
  void interrupt();
  void expire(uint32_t nowMs);

  AlarmLogic& alarm_;
  const uint32_t cycleMs_;
  uint32_t lastCycleMs_;
  uint32_t generation_ = 0;
  rx::PeerSession session_;
  PeerHealth health_;
  int pendingMv_ = -1;
};
