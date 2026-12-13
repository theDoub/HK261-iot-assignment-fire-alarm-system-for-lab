#include "alarm_logic.h"

#include <ArduinoJson.h>
#include <string.h>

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

void putId(JsonDocument& ack, JsonVariantConst id) {
  if (id.isUnbound()) {
    ack["id"] = nullptr;
  } else if (id.is<int64_t>()) {
    ack["id"] = id.as<int64_t>();
  } else if (id.is<uint64_t>()) {
    ack["id"] = id.as<uint64_t>();
  } else {
    ack["id"] = id.as<JsonString>();
  }
}

// Serializes into ackOut and reports whether the whole ack fit.
bool emit(JsonDocument& ack, char* ackOut, size_t ackCap) {
  const bool fits = measureJson(ack) < ackCap;  // serializeJson would truncate instead
  if (fits) {
    serializeJson(ack, ackOut, ackCap);
  } else if (ackCap > 0) {
    ackOut[0] = '\0';
  }
  return fits;
}

bool writeFailure(char* ackOut, size_t ackCap, JsonVariantConst id, const char* error) {
  JsonDocument ack;
  putId(ack, id);
  ack["success"] = false;
  ack["error"] = error;
  return emit(ack, ackOut, ackCap);
}

}  // namespace

AlarmLogic::AlarmLogic(const AlarmConfig& cfg, uint32_t bootMs)
    : cfg_(cfg), lastHeartbeatMs_(bootMs) {}

bool AlarmLogic::handleCommand(const char* payload, size_t len, char* ackOut, size_t ackCap) {
  CountingReader reader{payload, len};
  JsonDocument doc;
  const DeserializationError err = deserializeJson(doc, reader);
  if (err || !doc.is<JsonObjectConst>() || !isBlank(payload + reader.pos, len - reader.pos)) {
    writeFailure(ackOut, ackCap, JsonVariantConst(), "Invalid JSON request");
    return false;
  }
  const JsonVariantConst id = doc["id"];
  const bool idOk = isAcceptedId(id, cfg_.maxIdLength);
  // The parser is lenient (it accepts single-quoted strings and unquoted keys); an accepted
  // risk, so only the decoded values are validated.
  const JsonString method = doc["method"].as<JsonString>();
  const JsonVariantConst params = doc["params"];
  const bool isAlarm = method == JsonString("setAlarm");
  const bool isBuzzer = method == JsonString("setBuzzer");
  const JsonVariantConst muted = params["muted"];
  const bool valid = idOk && (isAlarm ? params.is<JsonObjectConst>() &&
                                          params["buzzerStatus"].is<bool>() &&
                                          params["ledStatus"].is<bool>() &&
                                          (muted.isUnbound() || muted.is<bool>())
                                    : isBuzzer && params.is<bool>());
  if (!valid) {
    writeFailure(ackOut, ackCap, idOk ? id : JsonVariantConst(), "Invalid RPC command");
    return false;
  }

  if (isAlarm) {
    setAlarm(params["buzzerStatus"].as<bool>(), params["ledStatus"].as<bool>(),
             muted.isUnbound() ? Muted::Keep : muted.as<bool>() ? Muted::On : Muted::Off);
  } else {
    setBuzzer(params.as<bool>());
  }
  JsonDocument ack;
  putId(ack, id);
  ack["success"] = true;
  ack["buzzerStatus"] = outputs().buzzer;
  ack["ledStatus"] = outputs().led;
  return emit(ack, ackOut, ackCap);
}

void AlarmLogic::onGatewayHeartbeat(uint32_t nowMs) {
  const uint8_t before = key();
  lastHeartbeatMs_ = nowMs;
  online_ = true;
  if (before != key()) revision_++;
}

// Starts the local alarm when the gateway is offline with enough highs already counted. It is a
// new local episode of its own, so it sounds even over a muted cloud alarm.
void AlarmLogic::startFallback() {
  if (!online_ && !localAlarm_ && highCount_ == cfg_.requiredCycles) {
    localAlarm_ = true;
    muted_ = false;
  }
}

// Updates the gateway state and starts the local alarm when the gateway has gone stale with
// enough highs already counted, so the alarm does not wait for the next smoke cycle.
void AlarmLogic::updateGateway(uint32_t nowMs) {
  online_ = heartbeatFresh(nowMs);
  startFallback();
}

void AlarmLogic::refreshGateway(uint32_t nowMs) {
  const uint8_t before = key();
  updateGateway(nowMs);
  if (before != key()) revision_++;
}

void AlarmLogic::onSmokeCycle(int smokeMv, uint32_t nowMs) {
  const uint8_t before = key();
  online_ = heartbeatFresh(nowMs);
  // A negative reading is no valid reading: it changes neither count and never raises or
  // clears the local alarm, so a fallback due at this staleness waits for the next
  // refreshGateway call or valid cycle.
  if (smokeMv >= 0) {
    if (smokeMv >= cfg_.localThresholdMv) {
      if (highCount_ < cfg_.requiredCycles) highCount_++;
      normalCount_ = 0;
    } else {
      if (normalCount_ < cfg_.requiredCycles) normalCount_++;
      highCount_ = 0;
    }
    // Counted first, so a normal reading at the stale transition cancels the fallback.
    startFallback();
    if (localAlarm_ && normalCount_ == cfg_.requiredCycles) {
      // The latch belongs to the cloud layer and a local alarm ignores it, so clearing the local
      // alarm keeps it: a cloud alarm that is still active stays muted.
      localAlarm_ = false;
    }
  }
  if (before != key()) revision_++;
}

// Once stale, only a heartbeat brings the gateway back, so the counter wrap cannot fake it.
// The age is signed: a heartbeat stamped later than nowMs (a caller that read its clock first)
// counts as fresh, not as one counter period old.
bool AlarmLogic::heartbeatFresh(uint32_t nowMs) const {
  const int32_t age = static_cast<int32_t>(nowMs - lastHeartbeatMs_);
  return online_ && (age < 0 || age <= static_cast<int32_t>(cfg_.gatewayStaleMs));
}

bool AlarmLogic::gatewayOnline(uint32_t) const { return online_; }

// Packs every value that revision() tracks.
uint8_t AlarmLogic::key() const {
  const Outputs o = outputs();
  return static_cast<uint8_t>(o.buzzer | (o.led << 1) | (muted_ << 2) | (online_ << 3) |
                              (static_cast<int>(fireStatus()) << 4));
}

void AlarmLogic::setAlarm(bool buzzer, bool led, Muted mute) {
  const uint8_t before = key();
  cloudBuzzer_ = buzzer;
  cloudLed_ = led;
  // Trimming is not a mute: without a latch from the command, any alarm change clears it.
  switch (mute) {
    case Muted::Keep:
      if (!buzzer && !led) muted_ = false;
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
  } else {
    // The latch is read before cloudBuzzer_ clears, because it records silencing an active alarm.
    const bool alarmActive = fireStatus() != FireStatus::Normal;
    cloudBuzzer_ = false;
    muted_ = alarmActive;
  }
  if (before != key()) revision_++;
}
