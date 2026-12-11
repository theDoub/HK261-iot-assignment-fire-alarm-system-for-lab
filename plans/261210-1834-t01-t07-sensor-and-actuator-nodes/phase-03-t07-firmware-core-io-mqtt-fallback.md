---
title: "Phase 3: T07 firmware core: I/O, MQTT, local fallback"
status: todo
priority: P1
effort: 6h
dependencies: [1]
---

# Phase 3: T07 firmware core: I/O, MQTT, local fallback

<!-- Updated: Red Team Session 1 - gateway heartbeat, layered alarm state, mute lifecycle, contract fixes, timeouts, modem sleep, revision counter -->
<!-- Updated: Validation Session 1 - broker host settable at runtime (NVS), local alarm re-sounds after a cloud mute, idle ring green/yellow -->

## Overview

Replace the stale PlatformIO project in `hw/firmware/` with Arduino firmware for YoloUNO #2. The firmware:
- samples SEN0570 on an ADC1 pin;
- drives the MKE-M03 buzzer and the WS2812 ring (brightness-capped);
- talks MQTT to the laptop broker and mirrors the CoreIOT RPC command semantics;
- raises a local alarm when the gateway's heartbeat goes stale.

All decision logic lives in a hardware-free library with native unit tests.

## Context

- Current state: `hw/firmware/platformio.ini` targets `esp32doit-devkit-v1` with unused libraries (`DallasTemperature`, `Adafruit_MQ135`, `ESPAsyncWebServer`); `hw/firmware/src/main.cpp` is empty.
- Command semantics to mirror: `CoreIOT/actuator_simulator.py:12-23` (`apply_command`) and `:62-74` (a JSON root that is not an object returns "Invalid JSON request"; telemetry is published before the RPC response). Also `CoreIOT/README.md` section 4.
- CoreIOT sends `setAlarm` only once on alarm Created and once on Cleared, never retries, and has no reconciliation (`CoreIOT/fire_alarm_detection.json` connections Created and Cleared; `CoreIOT/README.md:82`). The board cannot recover lost commands alone, so resync is a gateway duty (see Contract).
- Installed toolchain: PlatformIO Core 6.2.0, `espressif32` 9.0.0, Arduino-ESP32 core 4.0.0 on ESP-IDF 6.1.
  - `WiFi.begin()` is non-blocking and auto-reconnect defaults on.
  - Wi-Fi starts in modem sleep (`WIFI_PS_MIN_MODEM`, `libraries/WiFi/src/WiFiGeneric.cpp:388`), which adds up to one DTIM interval of latency per inbound packet.
  - `NetworkClient::setConnectionTimeout(ms)` exists (`libraries/Network/src/NetworkClient.h:104`).
- PubSubClient:
  - The 256-byte default buffer drops larger inbound packets silently; `publish()` fails when the packet exceeds the buffer.
  - Every connect overload with a will uses clean session, so QoS 1 commands sent while the board is offline are lost.
  - `connect()` busy-waits up to the socket timeout for CONNACK.
  - The callback payload is not null-terminated.
- ESP32-S3 ADC at 11 dB measures 0–3100 mV; `analogReadMilliVolts()` returns calibrated mV. ADC2 (GPIO11–20) is unusable while Wi-Fi is on.

## MQTT contract (consumed by the T08 gateway and T10)

