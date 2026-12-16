# Fire alarm actuator node (YoloUNO / ESP32-S3)

> **Deployment status:** The two-board software is implemented, but physical acceptance and calibration remain open. Node 1 carries both sensors; Node 2 drives only the buzzer and a single red LED. Power off before wiring and complete the supervised acceptance in [setup guide section 11](../../docs/03-setup-guide.md#11-esp-now-pairing-and-hardware-acceptance) before service. The broker ACL grants pairing enrollment to the production `node2` login.

Firmware for Node 2 of the lab fire alarm system. The board receives Node 1 smoke readings over
encrypted ESP-NOW, drives a buzzer and an LED, and exposes a status page and an MQTT contract.
A lost gateway falls back to the local smoke rule, which still depends on Node 1 and the radio link.

## What the node does

- Uses the last accepted peer smoke reading in each 5 s decision window and drives the buzzer from a safety
  task that outranks everything network-related. A stalled HTTP request or MQTT socket can
  delay messages, never the alarm or the buzzer.
- Publishes its state to `lab/node2/state`, accepts commands on `lab/actuator/cmd`, and answers each
  applied or rejected command on `lab/node2/ack`.
- Treats the gateway as alive only while heartbeats keep arriving on `lab/gateway/heartbeat`. Without
  them it raises its own alarm from the smoke rule. The status page reports gateway and peer faults.
- Serves a self-contained page on port 80 (status, mute, 2 s self-test, Reconfigure (AP mode)). No
  external assets, because the hotspot may have no internet. The production page cannot change the
  broker host or credentials; those are accepted only over the setup Wi-Fi or a physical USB
  connection ([FireProvision contract](#fireprovision-contract)), so a hotspot user cannot redirect
  the node's login from the page.

### Tasks

All values are in `include/config.h`. The safety task shares core 1 with the Arduino loop.

| Task | Priority | Stack | Core | Runs |
|---|---|---|---|---|
| `safety` | 2 | 4096 B | 1 | Peer smoke decisions (5 s), peer and gateway health refresh on every wake, self-test timeout (2 s), buzzer and LED |
| `web` | 1 | 8192 B | 1 | `server.handleClient()` on its own socket, polled every 10 ms |
| `mqtt` | 1 | 8192 B | 0 | MQTT connect, `loop()`, publishes and acks |
| Arduino `loop` (priority 1) | 1 | — | 1 | Polls the peer radio and waits between polls |

The safety task wakes at least once per second and sooner for a peer timeout, decision cycle, self-test
timeout or notification. It evaluates peer readings and alarm state under the state mutex, then writes
changed GPIOs after releasing the mutex. If the safety task cannot start, the board restarts.

The web and MQTT tasks own one socket each. The MQTT task runs on the other core, so a connect or a
packet write blocked on a dead broker stalls the MQTT task only, and the page keeps answering. The web
task never reads or writes the MQTT socket; the MQTT task publishes the connectivity flag it stores
under the state mutex. A mute taken from the page wakes the MQTT task, which publishes the new state
within one poll interval.

## Wiring

| Signal | GPIO | `config.h` constant | Notes |
|---|---|---|---|
| Buzzer (MKE-M03 SIG) | 5 | `BUZZER_PIN` | `BUZZER_ACTIVE_HIGH = 1` |
| Red LED module (SIG) | 6 | `ALARM_LED_PIN` | Active high, Grove D4-D3 white wire (D3) |

Node 2 has no smoke sensor or ADC input; Node 1 sends readings over encrypted ESP-NOW.

The pins, `BUZZER_ACTIVE_HIGH` and `LOCAL_SMOKE_THRESHOLD_MV = 400` mV are **provisional**.
Verify the module supply and wiring before powering on. The WS2812/GPIO7 proposal in
[`../hardware_docs/`](../hardware_docs/) does not match this single-LED build:
[`pin_mapping/`](../hardware_docs/pin_mapping/README.txt),
[`wiring_diagram/`](../hardware_docs/wiring_diagram/README.txt),
[`calibration/`](../hardware_docs/calibration/README.txt),
[`bill_of_materials/`](../hardware_docs/bill_of_materials/README.txt).

## Setup

`include/secrets.h` is optional. When present, its macros are fallback defaults; when absent, a
fresh board has no config and starts in setup mode. Build-time defaults never override an NVS config.

1. Create the `node2` broker login using [`gateway/mosquitto.conf`](../../gateway/mosquitto.conf)
   before switching the broker to authenticated mode. Provision Wi-Fi and MQTT through the AP flow
   below, or bake defaults: `cp include/secrets.example.h include/secrets.h`, then set `WIFI_SSID`,
   `WIFI_PASSWORD`, `MQTT_HOST_DEFAULT` (the numeric hotspot IPv4 address of the laptop), and set
   `MQTT_USERNAME` (`node2`) and `MQTT_PASSWORD` (the matching broker password). The broker port is
   fixed at `8883` by `BROKER_TLS_PORT` in `include/config.h`; it is not a header or page setting.
   The gitignored `secrets.h` is never committed. An empty username connects anonymously,
   which this broker rejects.
2. Adjust `include/config.h` for the hardware: pins, `BUZZER_ACTIVE_HIGH` and
   `LOCAL_SMOKE_THRESHOLD_MV`. TCP connect and socket timeouts and the MQTT buffer
   size are there too.
3. Changing Wi-Fi, the broker host, or the MQTT credentials needs no reflash: reboot into setup mode
   from the production page (**Reconfigure (AP mode)**) and re-enter them, or send `FireProvision`
   over USB ([FireProvision contract](#fireprovision-contract)).

### Modes and boot decision

Config lives in NVS namespace `cfg` (`ssid`, `wpass`, `host`, `user`, `mpass`, `force`); it is
loaded once in `setup()` and is immutable until reboot. NVS wins when `valid()` (non-empty `ssid`,
`host`, `user`, `mpass`; `wpass` may be empty for open Wi-Fi), else `secrets.h` defaults when
present and valid, else setup mode.

| Mode | When | Behavior |
|---|---|---|
| `setup` | NVS `force` flag set, or no valid config | Open AP `FireAlarm-Node2-<last 3 MAC bytes hex>` (e.g. `FireAlarm-Node2-a1b2c3`) at `192.168.4.1`; ESP-NOW and MQTT tasks skipped; web server runs without a station connection |
| `production` | Valid config and no `force` flag | Normal paired operation. Wi-Fi loss never falls back to setup mode; the ESP-NOW dwell/pairing contract is unchanged |

### AP provisioning flow

1. Flash once and power the unprovisioned board. Join the open `FireAlarm-Node2-xxxxxx` AP from a
   phone or laptop.
2. Open `http://192.168.4.1` and enter: SSID (1–32 chars), Wi-Fi password (empty, or 8–63 for WPA2),
   MQTT host (numeric IPv4 of the laptop, 1–63 chars, no whitespace), MQTT username (1–32 chars,
   prefilled `node2`) and MQTT password (1–64 chars). Port is fixed at `8883`, TLS only.
3. Select **Save & Test Wi-Fi**. The board sets the setup flag before saving credentials, so a
   restart before activation returns to setup. Each attempt starts a fresh 20 s Wi-Fi test;
   the page polls status every 2 s. The AP follows the hotspot channel during the test, so the phone
   may briefly drop the setup AP — rejoin it and reopen the page.
4. While the tested network is still **connected**, select **Switch to Production**. The board clears the `force` flag and
   reboots into production mode.
5. To reconfigure later, select **Reconfigure (AP mode)** on the production page: the board sets
   `force` and reboots into setup mode. Join the setup AP and repeat.

Both setup APs are open. Anyone in radio range can provision an unprovisioned board or
one rebooted into setup mode. Production never accepts config changes from the hotspot LAN;
settings come only over the setup Wi-Fi or a physical USB connection.

## FireProvision contract

Both firmwares accept a settings line over USB. It uses the same settings form as the setup portal: a
JSON object with `ssid`, `wpass`, `host`, `user` and `mpass`. Node 1 accepts it only when typed
directly on the USB or serial console; commands from MQTT, the HTTP web console, rules or `Backlog`
are refused on Node 1. Node 2 listens on its USB serial port in both setup and production mode. Its
production page still accepts no settings from the hotspot.

Send settings over USB, because with `SerialSend` enabled earlier Tasmota can publish UART input.
Send the line as ASCII; JSON escapes other characters as `\uXXXX`.

| Host sends | Board answers | Effect |
|---|---|---|
| `FireProvision` | `{"FireProvision":"node1"}` or `{"FireProvision":"node2"}` | Reports the role. No change. |
| `FireProvision {json}` | `{"FireProvision":"ok"}` | Saves the settings, then restarts in production mode. |
| `FireProvision {bad json}` | `{"FireProvision":"<reason>"}` | Nothing is saved and the board does not restart. |
| Any form from a source other than the USB or serial console on Node 1 | `{"FireProvision":"refused"}` | Nothing is saved and the board does not restart. |

A rejected or refused command changes nothing. The maximum line length is 800 characters over USB
on both boards and 799 on Node 1's UART fallback; `gateway/deploy_boards.py` keeps its line at
799 characters or fewer. On Node 1 the reply arrives inside a Tasmota log line (`RSL: RESULT = {...}`);
on Node 2 it is the reply line itself. Node 1 redacts `FireProvision` input in its console logs.

The setup Wi-Fi portal stays the manual fallback, used by `gateway/setup_boards.py` and
[setup guide step 10a](../../docs/03-setup-guide.md#10a-ap-setup-no-serial). The automated
`./deploy.sh` script sends this command over USB.

## TLS

The node uses TLS on port 8883 only, without verifying the broker certificate, hostname or
validity dates. This permits the isolated lab to change hotspot addresses without regenerating a
certificate. It does not protect against a hotspot participant impersonating the broker and reading
MQTT passwords or ESP-NOW pairing keys. Keep the hotspot isolated and use a strong WPA2 password.
There is no plaintext fallback or time synchronization requirement for MQTT.

Create the broker identity and listener using [`gateway/README.md`](../../gateway/README.md).
Set the MQTT host to a reachable numeric IPv4 address of the laptop on the hotspot (build-time
default, setup AP, or the USB [`FireProvision` command](#fireprovision-contract)); a new address
requires a listener update and re-provisioning through **Reconfigure (AP mode)** or `FireProvision`,
but no certificate regeneration or reflash.

Time and stall limits: Wi-Fi association is asynchronous; a TCP connect or a later socket read/write
uses `MQTT_CONNECT_TIMEOUT_MS` (1 s), and the TLS handshake uses `MQTT_TLS_HANDSHAKE_TIMEOUT_S`
(10 s). These are per-operation settings, not a measured end-to-end reconnect bound. The waits run
in the MQTT task on core 0, not in the safety task on core 1. On hardware, time the
attempts and check peer reception, the page and local fallback while the broker is unreachable and while
TLS is refused. Record the cold-boot-to-MQTT and restore-to-MQTT times before tuning either timeout.

## Commands

PlatformIO is at `~/.platformio/penv/bin/pio` (not on `PATH`).

| Task | Command |
|---|---|
| Build | `~/.platformio/penv/bin/pio run -e yolo_uno` |
| Unit tests on the host (no board) | `~/.platformio/penv/bin/pio test -e native` |
| Flash | `~/.platformio/penv/bin/pio run -e yolo_uno -t upload` |
| Monitor (115200 baud) | `~/.platformio/penv/bin/pio device monitor -b 115200` |

The `native` environment runs `test/test_alarm_logic`, `test/test_peer_smoke` and
`test/test_provision` with Unity and the same ArduinoJson version as the device. The boot log prints
the reset reason, pins, broker host, build time, `mode=setup|production` and the SSID, and the IP
once Wi-Fi is up (`wifi: connected ip=... broker_host=...`). USB CDC is on at boot, so the monitor
follows the native USB port.

## Alarm LED

The red LED is on for `ledStatus` or the self-test, and off otherwise. Muting the buzzer does not
turn off the LED. Check the status page for connectivity and sensor health.

## MQTT contract

Client id `node2-<station MAC in hex>`. TLS 1.2+ only on port 8883, with the broker certificate
unverified. Keep-alive 5 s, socket timeout 1 s, TCP connect timeout 1 s, TLS handshake limit 10 s,
clean session. See [TLS](#tls).

| Direction | Topic | QoS / retain | Payload |
|---|---|---|---|
| Publish | `lab/node2/state` | QoS 0, not retained | `{"linkFault":false,"sensorFault":null,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}` |
| Subscribe | `lab/actuator/cmd` | QoS 1 | `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` or `{"id":18,"method":"setBuzzer","params":false}` |
| Publish | `lab/node2/ack` | QoS 0, not retained | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` or `{"id":null,"success":false,"error":"Invalid RPC command"}` |
| Subscribe | `lab/gateway/heartbeat` | QoS 0 | Any payload; only its arrival matters |
| Publish (LWT and connect) | `lab/node2/status` | QoS 0, **retained** | `offline` (will message), `online` (on every successful connect) |

State fields:

| Field | Value |
|---|---|
| `linkFault` | True when no accepted peer frame has arrived for 5 s |
| `sensorFault` | `null` when no smoke fault is reported, otherwise `warming`, `invalid`, or `saturated` |
| `buzzerStatus` / `ledStatus` | Outputs after the mute latch and the local alarm |
| `fireStatus` | `NORMAL`, `FIRE_ALARM` (cloud outputs on) or `LOCAL_ALARM` (local smoke rule) |
| `muted` | The mute latch |
| `gatewayOnline` | Heartbeat fresh as of the last check, at least once per second |

The state goes out after every successful connect, when outputs, `fireStatus`, `muted`,
`gatewayOnline`, or peer health changes, after every mute, and at least every 5 s. A failed publish
is retried after 250 ms because its revision and peer health were not recorded.

### Command rules

- Commands must be published **non-retained**. PubSubClient cannot see the retain flag, so a retained
  command would replay on every reconnect.
- `id`: an integer in the signed or unsigned 64-bit range, or a string of 1 to 32 printable ASCII
  characters (`0x20`–`0x7E`), counted on the decoded value. Anything else — including an explicit
  `null`, a float, an object or an over-long or non-printable string — fails with `"id":null` and
  `success:false`. A missing `id` is accepted and echoed as `null`, for manual tests.
- Payloads must be **under 512 bytes**. A payload of 512 bytes or more is dropped before parsing, with
  a log line and no ack. The MQTT packet buffer is 768 bytes (`MQTT_BUFFER_SIZE`), which also accommodates
  an enrollment config and MQTT framing.
- `setAlarm` needs a `params` object with boolean `buzzerStatus` and `ledStatus`, plus an optional
  boolean `muted`. `muted` latches or clears the mute in the same step, so a restore command can set
  the alarm and its mute atomically and the buzzer never sounds in between. Without `muted`, a
  `setAlarm` that keeps an alarm active leaves the mute as it is (a repeated telemetry restore must not
  undo it); one that turns both outputs off clears it if no local alarm is active. `setBuzzer` needs a boolean `params`. A JSON
  root that is not an object, unparsable JSON, or text after the value answers `"Invalid JSON
  request"`; a wrong `id`, method or params shape answers `"Invalid RPC command"`.
- On success the state is published first, then the ack, on every applied command even when nothing
  changed. **The ack follows a successful state publish only**; when the publish fails the ack is
  withheld (log line) and the gateway's retry or replay covers the command.
- The ack's `buzzerStatus` and `ledStatus` come from the state snapshot taken after notifying the
  safety task.

### What the gateway must do

- Publish `lab/gateway/heartbeat` every 5 s, and only while its cloud session is up. Any payload works;
  the node timestamps the heartbeat when its MQTT task reads it.
- Publish commands non-retained, each with a valid `id`, and treat a missing ack as retryable.
- When `lab/node2/status` becomes `online`, replay the last `setAlarm` it forwarded with
  `"muted":true` in the same params when that alarm was muted. This restores the outputs after a board
  reset or a command lost while the board was offline, without an audible step.
- Read smoke measurements from Node 1, and use Node 2 `linkFault` and `sensorFault` to observe peer health.

### Alarm state

`gatewayOnline` is true while the newest heartbeat is no older than `GATEWAY_STALE_MS` (15 s); once
stale it stays offline until the next heartbeat, which also makes the check immune to the millisecond
counter wrapping.

| Event | Effect |
|---|---|
| `setAlarm(b, l)` | `cloudBuzzer = b`, `cloudLed = l`; mute cleared when both are false and no local alarm is active |
| `setAlarm(b, l, muted:true)` | as above, and the mute latched in the same step |
| `setAlarm(b, l, muted:false)` | as above, and the mute cleared in the same step |
| `setBuzzer(true)` | `cloudBuzzer = true`, mute cleared |
| `setBuzzer(false)`, or the page's mute, while an alarm is active | `cloudBuzzer = false`, mute latched |
| `setBuzzer(false)` or mute with `fireStatus` `NORMAL` | `cloudBuzzer = false`, no latch; `cloudLed` is untouched, so the LED stays on |
| Heartbeat | Heartbeat timer restarted, gateway online |
| 5 s cycle, `smoke >= LOCAL_SMOKE_THRESHOLD_MV` (400 mV) | `highCount++`, `normalCount = 0`; counted whether or not the gateway is online |
| 5 s cycle, below the threshold | `normalCount++`, `highCount = 0` |
| Gateway turns stale with 3 highs counted and no local alarm | Local alarm at once, mute cleared: a new episode sounds even over a muted cloud alarm |
| Cycle with 3 highs counted while the gateway is offline | Same local alarm |
| Cycle with the local alarm and 3 normal counts | Local alarm clears. A mute applied during it stays if a cloud alarm is still active; otherwise mute clears. A cloud alarm muted before the local alarm sounds again unless muted during the local alarm. |
| Missing or faulty peer smoke reading | Consecutive counts reset; missing data cannot raise or clear a local alarm. A five-second peer gap reports `linkFault`; a received smoke fault reports `sensorFault`. |

Outputs: buzzer = `(cloudBuzzer || localAlarm) && !muted`; LED = `cloudLed || localAlarm`;
`fireStatus` is `LOCAL_ALARM` if a local alarm is on, else `FIRE_ALARM` if any cloud output is on, else
`NORMAL`.

**Fallback timing.** The gateway is re-checked on every safety-task wake (at least once per second), so
with three highs already counted the local buzzer sounds about **15–16 s** after the last heartbeat —
when the gateway turns stale, not at the next 5 s cycle, provided fresh peer readings continue.
The node boots with the gateway considered online and no heartbeat, so with no gateway at all it goes offline 15 s after boot.

## HTTP API

The page and the API share port 80. Every response is `Content-Type: application/json`
(`text/html` for `/`), including errors, and every reply body is a small JSON object.

| Method and path | Request | Response |
|---|---|---|
| `GET /` | — | 200 `text/html`: the status page, polled every 2 s |
| `GET /api/status` | — | 200: `{"linkFault","sensorFault","buzzerStatus","ledStatus","fireStatus","muted","gatewayOnline","mqttConnected","mqttHost","ip","rssi","uptimeS"}` |
| `POST /api/mute` | `Content-Type: application/json`, any JSON body | 200 status JSON after the safety pass; cancels a running self-test; the MQTT task publishes `lab/node2/state` as soon as it is connected |
| `POST /api/test` | `Content-Type: application/json`, any JSON body | 200 status JSON, or 409 `{"error":"alarm active"}` unless `fireStatus` is `NORMAL`. Buzzer and LED on for 2 s; not published as state |
| `POST /api/setup` | `Content-Type: application/json`, any JSON body | 200 `{"rebooting":true}`: sets the NVS `force` flag, flushes and restarts into setup mode |
| Wrong method on a known path | — | 405 with an `Allow` header and `{"error":"method not allowed"}` |
| Missing `Content-Type: application/json` on a POST | — | 415 `{"error":"unsupported media type"}` |
| Unknown path | — | 404 `{"error":"not found"}` |

The self-test ends after 2 s, earlier when an alarm starts, and at once when an accepted command or a
mute arrives. A rejected command changes nothing, so it cannot cancel the self-test.

### Setup-mode routes

Only reachable in setup mode on the open setup AP. Every POST requires
`Content-Type: application/json`; bodies are at most 512 bytes.

| Method and path | Request | Response |
|---|---|---|
| `GET /` | — | 200 `text/html`: setup page (fields, Save & Test Wi-Fi, status line, Switch to Production) |
| `POST /api/config` | JSON with `ssid`, `wpass`, `host`, `user`, `mpass` | Validates, saves to NVS without clearing `force`, starts the Wi-Fi test (AP+STA, 20 s timeout); 200 `{"saved":true}` or 400 with a field error |
| `GET /api/setup-status` | — | 200 `{"wifi":"idle"\|"testing"\|"ok"\|"fail","ip":"<sta ip or empty>","role":"node1"\|"node2","id":"<last 3 setup-AP MAC bytes hex>"}`; `id` is the suffix of the setup AP name |
| `POST /api/production` | `Content-Type: application/json`, any JSON body | Only after the test reached `ok`: clears `force`, 200 `{"rebooting":true}`, restarts into production; otherwise 409 |

## Test recipes

Run these from the repository root. The broker is TLS-only on 8883, so every `mosquitto_sub`/`pub`
takes `-p 8883 --cafile gateway/tls/broker.crt --insecure`; these CLI probes trust the local broker certificate and skip hostname verification. Replace `localhost` with the broker host and set
`BOARD_IP` to the address the board prints at boot. Run the MQTT recipes against a test broker with a
disposable `gateway` login and set `GATEWAY_MQTT_PASSWORD` locally. `-P` passes it in process
arguments; use a private Mosquitto client config instead for a real password. Fallback tests need
fresh readings from the paired Node 1 sensor or a suitable test substitute.

Subscribe to everything the node says:

```sh
mosquitto_sub -h localhost -p 8883 --cafile gateway/tls/broker.crt --insecure \
  -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t 'lab/node2/#' -v
```

Heartbeat simulator (5 s, the real gateway cadence):

```sh
while true; do
  mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/broker.crt --insecure \
    -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/gateway/heartbeat -m 1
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
```

Commands (non-retained, so no `-r`):

```sh
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/broker.crt --insecure -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":1,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}'
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/broker.crt --insecure -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":2,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true,"muted":true}}'
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/broker.crt --insecure -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '[]'
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/broker.crt --insecure -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":3,"method":"explode","params":{}}'
```

Expected: acks `{"id":1,"success":true,...}`, `{"id":2,"success":true,...}` (with the mute latched),
`{"id":null,"success":false,"error":"Invalid JSON request"}` and
`{"id":3,"success":false,"error":"Invalid RPC command"}`; a state message before each ack. A payload
of 512 bytes or more produces no ack at all.

Under supervision, confirm that plaintext on port 8883 is refused, the boot log reports
`tls=certificate_unverified`, and MQTT connects without a time source. Check that the local alarm
continues working during broker loss. Node 2 enrolls directly through `lab/pair/v1/node2/hello`,
`config`, and `ack`, using the `node2` login and the ACL grants for those topics. Follow the
[gateway pairing runbook](../../gateway/README.md#esp-now-pairing) and
[setup guide section 11](../../docs/03-setup-guide.md#11-esp-now-pairing-and-hardware-acceptance)
before relying on the actuator.

Fallback tests:

1. **Clean start, no gateway.** Boot with the heartbeat simulator stopped. The state flips
   `gatewayOnline` to false about 15 s after boot, with no alarm and the LED off.
2. **Local alarm over a muted cloud alarm.** With the heartbeat simulator running, hold the sensor
   high through three consecutive 5 s cycles so three highs are counted, then send one `setAlarm`
   with both flags true and `"muted":true` so the buzzer never sounds (state shows `muted: true`), and
   only then stop
   the heartbeat simulator while the smoke stays high. The fallback needs those three highs already
   counted: stopping the heartbeats alone, with no high smoking, never sounds the buzzer. The buzzer
   returns as `LOCAL_ALARM` when the gateway goes stale, and the LED is on.
3. **15–16 s fallback.** With heartbeats running, hold the sensor high for three consecutive 5 s
   cycles (three `highCount` steps) and keep it high, then kill the heartbeat simulator and time from
   the last heartbeat to the buzzer: 15–16 s, not 20 s.
4. **Missing or faulty reading.** Interrupt peer delivery for at least 5 s or have Node 1 report a
   smoke fault. Check `linkFault` or `sensorFault` respectively and confirm the consecutive counts
   reset. Missing data cannot clear an active local alarm; three new valid normal cycles clear it.
5. **Recovery.** Three normal cycles clear the local alarm; a heartbeat restores `gatewayOnline`
   within one cycle.

## Demo-day runbook

1. Power the board and open the serial monitor: the boot log prints `broker_host` and, once Wi-Fi is
   up, `wifi: connected ip=<board-ip>`.
2. If the hotspot or its Wi-Fi password changed, press **Reconfigure (AP mode)** on the production
   page, join the setup AP, enter the new credentials, **Save & Test Wi-Fi**, then **Switch to
   Production**. No reflash.
3. If the laptop's address changed, update the broker listener (`gateway/README.md`) and enter the
   new MQTT host the same way (Reconfigure (AP mode) → setup AP, or `FireProvision` over USB). The
   production page has no broker field, so nothing reachable over the hotspot can redirect the
   node's login.
4. Check the page: peer health is good, the gateway is online, the broker is connected, and the alarm LED is off.
5. Start the heartbeat simulator if the gateway is not running; otherwise the node is in local mode
   and can alarm from fresh Node 1 smoke readings.
6. To force an alarm without smoke: `setAlarm` with both flags true, then the page's Mute Buzzer.
   Nothing restores the cloud outputs after a board reset except the gateway replay.

If the serial log reports `mqtt: connect ... failed`, check the CONNACK state:

| State | Meaning |
|---|---|
| `4` | Bad username or password; check the configured `node2` credentials (Reconfigure (AP mode)) against the broker login. |
| `5` | Not authorized to connect; check that the username is not empty and the broker accepts the `node2` login. |

## Security notes

- The production HTTP API has **no authentication**. Anyone on the hotspot can mute, run the self-test
  and read the status. Accepted for an isolated classroom demo. It cannot change the broker host or
  the credentials; those are accepted only over the setup Wi-Fi or a physical USB connection
  ([FireProvision contract](#fireprovision-contract)). Anyone in radio range can provision an
  unprovisioned board or one rebooted into setup mode.
- Run it on the hotspot only, never on a shared or campus network.
- The `Content-Type: application/json` guard on every POST blocks drive-by form posts from a page a
  hotspot user opens; it is not a substitute for authentication. The page renders every value with
  `textContent`, so a hostile broker or sensor value cannot inject markup.
- The MQTT broker requires a login and only the `gateway` user can publish actuator commands and
  heartbeats. TLS encrypts traffic but does not verify the broker certificate. An impersonator on
  the hotspot can read broker passwords and ESP-NOW pairing keys; isolate the hotspot and use a
  strong WPA2 password.

## Known limits

- The heartbeat is timestamped when the MQTT task reads it, so it is never delayed by the web task. A
  stalled MQTT socket can still stamp it late, which only makes the gateway look younger.
- An MQTT stall can merge intermediate state publishes: a state that changed twice between two passes
  is published once, in its latest form. The ack still follows a successful publish.
- A state publish the broker refuses is retried after 250 ms, so a half-open socket does not spin the
  MQTT task; a mute taken meanwhile still supersedes that retry.
- The MQTT buffer is allocated once at boot. When `setBufferSize` fails, MQTT stays disabled for the
  whole run — no connect, no commands, no acks — while the alarm logic, the LED and the page keep
  working.
- A board reset drops the cloud outputs; recovery relies on the gateway replay of `setAlarm` with its
  `muted` flag, so a muted alarm comes back silent.
- Wi-Fi loss never enters setup mode; the board keeps its paired ESP-NOW channel dwell until Wi-Fi
  returns or someone explicitly selects **Reconfigure (AP mode)**.
- The broker host and credentials live in NVS (or build-time `secrets.h` defaults) and are immutable
  until reboot; pointing the board at a new laptop needs an updated broker listener and
  re-provisioning through the setup AP (**Reconfigure (AP mode)**) or the USB `FireProvision`
  command, not a reflash.
- TLS needs roughly 40 KB of heap during the handshake, allocated when the MQTT task connects and
  released after `stop()`. If the handshake fails for lack of memory the node logs the failure and
  keeps retrying; the alarm path is unchanged.
- Pin numbers, buzzer polarity and the smoke threshold are design candidates until the
  physical acceptance checks are recorded in [`../hardware_docs/`](../hardware_docs/).
