#include "alarm_logic.h"

const char* fireStatusName(FireStatus s) {
  switch (s) {
    case FireStatus::FireAlarm:
      return "FIRE_ALARM";
    case FireStatus::LocalAlarm:
      return "LOCAL_ALARM";
    default:
      return "NORMAL";
  }
}

namespace {

// Reports how far the JSON parser got, so text after the JSON value can be rejected.
struct CountingReader {
  const char* data;
  size_t len;
  size_t pos = 0;

  int read() { return pos < len ? static_cast<unsigned char>(data[pos++]) : -1; }
};

bool isBlank(const char* s, size_t len) {
  for (size_t i = 0; i < len; i++) {
    const char c = s[i];
    if (c != ' ' && c != '\t' && c != '\n' && c != '\r') return false;
  }
  return true;
}

// A string id must be 1 to maxLength printable ASCII characters, counted on the decoded value.
bool isAcceptedId(const JsonVariantConst& id, size_t maxLength) {
  if (id.isUnbound() || id.is<int64_t>() || id.is<uint64_t>()) return true;
  const JsonString s = id.as<JsonString>();
  if (s.isNull() || s.size() == 0 || s.size() > maxLength) return false;
  for (size_t i = 0; i < s.size(); i++) {
    const unsigned char c = static_cast<unsigned char>(s.c_str()[i]);
    if (c < 0x20 || c > 0x7E) return false;
  }
  return true;
}

}  // namespace

AlarmLogic::AlarmLogic(const AlarmConfig& cfg, uint32_t bootMs)
    : cfg_(cfg), lastHeartbeatMs_(bootMs) {}

AlarmCommand::AlarmCommand(const char* payload, size_t len, size_t maxIdLength) {
  CountingReader reader{payload, len};
  JsonDocument doc;
  const DeserializationError err = deserializeJson(doc, reader);
  if (err || !doc.is<JsonObjectConst>() || !isBlank(payload + reader.pos, len - reader.pos)) {
    ack_["id"] = nullptr;
    ack_["success"] = false;
    ack_["error"] = "Invalid JSON request";
    return;
  }
  const JsonVariantConst id = doc["id"];
  const bool idOk = isAcceptedId(id, maxIdLength);
  if (idOk && !id.isUnbound()) ack_["id"] = id;
  else ack_["id"] = nullptr;
  // The parser is lenient (it accepts single-quoted strings and unquoted keys); an accepted
  // risk, so only the decoded values are validated.
  const JsonString method = doc["method"].as<JsonString>();
  const JsonVariantConst params = doc["params"];
  if (method == JsonString("setAlarm")) method_ = Method::SetAlarm;
  else if (method == JsonString("setBuzzer")) method_ = Method::SetBuzzer;
  else if (method == JsonString("dismissAlarm")) method_ = Method::Dismiss;
  const JsonVariantConst muted = params["muted"];
  valid_ = idOk && ((method_ == Method::SetAlarm && params.is<JsonObjectConst>() &&
                     params["buzzerStatus"].is<bool>() && params["ledStatus"].is<bool>() &&
                     (muted.isUnbound() || muted.is<bool>())) ||
                    (method_ == Method::SetBuzzer && params.is<bool>()) ||
                    (method_ == Method::Dismiss && params.is<JsonObjectConst>()));
  ack_["success"] = valid_;
  if (!valid_) {
    ack_["error"] = "Invalid RPC command";
    return;
  }
  if (method_ == Method::SetAlarm) {
    buzzer_ = params["buzzerStatus"].as<bool>();
    led_ = params["ledStatus"].as<bool>();
    if (!muted.isUnbound()) muted_ = muted.as<bool>() ? Muted::On : Muted::Off;
  } else if (method_ == Method::SetBuzzer) {
    buzzer_ = params.as<bool>();
  }
}

bool AlarmCommand::apply(AlarmLogic& logic) const {
  if (!valid_) return false;
  if (method_ == Method::SetAlarm) logic.setAlarm(buzzer_, led_, muted_);
  else if (method_ == Method::SetBuzzer) logic.setBuzzer(buzzer_);
  else logic.dismiss();
  return true;
}

bool AlarmCommand::writeAck(Outputs outputs, char* out, size_t cap) {
  if (valid_) {
    ack_["buzzerStatus"] = outputs.buzzer;
    ack_["ledStatus"] = outputs.led;
  }
  if (!ack_.overflowed() && serializeJson(ack_, out, cap) < cap) return true;
  if (cap) out[0] = '\0';
  return false;
}

void AlarmLogic::onGatewayHeartbeat(uint32_t nowMs) { onGatewayPresence(nowMs, true); }

void AlarmLogic::onGatewayLocal(uint32_t nowMs) { onGatewayPresence(nowMs, false); }