| Direction | Topic | Payload and rules |
|---|---|---|
| Publish, every 5 s and on every state change | `lab/node2/state` | `{"smoke":420,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}`, where `fireStatus` ∈ `NORMAL`, `FIRE_ALARM`, `LOCAL_ALARM`, and `smoke` is `-1` when the last ADC read failed |
| Subscribe (QoS 1) | `lab/actuator/cmd` | `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` or `{"id":18,"method":"setBuzzer","params":false}` |
| Publish after every command, after the state message | `lab/node2/ack` | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` or `{"id":null,"success":false,"error":"Invalid RPC command"}` |
| Subscribe | `lab/gateway/heartbeat` | Any payload. T08 publishes it every 5 s, and only while its CoreIOT session is up. |
| LWT and online marker, retained | `lab/node2/status` | `offline` (will message), `online` (published on every connect) |

Rules for the `lab/actuator/cmd` side:
- Commands must be published non-retained. PubSubClient cannot see the retain flag, so a retained command would replay on every reconnect.
- The gateway must include `id`: an integer in the signed or unsigned 64-bit range, or a string of 1–32 printable ASCII characters (0x20–0x7E). Any other `id`, including an explicit `null`, is answered with `success:false` and `id:null`. Manual tests may omit `id`, in which case it is echoed as `null`.
- Payloads must stay under 512 bytes. The client buffer reserves room for the MQTT framing on top of that; larger messages are dropped by the client without an ack.
- When the gateway sees `lab/node2/status` = `online`, it re-sends the last cloud `setAlarm` it forwarded, followed by `setBuzzer(false)` if that alarm was muted. This covers board resets and commands lost while the board was offline.

Command rules, matching the simulator:
- A JSON root that is not an object, or JSON that does not parse, returns `"Invalid JSON request"`.
- `setAlarm` requires a `params` object whose `buzzerStatus` and `ledStatus` are both booleans.
- `setBuzzer` requires a boolean `params`.
- Anything else returns `"Invalid RPC command"`.
- On success, publish state first, then the ack, as the simulator publishes telemetry before its response. This happens on every successful command, even when nothing changed.

## Alarm state and rules

State, held in `alarm_logic`:
- `cloudBuzzer` and `cloudLed`: the outputs last commanded by the cloud.
- `localAlarm`.
- `muted`.
- `highCount` and `normalCount`, each capped at 3.
- `lastHeartbeatMs`, initialised to boot time.

Derived values:
- `gatewayOnline` = `now - lastHeartbeatMs <= GATEWAY_STALE_MS (15000)`. A board that boots with no gateway goes offline 15 s after boot.
- Buzzer = `(cloudBuzzer || localAlarm) && !muted`. LED = `cloudLed || localAlarm`.
- `fireStatus` = `LOCAL_ALARM` if `localAlarm`; otherwise `FIRE_ALARM` if `cloudBuzzer || cloudLed`; otherwise `NORMAL`.

| Event | Effect |
|---|---|
| `setAlarm(b, l)` (valid) | `cloudBuzzer=b`, `cloudLed=l`, `muted=false`. Any `setAlarm` starts or ends a cloud episode. |
| `setBuzzer(true)` | `cloudBuzzer=true`, `muted=false` |
| `setBuzzer(false)` or web mute, alarm active (`fireStatus != NORMAL`) | `cloudBuzzer=false`, `muted=true` |
| `setBuzzer(false)` or web mute, `NORMAL` | `cloudBuzzer=false`. No latch is set, and a running self-test is cancelled. |
| Heartbeat received | `lastHeartbeatMs = now` |
| 5 s cycle, `smoke >= LOCAL_SMOKE_THRESHOLD_MV` | `highCount++`, `normalCount=0`. The count runs whether or not the gateway is online. |
| 5 s cycle, below threshold | `normalCount++`, `highCount=0` |
| Cycle with `!localAlarm`, `!gatewayOnline`, `highCount == 3` | `localAlarm=true`, `muted=false`. This is a new episode, so it sounds even if a cloud alarm was muted (validation decision). |
| Gateway turns stale (checked on every safety-task wake, about once a second) with `!localAlarm` and `highCount == 3` already counted | Same effect, at once, without waiting for the next 5 s cycle. This keeps the fallback near 15–16 s after the last heartbeat instead of up to 20 s. Exceptions: a valid normal reading in the cycle that observes the transition resets the count first, so no alarm; an invalid (-1) reading in that cycle only records the gateway state, and the next refresh applies the fallback. |
| Cycle with `localAlarm` and `normalCount == 3` | `localAlarm=false`, `muted=false`. Outputs fall back to the cloud layer, so an active cloud alarm keeps its LED on. |
| Boot | Everything off, `lastHeartbeatMs = now`. Restoring an alarm after a reset relies on the gateway replay rule. |

`alarm_logic` exposes a `revision()` counter that increments on every change to the derived outputs, `fireStatus`, `muted` or `gatewayOnline`. Each consumer (ring redraw, state publish, web status) compares the counter with the last value it saw. There is no shared clear-on-read flag.

## Files to Create / Modify

- Modify: `hw/firmware/platformio.ini`.
  - `[common] lib_deps`: exact versions (`@x.y.z`) of `knolleary/PubSubClient`, `bblanchon/ArduinoJson` and `adafruit/Adafruit NeoPixel`. ArduinoJson is shared with the native env so tests run the same version as the device.
  - `[env:yolo_uno]`: `platform = espressif32@9.0.0`, `board = esp32-s3-devkitc-1`, `framework = arduino`, `monitor_speed = 115200`, `build_flags = -D ARDUINO_USB_MODE=1 -D ARDUINO_USB_CDC_ON_BOOT=1`.
  - `[env:native]`: `platform = native`, `test_framework = unity`, ArduinoJson from `[common]`.
  - `default_envs = yolo_uno`. Remove every old library and the hard-coded Wi-Fi flags.
- Create: `hw/firmware/include/config.h`, with:
  - Raw GPIO pins from Phase 1: `SMOKE_PIN`, `BUZZER_PIN`, `LED_RING_PIN`.
  - Hardware: `NUM_LEDS`, `BUZZER_ACTIVE_HIGH`, `LED_BRIGHTNESS 40`, `SMOKE_SAMPLES 10`.
  - `LOCAL_SMOKE_THRESHOLD_MV`, provisional 400 to match CoreIOT until Phase 5.
  - Timings: sample 1000 ms; cycle and publish 5000 ms; `GATEWAY_STALE_MS 15000`; reconnect interval 5000 ms; TCP connect timeout 1000 ms; PubSubClient socket timeout 1 s; keep-alive 5 s.
  - `REQUIRED_CYCLES 3`, `MQTT_BUFFER_SIZE` (534 after review: a 511-byte payload plus QoS 1 framing on the command topic), `MAX_ID_LENGTH 32`, and the five topic strings.
- Create: `hw/firmware/include/secrets.example.h`, with `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST_DEFAULT` and `MQTT_PORT`. The real `secrets.h` is gitignored (Phase 1).
- Create: `hw/firmware/lib/alarm_logic/alarm_logic.h` and `alarm_logic.cpp`: pure C++ with ArduinoJson only, implementing the state table, command parsing, ack building and `revision()`. Use wrap-safe `uint32_t` time math.
- Create: `hw/firmware/test/test_alarm_logic/test_main.cpp`, Unity tests, one or more per state-table row (see Verification).
- Create: `hw/firmware/src/hardware_io.h` and `hardware_io.cpp`: smoke ADC averaging, buzzer polarity, and the brightness-capped single-colour ring with `show()` only on change. The interface is in `dispatch/wp-06-hardware-io.md`.
- Modify: `hw/firmware/src/main.cpp`.
  - A non-blocking `loop()`.
  - Wi-Fi STA with `WiFi.setSleep(false)`.
  - MQTT connection using the broker host from NVS (`Preferences`, key `mqtt_host`, falling back to `MQTT_HOST_DEFAULT`). It uses the LWT, subscribes `lab/actuator/cmd` and `lab/gateway/heartbeat`, and publishes `online` on connect.
  - Sampling every 1 s and the 5 s cycle.
  - Rendering: keep the last-drawn tuple (buzzer, LED, `gatewayOnline`, test active) and redraw when it differs from the current values.
  - State-then-ack publishing.
  - A boot log with the reset reason, pins, Wi-Fi sleep setting, and the broker host.
  - An `#error` with a copy hint if `secrets.h` is missing.

