# Fire alarm sensor node (YoloUNO / ESP32-S3)

Firmware for node 2 of the lab fire alarm system. The board reads the SEN0570 smoke sensor, drives a
buzzer and a WS2812 ring, and exposes a status page and an MQTT contract. The alarm works without the
network: a cloud command and a local smoke rule both raise it, and a lost gateway falls back to the
local rule.

## What the node does

- Samples the smoke sensor every second, decides on a 5 s cycle, and drives the buzzer from a safety
  task that outranks everything network-related. A stalled HTTP request, MQTT socket or ring write can
  delay messages, never the alarm or the buzzer.
- Publishes its state to `lab/node2/state`, accepts commands on `lab/actuator/cmd`, and answers each
  applied or rejected command on `lab/node2/ack`.
- Treats the gateway as alive only while heartbeats keep arriving on `lab/gateway/heartbeat`. Without
  them it raises its own alarm from the smoke rule, and with no alarm it shows the ring dim yellow.
- Serves a self-contained page on port 80 (status, mute, 2 s self-test, broker host). No external
  assets, because the hotspot may have no internet.

### Tasks

All values are in `include/config.h`. The safety and ring tasks share core 1 with the Arduino loop.

| Task | Priority | Stack | Core | Runs |
|---|---|---|---|---|
| `safety` | 2 | 4096 B | 1 | Smoke sampling (1 s), alarm cycle (5 s), gateway refresh on every wake, self-test timeout (2 s), buzzer |
| `ring` | 1 | 2048 B | 1 | Waits on a one-slot colour queue and writes the ring |
| Arduino `loop` (priority 1) | 1 | — | 1 | Web server, MQTT loop, publishes |

The safety task sleeps until the next sample, the next cycle or the end of a self-test, whichever is
first, and is also woken by a notification from the loop after a command, a mute or a heartbeat. It
reads the ADC outside the state mutex and takes every decision time under it. The loop hands the ring
its colour through `xQueueOverwrite` and never waits for the ring. If the safety or ring task cannot
be created the board restarts rather than lose the local alarm.

## Wiring

| Signal | GPIO | `config.h` constant | Notes |
|---|---|---|---|
| Smoke analogue (SEN0570 OUT) | 1 | `SMOKE_PIN` | ADC1, 11 dB attenuation (about 3100 mV full scale) |
| Buzzer (MKE-M03 SIG) | 5 | `BUZZER_PIN` | `BUZZER_ACTIVE_HIGH = 1` |
| WS2812 ring data | 7 | `LED_RING_PIN` | 12 pixels, GRB, 800 kHz, brightness 40 |
| 5 V | — | — | Buzzer module and ring |
| 3V3 | — | — | SEN0570 VCC (never 5 V) |

Every value above — pin numbers, `NUM_LEDS = 12`, `BUZZER_ACTIVE_HIGH`, `LOCAL_SMOKE_THRESHOLD_MV =
400` mV and `LED_BRIGHTNESS` — is **provisional** until the bench checks are done. The candidates,
the "TO VERIFY" lines and the wiring order live in [`../hardware_docs/`](../hardware_docs/):
[`pin_mapping/`](../hardware_docs/pin_mapping/README.txt),
[`wiring_diagram/`](../hardware_docs/wiring_diagram/README.txt),
[`calibration/`](../hardware_docs/calibration/README.txt),
[`bill_of_materials/`](../hardware_docs/bill_of_materials/README.txt).

## Setup

1. `cp include/secrets.example.h include/secrets.h`, then set `WIFI_SSID`, `WIFI_PASSWORD`,
   `MQTT_HOST_DEFAULT`, `MQTT_PORT`, `MQTT_USERNAME` (`node2`) and `MQTT_PASSWORD` (the matching
   broker password). Create that login using [`gateway/mosquitto.conf`](../../gateway/mosquitto.conf)
   and flash the board before switching the broker to authenticated mode. The gitignored `secrets.h`
   and both MQTT credential settings are required at build time. An empty username connects
   anonymously, which this broker rejects. The broker host is only the first-boot default: it is
   read from NVS afterwards and can be changed from the page.
