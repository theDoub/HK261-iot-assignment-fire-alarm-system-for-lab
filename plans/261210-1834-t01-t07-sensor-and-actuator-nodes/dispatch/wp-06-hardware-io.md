# Hardware I/O module: smoke ADC, buzzer, LED ring

Read `dispatch/00-common-rules.md` first.

**Model:** DeepSeek V4.1 Flash 1017, effort medium. **Depends on:** the firmware skeleton (`include/config.h`, `platformio.ini`).

## Requirements

Phase 3: "Context" (ADC facts) and step 3, in `phase-03-t07-firmware-core-io-mqtt-fallback.md`.

## You own

- `hw/firmware/src/hardware_io.h` (new)
- `hw/firmware/src/hardware_io.cpp` (new)

## Interface (the integration worker codes against this; keep it)

```cpp
enum class RingColor { Off, Red, Green, Yellow };
void hardwareBegin();          // pin modes, buzzer off, 11 dB attenuation on SMOKE_PIN, ring begin + setBrightness(LED_BRIGHTNESS) + clear
int  readSmokeMv();            // average of SMOKE_SAMPLES analogReadMilliVolts(SMOKE_PIN) reads; non-blocking (no delay)
void setBuzzer(bool on);       // honours BUZZER_ACTIVE_HIGH; writes only on change
void setRing(RingColor color); // all NUM_LEDS pixels; Red at full channel value, Green/Yellow dim (about 1/8); show() only on change
```

All values come from `include/config.h`. Use single colours only, never white. No `delay()` anywhere.

## Done when

- `cd hw/firmware && ~/.platformio/penv/bin/pio run -e yolo_uno` builds. The stub `main.cpp` does not call these functions yet; that is fine.
- Check the Arduino-ESP32 ADC and Adafruit NeoPixel APIs with Context7 before writing (`/espressif/arduino-esp32`).