## Execution

| Steps | Who |
|---|---|
| Step 1 | Firmware skeleton package (DeepSeek) |
| Step 2 | Alarm logic package (GLM) |
| Step 3 | Hardware I/O package (DeepSeek) |
| Steps 4–5 | Integration package (GLM) |
| Step 6 | Human, on hardware |

## Implementation Steps

1. Rewrite `platformio.ini`; add `config.h` and `secrets.example.h`. Build a stub that includes every library, to prove they compile on core 4.0.0.
2. Write `alarm_logic` and its native tests first. Run `pio test -e native` until all pass.
3. Write the hardware I/O in `src/hardware_io.cpp`.
   - Smoke: 11 dB attenuation on `SMOKE_PIN`; average 10 samples.
   - Buzzer: polarity from `BUZZER_ACTIVE_HIGH`.
   - Ring: `setBrightness(LED_BRIGHTNESS)`, single colours only. Red when the LED output is on. Otherwise dim green when the gateway is online, dim yellow when it is not (validation decision).
4. Add networking.
   - Wi-Fi: `WiFi.mode(WIFI_STA)`, `WiFi.setSleep(false)`, `WiFi.begin`.
   - Network client: `setConnectionTimeout(1000)`.
   - PubSubClient: `setBufferSize(MQTT_BUFFER_SIZE)`, `setSocketTimeout(1)`, `setKeepAlive(5)`. Worst-case block per reconnect attempt is about 2 s; attempts are 5 s apart.
   - Client ID derived from the MAC. Will `lab/node2/status` = `offline`, retained.
   - On connect: subscribe to both topics, publish `online` retained, then publish state.
   - Heartbeat messages call `onGatewayHeartbeat(now)`.
5. MQTT command callback: copy the payload with its length into a bounded buffer, then `handleCommand`, publish state, publish the ack, and log any failed publish.
6. Flash to board #2 and confirm on hardware:
   - The smoke mV reading changes near an alcohol swab, which confirms `SMOKE_PIN`.
   - `mosquitto_pub` commands drive the buzzer and ring.
   - The ring turns yellow 15 s after the heartbeat stops.

