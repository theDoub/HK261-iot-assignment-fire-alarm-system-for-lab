# Firmware integration: Wi-Fi, MQTT, web server, main loop

Read `dispatch/00-common-rules.md` first.

**Model:** GLM-5.4, effort high. **Depends on:** the alarm logic library, the hardware I/O module, the status page, and the firmware skeleton.

## Requirements

- Phase 3: "Context", "MQTT contract", "Alarm state and rules", steps 4–5, and the device-independent parts of "Verification", in `phase-03-t07-firmware-core-io-mqtt-fallback.md`.
- Phase 4: all of it except the README, in `phase-04-t07-on-device-web-server.md`. The HTTP API table is authoritative.
- Use the interfaces in `lib/alarm_logic/alarm_logic.h`, `src/hardware_io.h` and `src/web_page.h` as they are. If one is insufficient, ask the coordinator; do not edit it.

## You own

- `hw/firmware/src/main.cpp` (replace the stub)

## Deliverable

- **Build guard:** `#if !__has_include("secrets.h")` then `#error` with a copy hint.
- **`setup()`:**
  - Serial and a boot log (reset reason, pins, Wi-Fi sleep off, broker host, build time).
  - `hardwareBegin()`.
  - Broker host from `Preferences` (namespace `firealarm`, key `mqtt_host`), falling back to `MQTT_HOST_DEFAULT`.
  - Wi-Fi: `WiFi.mode(WIFI_STA)`, `WiFi.setSleep(false)`, `WiFi.begin`.
  - Network client: `setConnectionTimeout(MQTT_CONNECT_TIMEOUT_MS)`.
  - PubSubClient: `setBufferSize(MQTT_BUFFER_SIZE)`, `setSocketTimeout(MQTT_SOCKET_TIMEOUT_S)`, `setKeepAlive(MQTT_KEEPALIVE_S)`.
  - Use only `config.h` constants; no literal timings.
  - Web routes registered; the server is started once Wi-Fi is connected.
- **`loop()`, non-blocking:**
  - `server.handleClient()` and `mqtt.loop()`.
  - Reconnect every `RECONNECT_INTERVAL_MS` when Wi-Fi is up and MQTT is down. Client ID derived from the MAC; will `lab/node2/status` = `offline`, retained.
  - On a successful connect:
    - Subscribe to `lab/actuator/cmd` at QoS 1 and to `lab/gateway/heartbeat`.
    - Publish `online`, retained.
    - Publish state.
  - Sample smoke every `SAMPLE_INTERVAL_MS`.
  - Every `CYCLE_INTERVAL_MS`: call `onSmokeCycle(smoke, now)`, then publish state.
  - Render: keep the last-drawn tuple (`buzzer`, `led`, `gatewayOnline`, `testActive`), and call `setBuzzer`/`setRing` whenever it differs from the current values.
    - Ring red if `led` or the test is active.
    - Otherwise green when the gateway is online, yellow when not.
  - Publish state immediately whenever `revision()` differs from the last published revision.
- **MQTT callback:**
  - Heartbeat topic: call `onGatewayHeartbeat(now)`.
  - Command topic, in this order:
    1. Copy the payload with its length into a bounded buffer.
    2. Call `handleCommand`.
    3. Render.
    4. Publish state. Do this on every successful command; it is also correct after a failed one.
    5. Publish the ack.
    6. Log any `publish()` that returns false.
- **Web:** `/`, `/api/status`, `/api/mute`, `/api/test` and `/api/config`, exactly as in the Phase 4 HTTP API table.
  - POST requires `Content-Type: application/json`, else 415. Wrong method on a known path returns 405; an unknown path returns 404.
  - Self-test timer with cancel-on-command and cancel-on-mute semantics.
  - `/api/config` validates the host, saves it to NVS, then disconnects MQTT so the next attempt uses the new host.
  - Serialise JSON with ArduinoJson into stack buffers; no `String` concatenation in handlers. Serve the page with `send_P`.
- Log the board IP and broker host once when Wi-Fi connects.

## Done when

- `cd hw/firmware && ~/.platformio/penv/bin/pio run -e yolo_uno` builds with no warnings from project files. Use a local gitignored `secrets.h` copied from the example.
- `~/.platformio/penv/bin/pio test -e native` still passes.
- Your report lists every place the loop can block and its bound. The expected worst case is about 2 s per reconnect attempt.