void AlarmLogic::onGatewayPresence(uint32_t nowMs, bool cloudReady) {
  const uint8_t before = key();
  lastHeartbeatMs_ = nowMs;
  gateway_ = cloudReady ? Gateway::Cloud : Gateway::Local;
  // A local-only heartbeat arms the fallback at once, without waiting for the next smoke cycle.
  startFallback();
  if (before != key()) revision_++;
}

// Starts the local alarm with enough highs already counted once the gateway is offline or up
// without cloud detections: a gateway that cannot deliver detections is as blind as an absent one.
// It is a new local episode of its own, so it sounds even over a muted cloud alarm.
void AlarmLogic::startFallback() {
  if ((gateway_ == Gateway::Local || gateway_ == Gateway::Offline) && !localAlarm_ && highCount_ == cfg_.requiredCycles) {
    localAlarm_ = true;
    muted_ = false;
    dismissed_ = false;
  }
}

// Updates the gateway state and starts the local alarm when the gateway has gone stale or is up
// without cloud detections, with enough highs already counted, so it waits for no smoke cycle.
void AlarmLogic::updateGateway(uint32_t nowMs) {
  if (!heartbeatFresh(nowMs)) gateway_ = Gateway::Offline;
  startFallback();
}

void AlarmLogic::refreshGateway(uint32_t nowMs) {
  const uint8_t before = key();
  updateGateway(nowMs);
  if (before != key()) revision_++;
}

void AlarmLogic::interruptSmoke() {
  highCount_ = 0;
  normalCount_ = 0;
}

void AlarmLogic::onSmokeCycle(int smokeMv, uint32_t nowMs, bool saturated) {
  const uint8_t before = key();
  if (!heartbeatFresh(nowMs)) gateway_ = Gateway::Offline;
  if (!saturated && smokeMv < 0) {
    interruptSmoke();
  } else {
    if (saturated || smokeMv >= cfg_.localThresholdMv) {
      if (highCount_ < cfg_.requiredCycles) highCount_++;
      normalCount_ = 0;
    } else {
      if (normalCount_ < cfg_.requiredCycles) normalCount_++;
      highCount_ = 0;
    }
    // Counted first, so a normal reading at the stale transition cancels the fallback.
    startFallback();
    if (localAlarm_ && normalCount_ == cfg_.requiredCycles) {
      localAlarm_ = false;
      if (!cloudBuzzer_ && !cloudLed_) muted_ = false;
    }
  }
  if (before != key()) revision_++;
}

// Once stale, only a heartbeat brings the gateway back, so the counter wrap cannot fake it.
// The age is signed: a heartbeat stamped later than nowMs (a caller that read its clock first)
// counts as fresh, not as one counter period old.
bool AlarmLogic::heartbeatFresh(uint32_t nowMs) const {
  const int32_t age = static_cast<int32_t>(nowMs - lastHeartbeatMs_);
  return gateway_ != Gateway::Offline && (age < 0 || age <= static_cast<int32_t>(cfg_.gatewayStaleMs));
}

bool AlarmLogic::gatewayOnline(uint32_t) const {
  return gateway_ == Gateway::Local || gateway_ == Gateway::Cloud;
}

// Packs every value that revision() tracks.
uint8_t AlarmLogic::key() const {
  const Outputs o = outputs();
  return static_cast<uint8_t>(o.buzzer | (o.led << 1) | (muted_ << 2) | (dismissed_ << 3) |
                              (static_cast<int>(fireStatus()) << 4) | (static_cast<int>(gateway_) << 6));
}

void AlarmLogic::setAlarm(bool buzzer, bool led, Muted mute) {
  const uint8_t before = key();
  cloudBuzzer_ = buzzer;
  cloudLed_ = led;
  if (buzzer || led) dismissed_ = false;
  // A cloud clear cannot end a local episode or undo its mute during reconciliation.
  switch (mute) {
    case Muted::Keep:
      if (!buzzer && !led && !localAlarm_) muted_ = false;
      break;
    case Muted::On:
      muted_ = true;
      break;
    case Muted::Off:
      muted_ = false;
      break;
  }
  if (before != key()) revision_++;
}

void AlarmLogic::setBuzzer(bool on) {
  const uint8_t before = key();
  if (on) {
    cloudBuzzer_ = true;
    muted_ = false;
    dismissed_ = false;
  } else {
    // The latch is read before cloudBuzzer_ clears, because it records silencing an active alarm.
    const bool alarmActive = fireStatus() != FireStatus::Normal;
    cloudBuzzer_ = false;
    muted_ = alarmActive;
  }
  if (before != key()) revision_++;
}

void AlarmLogic::dismiss() {
  const uint8_t before = key();
  if (fireStatus() != FireStatus::Normal) {
    interruptSmoke();
    dismissed_ = true;
  }
  cloudBuzzer_ = false;
  cloudLed_ = false;
  localAlarm_ = false;
  muted_ = false;
  if (before != key()) revision_++;
}
