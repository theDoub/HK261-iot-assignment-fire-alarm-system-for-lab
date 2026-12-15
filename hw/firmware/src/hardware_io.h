#pragma once

// Hardware drivers for the buzzer and the status ring.

enum class RingColor { Off, Red, Green, Yellow };

// Configures the buzzer pin and silences the buzzer before the safety task starts.
void buzzerBegin();

// Prepares the ring and clears it. Call once, from the task that also calls setRing(): the ring
// driver waits for the end of each data transfer with no timeout.
void ringBegin();

// Drives the buzzer according to BUZZER_ACTIVE_HIGH; the pin is written only on change.
void setBuzzer(bool on);

// Lights every ring pixel in one colour and pushes it out only when the colour changes.
void setRing(RingColor color);
