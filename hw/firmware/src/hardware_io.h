#pragma once

// Hardware drivers for the smoke sensor input, the buzzer and the status ring.

enum class RingColor { Off, Red, Green, Yellow };

// Configures the buzzer pin and silences the buzzer, and sets the smoke input to full-scale
// attenuation. Call once from setup(), before any other function here.
void buzzerBegin();

// Prepares the ring and clears it. Call once, from the task that also calls setRing(): the ring
// driver waits for the end of each data transfer with no timeout.
void ringBegin();

// Averages the valid ones of SMOKE_SAMPLES calibrated reads of SMOKE_PIN and returns
// millivolts. A read of 0 is the core's failure value and is skipped; -1 means no
// read was valid. Does not delay.
int readSmokeMv();

// Drives the buzzer according to BUZZER_ACTIVE_HIGH; the pin is written only on change.
void setBuzzer(bool on);

// Lights every ring pixel in one colour and pushes it out only when the colour changes.
void setRing(RingColor color);
