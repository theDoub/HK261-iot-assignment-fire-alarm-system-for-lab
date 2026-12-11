#include "hardware_io.h"

#include <Adafruit_NeoPixel.h>
#include <Arduino.h>

#include "config.h"

namespace {

// Full-scale attenuation reaches about 3100 mV on the ESP32-S3 ADC, which covers
// the SEN0570 output range without clipping.
constexpr adc_attenuation_t SMOKE_ATTENUATION = ADC_11db;

// Colour intensity for the idle ring. Full-scale red alarms at LED_BRIGHTNESS;
// green and yellow stay at roughly an eighth of a channel so they read as status.
constexpr uint8_t DIM_CHANNEL = 255 / 8;

// Buzzer level that actually drives the buzzer, inverted for active-low modules.
constexpr uint8_t BUZZER_ACTIVE_LEVEL = BUZZER_ACTIVE_HIGH ? HIGH : LOW;
constexpr uint8_t BUZZER_IDLE_LEVEL = BUZZER_ACTIVE_HIGH ? LOW : HIGH;

Adafruit_NeoPixel ring(NUM_LEDS, LED_RING_PIN, NEO_GRB + NEO_KHZ800);

int buzzerLevel = -1;
RingColor shownColor = RingColor::Off;

uint32_t packedColor(RingColor color) {
  switch (color) {
    case RingColor::Red:
      return ring.Color(255, 0, 0);
    case RingColor::Green:
      return ring.Color(0, DIM_CHANNEL, 0);
    case RingColor::Yellow:
      return ring.Color(DIM_CHANNEL, DIM_CHANNEL, 0);
    case RingColor::Off:
    default:
      return ring.Color(0, 0, 0);
  }
}

}  // namespace

void buzzerBegin() {
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, BUZZER_IDLE_LEVEL);
  buzzerLevel = BUZZER_IDLE_LEVEL;

  analogSetPinAttenuation(SMOKE_PIN, SMOKE_ATTENUATION);
}

void ringBegin() {
  ring.begin();
  ring.setBrightness(LED_BRIGHTNESS);
  ring.clear();
  ring.show();  // a strip keeps its last colours across a reset, so push the cleared buffer once
  shownColor = RingColor::Off;
}

int readSmokeMv() {
  // The core returns 0 when ADC setup, calibration or a calibrated read fails. The
  // powered sensor never reads exactly 0 mV, so zero samples are left out of the
  // average instead of dragging it down, and a set with no valid sample reports -1.
  int32_t total = 0;
  int valid = 0;
  for (int i = 0; i < SMOKE_SAMPLES; i++) {
    const uint32_t mv = analogReadMilliVolts(SMOKE_PIN);
    if (mv > 0) {
      total += mv;
      valid++;
    }
  }
  if (valid == 0) {
    return -1;
  }
  return static_cast<int>(total / valid);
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
  ring.fill(packedColor(color));
  ring.show();
  shownColor = color;
}
