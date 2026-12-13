#pragma once

#include <stddef.h>
#include <stdint.h>

// Alarm decision logic for the sensor node, free of Arduino calls. It layers the outputs
// commanded by the cloud with a local smoke alarm, applies the mute latch, and turns
// commands into acks. All durations use wrap-safe uint32_t millisecond arithmetic.

enum class FireStatus { Normal, FireAlarm, LocalAlarm };

// "NORMAL", "FIRE_ALARM" or "LOCAL_ALARM".
const char* fireStatusName(FireStatus s);

// What a setAlarm command says about the mute latch: leave it as it is, latch it, or clear it.
enum class Muted { Keep, On, Off };

struct Outputs {
  bool buzzer;
  bool led;
};

struct AlarmConfig {
  int localThresholdMv;    // a smoke cycle at or above this counts as high
  uint32_t gatewayStaleMs; // no heartbeat for this long means the gateway is offline
  uint8_t requiredCycles;  // consecutive high or normal cycles that raise or clear the local alarm
  size_t maxIdLength;      // longest command id echoed in an ack, in characters
};

class AlarmLogic {
 public:
  // Starts with every output off, nothing muted, and the heartbeat timer running at bootMs.
  AlarmLogic(const AlarmConfig& cfg, uint32_t bootMs);

  // Parses one command payload, applies it when it is valid, and writes the ack to ackOut.
  // Returns true only when a valid command was applied and its ack fit in ackCap. The ack is
  //   {"id":..,"success":true,"buzzerStatus":..,"ledStatus":..}
  //   {"id":..,"success":false,"error":"Invalid JSON request"|"Invalid RPC command"}
  // where buzzerStatus and ledStatus are the outputs after applying. setAlarm takes an optional
  // boolean muted that latches or clears the mute with the alarm, atomically, so a muted alarm
  // never sounds between two commands. The id is echoed when it is an integer (signed or
  // unsigned 64-bit, echoed exactly) or a string of 1 to maxIdLength printable ASCII characters
  // (0x20 to 0x7E); a missing id is echoed as null; any other id, null included, fails the
  // command and is answered with a null id. A rejected command changes nothing, so it cannot
  // cancel what a running self-test shows.
  bool handleCommand(const char* payload, size_t len, char* ackOut, size_t ackCap);

  // Web mute button; the same event as setBuzzer(false). The caller records the new state itself,
  // so the mute is published even when no other value changes.
  void mute();

  void onGatewayHeartbeat(uint32_t nowMs);

  // Feeds one 5 s smoke cycle and re-evaluates whether the gateway is online. A negative
  // smokeMv (-1: no valid reading) changes neither count and never raises or clears the local
  // alarm; a fallback due when the gateway goes stale in that call waits for the next
  // refreshGateway call or valid cycle.
  void onSmokeCycle(int smokeMv, uint32_t nowMs);

  // Re-evaluates gateway liveness at nowMs and raises revision() when the state changed. Call
  // it on every loop pass, before anything reads gatewayOnline(). When the gateway goes stale
  // with no local alarm and requiredCycles highs already counted, the local alarm starts here.
  void refreshGateway(uint32_t nowMs);

  // The gateway online state as last evaluated by refreshGateway, onSmokeCycle or
  // onGatewayHeartbeat, so it never disagrees with revision(). Once the heartbeat is older than
  // gatewayStaleMs the gateway stays offline until the next heartbeat, even after the
  // millisecond counter wraps. nowMs is unused and kept for interface compatibility.
  bool gatewayOnline(uint32_t nowMs) const;
  Outputs outputs() const;
  FireStatus fireStatus() const;
  bool muted() const;

  // Increases by one on every change to the outputs, the fire status, muted, or the gateway
  // online state last evaluated in refreshGateway, onSmokeCycle or onGatewayHeartbeat.
  // Consumers compare it with the last value they saw.
  uint32_t revision() const;

 private:
  void startFallback();
  void updateGateway(uint32_t nowMs);
  bool heartbeatFresh(uint32_t nowMs) const;
  uint8_t key() const;
  void setAlarm(bool buzzer, bool led, Muted mute = Muted::Keep);
  void setBuzzer(bool on);

  AlarmConfig cfg_;
  uint32_t lastHeartbeatMs_;
  uint32_t revision_ = 0;
  uint8_t highCount_ = 0;
  uint8_t normalCount_ = 0;
  bool cloudBuzzer_ = false;
  bool cloudLed_ = false;
  bool localAlarm_ = false;
  bool muted_ = false;
  bool online_ = true;
};

inline void AlarmLogic::mute() { setBuzzer(false); }
inline Outputs AlarmLogic::outputs() const {
  return Outputs{(cloudBuzzer_ || localAlarm_) && !muted_, cloudLed_ || localAlarm_};
}
inline FireStatus AlarmLogic::fireStatus() const {
  if (localAlarm_) return FireStatus::LocalAlarm;
  if (cloudBuzzer_ || cloudLed_) return FireStatus::FireAlarm;
  return FireStatus::Normal;
}
inline bool AlarmLogic::muted() const { return muted_; }
inline uint32_t AlarmLogic::revision() const { return revision_; }