## Verification

`cd hw/firmware && pio test -e native` must cover:
- Command parsing:
  - Every simulator case: valid `setAlarm` and `setBuzzer`, a missing or non-bool key, a non-bool `setBuzzer`, an unknown method, unparseable JSON.
  - A JSON root that is not an object (`[]`, `5`) returns "Invalid JSON request".
  - `id` as an integer, a string, a 33-character string, and an object.
  - State-then-ack on a repeated `setBuzzer(false)`.
- Mute lifecycle:
  - A mute while `NORMAL` sets no latch, and a later local alarm sounds.
  - Cloud alarm, then mute, then `setAlarm(false,false)`, then a local alarm: it sounds.
  - Cloud alarm, then mute, then gateway lost with highs: the local alarm sounds.
  - A muted local alarm stays silent on further highs.
  - A mute that cancels a self-test leaves no latch (tested through the mute-in-`NORMAL` path).
- Fallback:
  - No trigger while heartbeats are fresh.
  - No trigger before 15 s of staleness.
  - Triggers on the first cycle after staleness when `highCount` is already 3, including highs that began while online.
  - Triggers 15 s after boot with no heartbeat ever seen.
  - A flapping heartbeat does not reset `highCount`.
- Layering:
  - Local clear during an active cloud alarm leaves the LED on and `fireStatus` = `FIRE_ALARM`.
  - Remote `setAlarm(false,false)` during a local alarm leaves the local alarm active.
- Other: `revision()` increments on each derived change and only then; `millis()` wrap-around.

On the build and the device:
- `cd hw/firmware && pio run -e yolo_uno` builds with no warnings from project files.
- `mosquitto_sub -h localhost -t 'lab/#' -v` shows state every 5 s and `status online`.
- `mosquitto_pub -h localhost -t lab/actuator/cmd -m '{"id":1,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}'` sounds the buzzer and turns the ring red, then a state message and an ack follow, in that order.
- `{"id":2,"method":"setBuzzer","params":false}` silences the buzzer, the ring stays red, and `muted:true` appears.
- `[]` produces an ack with "Invalid JSON request".

## Todo

- [ ] `platformio.ini` rewritten with exact, shared library versions; `config.h` and `secrets.example.h` added
- [ ] `alarm_logic` state table, command contract and native tests passing
- [ ] Smoke sampling, buzzer and ring driver in `src/hardware_io.{h,cpp}`
- [ ] Wi-Fi (sleep off) and MQTT with LWT, heartbeat subscription, NVS broker host, state-then-ack publishing
- [ ] On-device MQTT command and heartbeat-staleness tests passed; `SMOKE_PIN` confirmed

## Success Criteria

- Native tests pass, and the `yolo_uno` build succeeds.
- Every command produces the documented output change, then state, then ack.
- With the heartbeat stopped, the ring turns yellow within 15–20 s and the board keeps sampling.
- No reconnect attempt blocks `loop()` for more than about 2 s (boot-log timing).

## Risk Assessment

- Adafruit NeoPixel or PubSubClient fails to build on core 4.0.0. Signal: compile errors in the library. Response: try the library's newest release. If it still fails, pin an older `espressif32` platform with a core-3 framework, and record the change.
- Brownout reset with buzzer, ring and Wi-Fi TX on and modem sleep off. Signal: a `BROWNOUT` reset reason in the boot log, or `uptimeS` resetting. Response: lower `LED_BRIGHTNESS`, light fewer pixels, or power the ring from a separate 5 V supply with a common GND. A reset during an alarm is recovered by the gateway replay; until T08 exists, recover with a manual re-send.
- A design-doc GPIO is wrong for this board. Signal: the smoke reading is flat at about 0 or about 3100 mV, or the buzzer or ring is silent. Response: correct `config.h` from the Phase 1 map.
- T08 not built yet. Signal: no heartbeat, so the board stays in local mode. Response: during Phases 3–5, simulate the gateway with `while true; do mosquitto_pub -h localhost -t lab/gateway/heartbeat -m 1; sleep 5; done`.

## Security Considerations

Credentials live only in the gitignored `secrets.h`; the broker host in NVS is not secret. MQTT is anonymous plaintext on the isolated demo hotspot only. Any client on the broker can send commands, forge the heartbeat, or publish to Tasmota `cmnd/` topics. That is accepted for the demo and is the same trust model as the gateway design. Broker authentication belongs to the T08 plan.
