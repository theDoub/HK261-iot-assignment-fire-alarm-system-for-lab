#include <frame_v1.h>

#include <cmath>
#include <cstring>

#include <ArduinoJson.h>

namespace rx {

const char* rejectName(Reject r) {
  switch (r) {
    case Reject::None: return "";
    case Reject::Empty: return "empty";
    case Reject::Oversize: return "oversize";
    case Reject::Malformed: return "malformed";
    case Reject::Version: return "version";
    case Reject::Boot: return "boot";
    case Reject::Number: return "number";
    case Reject::Channel: return "channel";
    case Reject::Peer: return "peer";
    case Reject::Duplicate: return "duplicate";
    case Reject::OutOfOrder: return "outOfOrder";
    case Reject::StaleBoot: return "staleBoot";
    case Reject::QueueFull: return "queueFull";
    case Reject::Count: break;
  }
  return "";
}

const char* smokeFaultName(SmokeFault f) {
  switch (f) {
    case SmokeFault::None: return "";
    case SmokeFault::Warming: return "warming";
    case SmokeFault::Invalid: return "invalid";
    case SmokeFault::Saturated: return "saturated";
  }
  return "";
}

namespace {

bool isLowerHexBoot(const char* s) {
  if (s == nullptr || std::strlen(s) != kBootIdChars) return false;
  for (size_t i = 0; i < kBootIdChars; ++i) {
    const char c = s[i];
    if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
  }
  return true;
}

bool isSpace(char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r'; }

// ArduinoJson stops after one value, so the end of the top-level object is found here and the rest
// of the buffer must hold nothing but whitespace; ArduinoJson already rejected invalid syntax.
bool oneObjectOnly(const char* data, size_t len) {
  size_t i = 0;
  while (i < len && isSpace(data[i])) ++i;
  if (i >= len || data[i] != '{') return false;
  int depth = 0;
  bool inString = false;
  bool escaped = false;
  for (; i < len; ++i) {
    const char c = data[i];
    if (inString) {
      if (escaped) escaped = false;
      else if (c == '\\') escaped = true;
      else if (c == '"') inString = false;
    } else if (c == '"') {
      inString = true;
    } else if (c == '{' || c == '[') {
      ++depth;
    } else if (c == '}' || c == ']') {
      if (--depth <= 0) {
        ++i;
        break;
      }
    }
  }
  if (depth != 0) return false;
  for (; i < len; ++i)
    if (!isSpace(data[i])) return false;
  return true;
}

bool parseFault(JsonVariantConst v, SmokeFault& out) {
  const char* s = v.as<const char*>();
  if (s == nullptr) return false;
  if (std::strcmp(s, "warming") == 0) out = SmokeFault::Warming;
  else if (std::strcmp(s, "invalid") == 0) out = SmokeFault::Invalid;
  else if (std::strcmp(s, "saturated") == 0) out = SmokeFault::Saturated;
  else return false;
  return true;
}

}  // namespace

Reject parseFrameV1(const char* data, size_t len, Frame& out) {
  out = Frame{};
  if (data == nullptr || len == 0) return Reject::Empty;
  if (len > kMaxFrameBytes) return Reject::Oversize;

  JsonDocument doc;
  const DeserializationError err = deserializeJson(doc, data, len);
  if (err || !oneObjectOnly(data, len)) return Reject::Malformed;

  JsonObjectConst o = doc.as<JsonObjectConst>();
  if (o.isNull()) return Reject::Malformed;

  const JsonVariantConst ver = o["v"];
  if (!ver.is<uint32_t>() || ver.as<uint32_t>() != 1) return Reject::Version;

  const JsonVariantConst boot = o["boot"];
  if (!boot.is<const char*>() || !isLowerHexBoot(boot.as<const char*>())) return Reject::Boot;
  std::memcpy(out.boot, boot.as<const char*>(), kBootIdChars + 1);

  const JsonVariantConst seq = o["seq"];
  const JsonVariantConst ms = o["ms"];
  if (!seq.is<uint32_t>() || !ms.is<uint32_t>()) return Reject::Number;
  out.seq = seq.as<uint32_t>();
  out.ms = ms.as<uint32_t>();

  const JsonVariantConst smoke = o["smoke"];
  const JsonVariantConst fault = o["smokeFault"];
  if (!smoke.isNull() && !fault.isNull()) return Reject::Channel;
  if (!smoke.isNull()) {
    if (!smoke.is<int32_t>()) return Reject::Number;
    const int32_t mv = smoke.as<int32_t>();
    // The sender excludes zero reads and reports 3100 mV and up as saturated.
    if (mv <= 0 || mv >= 3100) return Reject::Number;
    out.hasSmoke = true;
    out.smokeMv = mv;
  } else {
    // A snapshot with neither channel would read as an all-clear downstream.
    if (fault.isNull()) return Reject::Channel;
    if (!parseFault(fault, out.fault)) return Reject::Channel;
  }

  const JsonVariantConst ahtMs = o["ahtMs"];
  const JsonVariantConst temperature = o["temperature"];
  const JsonVariantConst humidity = o["humidity"];
  if (!ahtMs.isNull()) {
    if (!ahtMs.is<uint32_t>()) return Reject::Number;
    if (temperature.isNull() || humidity.isNull()) return Reject::Channel;
    if (!temperature.is<float>() || !humidity.is<float>()) return Reject::Number;
    const float t = temperature.as<float>();
    const float h = humidity.as<float>();
    if (!std::isfinite(t) || !std::isfinite(h)) return Reject::Number;
    const uint32_t measuredAt = ahtMs.as<uint32_t>();
    if (out.ms - measuredAt < 30000u) {
      out.hasAht = true;
      out.ahtMs = measuredAt;
      out.temperature = t;
      out.humidity = h;
    }
  } else if (!temperature.isNull() || !humidity.isNull()) {
    return Reject::Channel;
  }

  return Reject::None;
}

}  // namespace rx
