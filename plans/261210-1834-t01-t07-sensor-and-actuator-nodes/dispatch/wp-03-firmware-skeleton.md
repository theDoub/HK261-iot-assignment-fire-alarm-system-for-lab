# Firmware project skeleton (PlatformIO config, config header, secrets example)

Read `dispatch/00-common-rules.md` first.

**Model:** DeepSeek V4.1 Flash 1017, effort medium. **Depends on:** nothing.

## Requirements

Phase 3: "Context", "Files to Create / Modify" (the `platformio.ini`, `config.h` and `secrets.example.h` entries) and step 1, in `phase-03-t07-firmware-core-io-mqtt-fallback.md`.

## You own

- `hw/firmware/platformio.ini` (rewrite)
- `hw/firmware/include/config.h` (new)
- `hw/firmware/include/secrets.example.h` (new)
- `hw/firmware/src/main.cpp`, as a temporary compile-check stub only. A later worker replaces it.

## Deliverable

1. `platformio.ini`:
   - `[platformio] default_envs = yolo_uno`.
   - `[env:yolo_uno]`: `platform = espressif32@9.0.0`, `board = esp32-s3-devkitc-1`, `framework = arduino`, `monitor_speed = 115200`, `build_flags = -D ARDUINO_USB_MODE=1 -D ARDUINO_USB_CDC_ON_BOOT=1`.
   - `[common]`: `lib_deps` with `knolleary/PubSubClient`, `bblanchon/ArduinoJson` and `adafruit/Adafruit NeoPixel`. Pin each to the exact version that resolves and builds, using `@x.y.z`. Also a `[common] json_dep` line holding the same ArduinoJson pin.
   - `[env:yolo_uno]` uses `lib_deps = ${common.lib_deps}`.
   - `[env:native]`: `platform = native`, `test_framework = unity`, `lib_deps = ${common.json_dep}`, so tests run the same ArduinoJson version as the device.
   - Remove every old entry: DevKit board, unused libraries, hard-coded Wi-Fi flags, `log2file` filter.
2. `config.h`: every constant listed in Phase 3, each with a one-line comment.
   - Pins: `SMOKE_PIN 1`, `BUZZER_PIN 5`, `LED_RING_PIN 7`, each marked "confirm against hw/hardware_docs/pin_mapping".
   - Hardware: `NUM_LEDS 12`, `BUZZER_ACTIVE_HIGH 1`, `LED_BRIGHTNESS 40`, `SMOKE_SAMPLES 10`.
   - `LOCAL_SMOKE_THRESHOLD_MV 400`.
   - Timings in ms: `SAMPLE_INTERVAL_MS 1000`, `CYCLE_INTERVAL_MS 5000`, `GATEWAY_STALE_MS 15000`, `RECONNECT_INTERVAL_MS 5000`, `MQTT_CONNECT_TIMEOUT_MS 1000`.
   - PubSubClient settings in seconds: `MQTT_SOCKET_TIMEOUT_S 1`, `MQTT_KEEPALIVE_S 5`.
   - Limits: `REQUIRED_CYCLES 3`, `MQTT_BUFFER_SIZE 512`, `MAX_ID_LENGTH 32`.
   - Topic strings: `lab/node2/state`, `lab/actuator/cmd`, `lab/node2/ack`, `lab/node2/status`, `lab/gateway/heartbeat`.
   - Use `constexpr` values in a header with `#pragma once`, with no Arduino include so native tests can include it.
3. `secrets.example.h`: `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST_DEFAULT` and `MQTT_PORT` placeholders. Comments explain that the file is copied to `secrets.h`, and that the broker host can later be changed from the board's web page without reflashing.
4. Stub `src/main.cpp`. It includes `config.h`, `<WiFi.h>`, `<PubSubClient.h>`, `<ArduinoJson.h>` and `<Adafruit_NeoPixel.h>`, so library compatibility with core 4.x is proven. `setup()` prints a boot line with `esp_reset_reason()` and the pins; `loop()` is empty.

## Done when

- `cd hw/firmware && ~/.platformio/penv/bin/pio run -e yolo_uno` succeeds.
- If a library fails to compile on core 4.x, try its newest release first. If it still fails, report `DONE_WITH_CONCERNS` with the compiler error; do not switch platforms on your own.
- Report the resolved library versions.
