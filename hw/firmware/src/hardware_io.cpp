#include "hardware_io.h"

#include <Arduino.h>

#include "config.h"

void outputsBegin() {
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, BUZZER_ACTIVE_HIGH ? LOW : HIGH);
  pinMode(ALARM_LED_PIN, OUTPUT);
  digitalWrite(ALARM_LED_PIN, LOW);
}

void setOutputs(bool buzzer, bool led) {
  static bool buzzerOn = false;
  static bool ledOn = false;
  if (buzzer != buzzerOn) {
    digitalWrite(BUZZER_PIN, buzzer == BUZZER_ACTIVE_HIGH ? HIGH : LOW);
    buzzerOn = buzzer;
  }
  if (led != ledOn) {
    digitalWrite(ALARM_LED_PIN, led ? HIGH : LOW);
    ledOn = led;
  }
}