2. Adjust `include/config.h` for the hardware: pins, `NUM_LEDS`, `BUZZER_ACTIVE_HIGH`,
   `LOCAL_SMOKE_THRESHOLD_MV`, `LED_BRIGHTNESS`. TCP connect and socket timeouts and the MQTT buffer
   size are there too.
3. Changing the Wi-Fi or MQTT credentials needs a reflash. A new broker host does not.

## Commands

PlatformIO is at `~/.platformio/penv/bin/pio` (not on `PATH`).

| Task | Command |
|---|---|
| Build | `~/.platformio/penv/bin/pio run -e yolo_uno` |
| Unit tests on the host (no board) | `~/.platformio/penv/bin/pio test -e native` |
| Flash | `~/.platformio/penv/bin/pio run -e yolo_uno -t upload` |
| Monitor (115200 baud) | `~/.platformio/penv/bin/pio device monitor -b 115200` |

The `native` environment runs `test/test_alarm_logic` with Unity and the same ArduinoJson version as
the device. The boot log prints the reset reason, pins, broker host and build time, and the IP once
Wi-Fi is up (`wifi: connected ip=... broker_host=...`). USB CDC is on at boot, so the monitor follows
the native USB port.

## Ring colours

| Colour | Meaning |
|---|---|
| Red, full `LED_BRIGHTNESS` | Alarm LED on (`ledStatus`), a local alarm, or the self-test |
| Dim green | Gateway online, no alarm |
| Dim yellow | Gateway offline (local mode), no alarm |
| Off | Boot, while the ring task has not drawn yet |

Green and yellow use one eighth of a channel; red uses the full channel, then the strip brightness
caps current draw. The ring goes straight to red when an alarm starts and may draw a moment after the
buzzer, because the ring task runs below the safety task.

## MQTT contract

Client id `node2-<station MAC in hex>`. Broker port from `MQTT_PORT` (default 1883). Keep-alive 5 s,
socket timeout 1 s, TCP connect timeout 1 s, clean session.

