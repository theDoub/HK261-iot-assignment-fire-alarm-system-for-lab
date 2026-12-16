#pragma once

#include <ArduinoJson.h>
#include <stddef.h>
#include <stdint.h>

// Alarm decision logic for the actuator node, free of Arduino calls. It layers the outputs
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
};

class AlarmLogic {
 public:
  // Starts with every output off, nothing muted, and the heartbeat timer running at bootMs.
  AlarmLogic(const AlarmConfig& cfg, uint32_t bootMs);

  // Web mute button; the same event as setBuzzer(false). The caller records the new state itself,
  // so the mute is published even when no other value changes.
  void mute();

  // Ends every active alarm and the mute. Counted smoke evidence restarts only when an alarm was
  // active, so a stray dismiss cannot delay detection; smoke that persists raises a new alarm.
  void dismiss();

  // Presence on lab/gateway/heartbeat: the gateway is up and its cloud detections are flowing.
  void onGatewayHeartbeat(uint32_t nowMs);
  // Presence on lab/gateway/local: the gateway is up but the cloud is down or a dismissal is still
  // outstanding, so its detections are not. A local-only heartbeat never stands in for a healthy
  // one: it keeps the gateway online and arms the local fallback.
  void onGatewayLocal(uint32_t nowMs);

  // An interrupted stream breaks both evidence streaks without clearing any active alarm.
  void interruptSmoke();
  // Saturation is high evidence without a measurable voltage. Other missing readings break the run.
  void onSmokeCycle(int smokeMv, uint32_t nowMs, bool saturated = false);

  // Re-evaluates gateway liveness at nowMs and raises revision() when the state changed. Call
  // it on every loop pass, before anything reads gatewayOnline(). When the gateway goes stale
  // or is online without cloud detections with no local alarm and requiredCycles highs already
  // counted, the local alarm starts here.
  void refreshGateway(uint32_t nowMs);

  // The gateway online state as last evaluated by refreshGateway, onSmokeCycle,
  // onGatewayHeartbeat or onGatewayLocal, so it never disagrees with revision(). Once the
  // heartbeat is older than gatewayStaleMs the gateway stays offline until the next heartbeat,
  // even after the millisecond counter wraps. nowMs is unused and kept for interface
  // compatibility.
  bool gatewayOnline(uint32_t nowMs) const;
  // True only while the gateway is online on a healthy heartbeat. Local-only presence keeps it
  // false, so a board with a reachable gateway but no cloud detection reports it, and the local
  // fallback treats it like an absent gateway.
  bool cloudDetectionReady() const;
  Outputs outputs() const;
  FireStatus fireStatus() const;
  bool muted() const;
  // True from the dismissal of an active alarm until the next alarm starts. It tells the gateway
  // that the outputs are off because of a dismissal, not because the board restarted.
  bool dismissed() const;

  // Increases by one on every change to the outputs, the fire status, muted, dismissed, or the gateway
  // online and cloud detection ready state last evaluated in refreshGateway, onSmokeCycle,
  // onGatewayHeartbeat or onGatewayLocal.
  // Consumers compare it with the last value they saw.
  uint32_t revision() const;

 private:
  friend class AlarmCommand;
  void startFallback();
  void onGatewayPresence(uint32_t nowMs, bool cloudReady);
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
  // The boot grace period delays fallback but is not evidence of a connected gateway.
  enum class Gateway : uint8_t { Starting, Offline, Local, Cloud };
  Gateway gateway_ = Gateway::Starting;
  bool dismissed_ = false;
};

// Parse before taking the safety lock. Only apply() touches shared state. The ack owns its
// id because publishing the state first overwrites the MQTT receive buffer.
class AlarmCommand {
 public:
  AlarmCommand(const char* payload, size_t len, size_t maxIdLength);
  bool apply(AlarmLogic& logic) const;
  // Use the published outputs, not the ones at parse time. Never emit a partial ack.
  bool writeAck(Outputs outputs, char* out, size_t cap);

 private:
  JsonDocument ack_;
  bool valid_ = false;
  enum class Method { Invalid, SetAlarm, SetBuzzer, Dismiss };
  Method method_ = Method::Invalid;
  bool buzzer_ = false;
  bool led_ = false;
  Muted muted_ = Muted::Keep;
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
inline bool AlarmLogic::cloudDetectionReady() const { return gateway_ == Gateway::Cloud; }
inline bool AlarmLogic::dismissed() const { return dismissed_; }
inline uint32_t AlarmLogic::revision() const { return revision_; }
