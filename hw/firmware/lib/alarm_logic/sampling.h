#pragma once

#include <stddef.h>
#include <stdint.h>

// Sampling clock shared by the firmware and the native tests, free of Arduino calls. A smoke reading
// and the sample id that identifies it must come from the same cycle, so a state change between two
// readings cannot repeat one reading under a new id or publish the next one under the old id.

// The 5 s cycle a smoke reading is stamped with: the one being read, or the last one started when
// the due time has passed without a reading yet. It advances by one whole cycle even when the safety
// task woke late, so a stall neither skips an id nor repeats one.
uint32_t cycleForSample(uint32_t nowMs, uint32_t lastCycleMs, uint32_t cycleIntervalMs);

// The sample id of a cycle: the boot id and that cycle. Unique across reboots because the boot id
// changes, and constant across every state publish of the cycle, so actuator-only publishes repeat
// it and the gateway records the reading once.
void formatSampleId(char* out, size_t cap, const char* bootId, uint32_t cycle);