| Direction | Topic | QoS / retain | Payload |
|---|---|---|---|
| Publish | `lab/node2/state` | QoS 0, not retained | `{"smoke":420,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}` |
| Subscribe | `lab/actuator/cmd` | QoS 1 | `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` or `{"id":18,"method":"setBuzzer","params":false}` |
| Publish | `lab/node2/ack` | QoS 0, not retained | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` or `{"id":null,"success":false,"error":"Invalid RPC command"}` |
| Subscribe | `lab/gateway/heartbeat` | QoS 0 | Any payload; only its arrival matters |
| Publish (LWT and connect) | `lab/node2/status` | QoS 0, **retained** | `offline` (will message), `online` (on every successful connect) |

State fields:

| Field | Value |
|---|---|
| `smoke` | Last averaged smoke reading in mV, or `-1` before the first sample and when no sample in the batch was valid |
| `buzzerStatus` / `ledStatus` | Outputs after the mute latch and the local alarm |
| `fireStatus` | `NORMAL`, `FIRE_ALARM` (cloud outputs on) or `LOCAL_ALARM` (local smoke rule) |
| `muted` | The mute latch |
| `gatewayOnline` | Heartbeat fresh as of the last check, at least once per second |

The state goes out after every successful connect, whenever the alarm state changes (outputs,
`fireStatus`, `muted`, `gatewayOnline`), and at least every 5 s — that periodic publish is also what
carries a new `smoke` value. A publish that fails is repeated on the next loop
pass, because its revision was not recorded.

### Command rules

- Commands must be published **non-retained**. PubSubClient cannot see the retain flag, so a retained
  command would replay on every reconnect.
- `id`: an integer in the signed or unsigned 64-bit range, or a string of 1 to 32 printable ASCII
  characters (`0x20`–`0x7E`), counted on the decoded value. Anything else — including an explicit
  `null`, a float, an object or an over-long or non-printable string — fails with `"id":null` and
  `success:false`. A missing `id` is accepted and echoed as `null`, for manual tests.
- Payloads must be **under 512 bytes**. A payload of 512 bytes or more is dropped before parsing, with
  a log line and no ack. The MQTT packet buffer is 534 bytes (`MQTT_BUFFER_SIZE`), which carries the
  16-character topic and QoS 1 framing on top of a 511-byte payload.
- `setAlarm` needs a `params` object with boolean `buzzerStatus` and `ledStatus`. `setBuzzer` needs a
  boolean `params`. A JSON root that is not an object, unparsable JSON, or text after the value answers
  `"Invalid JSON request"`; a wrong `id`, method or params shape answers `"Invalid RPC command"`.
- On success the state is published first, then the ack, on every applied command even when nothing
  changed. **The ack follows a successful state publish only**; when the publish fails the ack is
  withheld (log line) and the gateway's retry or replay covers the command.
- The ack's `buzzerStatus` and `ledStatus` describe the outputs **after** the safety task serviced the
  command, so an alarm raised by that pass already shows in them.
- A notification wakes the safety task before the ack snapshot is taken; the one exception is a
  safety task inside a short ADC driver lock.

### What the gateway must do

- Publish `lab/gateway/heartbeat` every 5 s, and only while its cloud session is up. Any payload works;
  the node timestamps the heartbeat when its loop reads it.
- Publish commands non-retained, each with a valid `id`, and treat a missing ack as retryable.
- When `lab/node2/status` becomes `online`, replay the last `setAlarm` it forwarded, followed by
  `setBuzzer(false)` if that alarm was muted. This restores the outputs after a board reset or a
  command lost while the board was offline.
- Treat `"smoke": -1` as an invalid reading, not as clean air.

### Alarm state

`gatewayOnline` is true while the newest heartbeat is no older than `GATEWAY_STALE_MS` (15 s); once
stale it stays offline until the next heartbeat, which also makes the check immune to the millisecond
counter wrapping.

| Event | Effect |
|---|---|
| `setAlarm(b, l)` | `cloudBuzzer = b`, `cloudLed = l`, mute cleared |
| `setBuzzer(true)` | `cloudBuzzer = true`, mute cleared |
| `setBuzzer(false)`, or the page's mute, while an alarm is active | `cloudBuzzer = false`, mute latched |
| `setBuzzer(false)` or mute with `fireStatus` `NORMAL` | `cloudBuzzer = false`, no latch; `cloudLed` is untouched, so the LED stays on |
| Heartbeat | Heartbeat timer restarted, gateway online |
| 5 s cycle, `smoke >= LOCAL_SMOKE_THRESHOLD_MV` (400 mV) | `highCount++`, `normalCount = 0`; counted whether or not the gateway is online |
| 5 s cycle, below the threshold | `normalCount++`, `highCount = 0` |
| Gateway turns stale with 3 highs counted and no local alarm | Local alarm at once, mute cleared: a new episode sounds even over a muted cloud alarm |
| Cycle with 3 highs counted while the gateway is offline | Same local alarm |
| Cycle with the local alarm and 3 normal counts | Local alarm cleared, mute cleared; the cloud layer keeps whatever it had |
| Invalid reading (`smokeMv < 0`) in a cycle | Counts unchanged, and it never raises or clears the local alarm; the gateway state is still updated |

Outputs: buzzer = `(cloudBuzzer || localAlarm) && !muted`; LED = `cloudLed || localAlarm`;
`fireStatus` is `LOCAL_ALARM` if a local alarm is on, else `FIRE_ALARM` if any cloud output is on, else
`NORMAL`.

**Fallback timing.** The gateway is re-checked on every safety-task wake (at least once per second), so
with three highs already counted the local buzzer sounds about **15–16 s** after the last heartbeat —
when the gateway turns stale, not at the next 5 s cycle. The ring turns yellow exactly when the gateway
goes stale with no alarm, and red when an alarm starts. The node boots with the gateway considered
online and no heartbeat, so with no gateway at all it goes offline 15 s after boot.

## HTTP API

The page and the API share port 80. Every response is `Content-Type: application/json`
(`text/html` for `/`), including errors, and every reply body is a small JSON object.

| Method and path | Request | Response |
|---|---|---|
| `GET /` | — | 200 `text/html`: the status page, polled every 2 s |
| `GET /api/status` | — | 200: `{"smoke","buzzerStatus","ledStatus","fireStatus","muted","gatewayOnline","mqttConnected","mqttHost","ip","rssi","uptimeS"}` |
| `POST /api/mute` | `Content-Type: application/json`, any JSON body | 200 status JSON after the safety pass; cancels a running self-test; publishes `lab/node2/state` if MQTT is connected |
| `POST /api/test` | `Content-Type: application/json`, any JSON body | 200 status JSON, or 409 `{"error":"alarm active"}` unless `fireStatus` is `NORMAL`. Buzzer on and ring red for 2 s; not published as state |
| `POST /api/config` | `{"mqttHost":"192.0.2.20"}` | 200 status JSON, or 400 `{"error":"invalid host"}`, or 500 `{"error":"storage failed"}` |
| Wrong method on a known path | — | 405 with an `Allow` header and `{"error":"method not allowed"}` |
| Missing `Content-Type: application/json` on a POST | — | 415 `{"error":"unsupported media type"}` |
| Unknown path | — | 404 `{"error":"not found"}` |

`/api/config` details:

- The host goes in the **request body only** — no query arguments; a request with any query argument,
  an empty body, or a body whose length disagrees with `Content-Length` is a 400. An empty
  `mqttHost` string resets to `MQTT_HOST_DEFAULT`. A host is 1–63 characters of `[A-Za-z0-9.-]`, and
  nothing may follow the JSON object in the body.
- The host is written to NVS (`firealarm` / `mqtt_host`) **before** anything live changes. A storage
  failure returns 500 and keeps the current broker.
- On a host change the board publishes retained `offline` to `lab/node2/status` on the **old** broker
  first, then disconnects; if that write fails it closes the socket and lets the broker publish the
  will instead. The loop then connects to the new host on its next attempt, at most 5 s later.
- A successful config POST leaves the alarm outputs and the self-test state unchanged.

The self-test ends after 2 s, earlier when an alarm starts, and at once when any command or a mute
arrives.

## Test recipes

Replace `localhost` with the broker host and set `BOARD_IP` to the address the board prints at boot.
Run the MQTT recipes against a test broker with a disposable `gateway` login and set
`GATEWAY_MQTT_PASSWORD` locally. `-P` passes it in process arguments; use a private Mosquitto
client config instead for a real password. `smoke` needs a real reading to exercise the fallback, so
those tests need the sensor or a bench substitute — the firmware never fakes one.

Subscribe to everything the node says:

```sh
mosquitto_sub -h localhost -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t 'lab/node2/#' -v
```

Heartbeat simulator (5 s, the real gateway cadence):

```sh
while true; do
  mosquitto_pub -h localhost -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/gateway/heartbeat -m 1
  sleep 5
