#include "sampling.h"

#include <stdio.h>

uint32_t cycleForSample(uint32_t nowMs, uint32_t lastCycleMs, uint32_t cycleIntervalMs) {
  return lastCycleMs + (nowMs - lastCycleMs) / cycleIntervalMs * cycleIntervalMs;
}

void formatSampleId(char* out, size_t cap, const char* bootId, uint32_t cycle) {
  snprintf(out, cap, "%s-%lu", bootId, static_cast<unsigned long>(cycle));
}
