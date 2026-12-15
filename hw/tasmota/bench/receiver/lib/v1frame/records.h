#pragma once

#include <stddef.h>
#include <stdint.h>

#include <frame_v1.h>
#include <peer_session.h>

namespace rx {

// One line per accepted frame, for matching (boot, seq) against MQTT tele/lab_node1/SENSOR:
//   {"ev":"rx","at":1234,"boot":"7ab032cf","seq":42,"ms":42000,"gapMs":1000,"smoke":420,
//    "ahtMs":40000,"ahtNew":true,"temperature":31.5,"humidity":55.0}
//   {"ev":"rx","at":2234,"boot":"7ab032cf","seq":43,"ms":43000,"gapMs":1000,"smokeFault":"invalid"}
// at and gapMs use the receiver's clock; ms and ahtMs use the sender's clock. smokeFault marks a
// sensor the sender could not use on a working link, which a missing peer never reports.
bool formatRxRecord(const Frame& f, uint32_t atMs, uint32_t gapMs, bool ahtNew, char* out,
                    size_t cap);

// Periodic counters:
//   {"ev":"stats","at":60000,"ch":6,"wifi":"up","radio":"up","peer":"ok","peerAgeMs":1200,
//    "n":{"accepted":57,"boots":1,"ahtUpdates":3,"empty":0,"oversize":0,...}}
// peerAgeMs is time since the last accepted frame, 0 before the first one; peer turns "missing" once
// that age reaches kPeerTimeoutMs and returns to "ok" on the next accepted frame. channel 0 means the
// radio could not report a channel, printed as null rather than the configured fallback.
bool formatStatsRecord(const PeerSession& s, uint32_t nowMs, const char* wifi, const char* radio,
                       uint8_t channel, char* out, size_t cap);

}  // namespace rx