done
```

Set the board address once (the one the boot log prints), so no recipe below needs editing:

```sh
BOARD_IP=192.0.2.50   # the address the board prints as "wifi: connected ip=..."
```

Page timing (20 requests, all `200`, each well under 0.3 s with Wi-Fi sleep off):

```sh
for i in $(seq 20); do curl -s -o /dev/null -w '%{http_code} %{time_total}\n' "http://$BOARD_IP/api/status"; done
```

POST with the JSON content type (the page's mute button; omit `-H` to see the 415):

```sh
curl -s -X POST -H 'Content-Type: application/json' -d '{}' "http://$BOARD_IP/api/mute"
curl -s -X POST -H 'Content-Type: application/json' -d '{"mqttHost":"192.0.2.20"}' "http://$BOARD_IP/api/config"
curl -s -X POST -H 'Content-Type: application/json' -d '{"mqttHost":""}' "http://$BOARD_IP/api/config"
```

Commands (non-retained, so no `-r`):

```sh
mosquitto_pub -h localhost -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":1,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}'
mosquitto_pub -h localhost -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":2,"method":"setBuzzer","params":false}'
mosquitto_pub -h localhost -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '[]'
mosquitto_pub -h localhost -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":3,"method":"explode","params":{}}'
```

Expected: acks `{"id":1,"success":true,...}`, `{"id":2,"success":true,...}` (with the mute latched),
`{"id":null,"success":false,"error":"Invalid JSON request"}` and
`{"id":3,"success":false,"error":"Invalid RPC command"}`; a state message before each ack. A payload
of 512 bytes or more produces no ack at all.

Fallback tests:

1. **Clean start, no gateway.** Boot with the heartbeat simulator stopped. The state flips
   `gatewayOnline` to false and the ring to dim yellow about 15 s after boot, with no alarm.
2. **Local alarm over a muted cloud alarm.** With the heartbeat simulator running, hold the sensor
   high through three consecutive 5 s cycles so three highs are counted, send `setAlarm` with both
   flags true and then `setBuzzer(false)` to mute it (state shows `muted: true`), and only then stop
   the heartbeat simulator while the smoke stays high. The fallback needs those three highs already
   counted: stopping the heartbeats alone, with no high smoking, never sounds the buzzer. The buzzer
   returns as `LOCAL_ALARM` when the gateway goes stale, and the ring is red.
3. **15–16 s fallback.** With heartbeats running, hold the sensor high for three consecutive 5 s
   cycles (three `highCount` steps) and keep it high, then kill the heartbeat simulator and time from
   the last heartbeat to the buzzer: 15–16 s, not 20 s.
4. **Invalid reading.** With three highs counted and the heartbeat still running, let one 5 s cycle
   read `smoke: -1`: it must neither raise the alarm nor reset the count, and the state shows
   `smoke: -1` with an unchanged `fireStatus`. Stopping the heartbeats after that invalid cycle
   still sounds the alarm 15–16 s after the last heartbeat; only three valid normal cycles clear it.
5. **Recovery.** Three normal cycles clear the local alarm; a heartbeat restores `gatewayOnline`
   within one cycle.

## Demo-day runbook

1. Power the board and open the serial monitor: the boot log prints `broker_host` and, once Wi-Fi is
   up, `wifi: connected ip=<board-ip>`.
2. If the hotspot changed, the Wi-Fi credentials changed too — reflash with the new `secrets.h`
   (`pio run -e yolo_uno -t upload`).
3. If only the laptop's address changed, open `http://$BOARD_IP/` in a browser, type the new broker
   host into the broker host field, press Save. The page answers with the new `mqttHost`, and the
   board reconnects within 5 s. Leave the field empty and Save to go back to the compiled-in default.
