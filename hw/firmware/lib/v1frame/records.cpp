#include <records.h>

#include <cstdarg>
#include <cstdio>

namespace rx {

namespace {

// Appends to out + *used while cap holds it, including the NUL. Returns false once a line no longer
// fits, so a caller never prints a truncated record.
bool appendf(char* out, size_t cap, size_t* used, const char* fmt, ...) {
  va_list args;
  va_start(args, fmt);
  const int n = std::vsnprintf(out + *used, cap - *used, fmt, args);
  va_end(args);
  if (n < 0 || (size_t)n >= cap - *used) return false;
  *used += (size_t)n;
  return true;
}

}  // namespace

bool formatRxRecord(const Frame& f, uint32_t atMs, uint32_t gapMs, bool ahtNew, char* out,
                    size_t cap) {
  size_t used = 0;
  if (!appendf(out, cap, &used,
               "{\"ev\":\"rx\",\"at\":%lu,\"boot\":\"%s\",\"seq\":%lu,\"ms\":%lu,\"gapMs\":%lu",
               (unsigned long)atMs, f.boot, (unsigned long)f.seq, (unsigned long)f.ms,
               (unsigned long)gapMs))
    return false;
  if (f.hasSmoke) {
    if (!appendf(out, cap, &used, ",\"smoke\":%ld", (long)f.smokeMv)) return false;
  } else {
    if (!appendf(out, cap, &used, ",\"smokeFault\":\"%s\"", smokeFaultName(f.fault))) return false;
  }
  if (f.hasAht) {
    if (!appendf(out, cap, &used, ",\"ahtMs\":%lu,\"ahtNew\":%s,\"temperature\":%.2f,\"humidity\":%.2f",
                 (unsigned long)f.ahtMs, ahtNew ? "true" : "false", (double)f.temperature,
                 (double)f.humidity))
      return false;
  }
  return appendf(out, cap, &used, "}");
}

bool formatStatsRecord(const PeerSession& s, uint32_t nowMs, const char* wifi, const char* radio,
                       uint8_t channel, char* out, size_t cap) {
  const RxCounters& c = s.counters();
  const uint32_t age = s.peerAgeMs(nowMs);
  size_t used = 0;
  if (!appendf(out, cap, &used,
               "{\"ev\":\"stats\",\"at\":%lu,\"ch\":", (unsigned long)nowMs))
    return false;
  if (channel == 0) {
    if (!appendf(out, cap, &used, "null")) return false;
  } else if (!appendf(out, cap, &used, "%u", (unsigned)channel)) {
    return false;
  }
  if (!appendf(out, cap, &used,
               ",\"wifi\":\"%s\",\"radio\":\"%s\",\"peer\":\"%s\",\"peerAgeMs\":%lu,"
               "\"n\":{\"accepted\":%lu,\"boots\":%lu,\"ahtUpdates\":%lu",
               wifi, radio, s.peerLive(nowMs) ? "ok" : "missing", (unsigned long)age,
               (unsigned long)c.accepted, (unsigned long)c.boots, (unsigned long)c.ahtUpdates))
    return false;
  for (size_t i = 1; i < (size_t)Reject::Count; ++i) {
    if (!appendf(out, cap, &used, ",\"%s\":%lu", rejectName((Reject)i),
                 (unsigned long)c.rejects[i]))
      return false;
  }
  return appendf(out, cap, &used, "}}");
}

}  // namespace rx
