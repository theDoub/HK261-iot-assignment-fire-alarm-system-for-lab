#include "hardware_io.h"

#include <Arduino.h>

#include "config.h"

namespace {

// Buzzer level that actually drives the buzzer, inverted for active-low modules.
constexpr uint8_t BUZZER_ACTIVE_LEVEL = BUZZER_ACTIVE_HIGH ? HIGH : LOW;
constexpr uint8_t BUZZER_IDLE_LEVEL = BUZZER_ACTIVE_HIGH ? LOW : HIGH;

int buzzerLevel = -1;
RingColor shownColor = RingColor::Off;

}  // namespace

void buzzerBegin() {
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, BUZZER_IDLE_LEVEL);
  buzzerLevel = BUZZER_IDLE_LEVEL;
}

void ringBegin() {
  pinMode(LED_RING_PIN, OUTPUT);
  digitalWrite(LED_RING_PIN, LOW);
  shownColor = RingColor::Off;
}

void setBuzzer(bool on) {
  const uint8_t level = on ? BUZZER_ACTIVE_LEVEL : BUZZER_IDLE_LEVEL;
  if (level == buzzerLevel) {
    return;
  }
  digitalWrite(BUZZER_PIN, level);
  buzzerLevel = level;
}

void setRing(RingColor color) {
  if (color == shownColor) {
    return;
  }
  // Single red LED module: turn ON on Red alarm/self-test, OFF otherwise.
  digitalWrite(LED_RING_PIN, color == RingColor::Red ? HIGH : LOW);
  shownColor = color;
}