4. Check the page: smoke in mV, gateway online, broker connected, and the ring green.
5. Start the heartbeat simulator if the gateway is not running; otherwise the node is in local mode
   and will alarm from smoke alone.
6. To force an alarm without smoke: `setAlarm` with both flags true, then the page's Mute Buzzer.
   Nothing restores the cloud outputs after a board reset except the gateway replay.

If the serial log reports `mqtt: connect ... failed`, check the CONNACK state:

| State | Meaning |
|---|---|
| `4` | Bad username or password; check the flashed `node2` credentials against the broker login. |
| `5` | Not authorized to connect; check that the username is not empty and the broker accepts the `node2` login. |

## Security notes

- The HTTP API has **no authentication**. Anyone on the hotspot can mute, run the self-test, read the
  status and change the broker host. Accepted for an isolated classroom demo.
- Run it on the hotspot only, never on a shared or campus network.
- The `Content-Type: application/json` guard on every POST blocks drive-by form posts from a page a
  hotspot user opens; it is not a substitute for authentication. The page renders every value with
  `textContent`, so a hostile broker or sensor value cannot inject markup.
- The MQTT broker requires a login and only the `gateway` user can publish actuator commands and
  heartbeats. The listener is not encrypted; keep it on the isolated hotspot.

## Known limits

- The heartbeat is timestamped when the network loop reads it, so a loop stalled by a web request or a
  socket wait stamps it late and the gateway looks younger than it is.
- A loop stall can merge intermediate state publishes: a state that changed twice between two loop
  passes is published once, in its latest form. The ack still follows a successful publish.
- The ring may draw a moment after the buzzer, because the ring task runs below the safety task.
- The MQTT buffer is allocated once at boot. When `setBufferSize` fails, MQTT stays disabled for the
  whole run — no connect, no commands, no acks — while the alarm logic, the ring and the page keep
  working.
- A board reset drops the cloud outputs; recovery relies on the gateway replay rule.
- Pin numbers, LED count, buzzer polarity and the smoke threshold are design candidates until the
  bench checks are recorded in [`../hardware_docs/`](../hardware_docs/).
