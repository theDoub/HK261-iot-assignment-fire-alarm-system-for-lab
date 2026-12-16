# Node 2 — Fire Alarm Actuator Firmware (YoloUNO / ESP32-S3)

PlatformIO (Arduino/ESP32-S3) firmware for the **Actuator Node (Node 2)** of the Lab Fire Alarm System.

Node 2 receives live smoke readings from Node 1 over **encrypted ESP-NOW**, controls the alarm buzzer and red LED, connects to the local Mosquitto broker over **MQTT TLS (`8883`)**, and hosts a self-contained web UI on port `80`. If gateway heartbeats stop, Node 2 automatically falls back to its own local smoke alarm logic.

> **Note:** Default pins, buzzer polarity, and `LOCAL_SMOKE_THRESHOLD_MV = 400` mV are provisional values. Verify your wiring and calibrate the threshold with Node 1's SEN0570 sensor before deployment.

---

## Key Capabilities & Architecture

A dedicated high-priority FreeRTOS safety task evaluates peer smoke readings and drives the buzzer/LED independently of network I/O, so a stalled MQTT socket or HTTP request never blocks alarm actuation.

| Task | Priority | Stack | Core | Responsibility |
|---|---:|---:|---:|---|
| `safety` | 2 | 4096 B | 1 | 5 s local smoke evaluation, peer/gateway liveness checks (≥ 1 Hz), 2 s self-test timeout, buzzer & LED GPIO output |
| `web` | 1 | 8192 B | 1 | On-device HTTP server (`port 80`), polled every 10 ms |
| `mqtt` | 1 | 8192 B | 0 | MQTT TLS client, state publishing, command handling, and ESP-NOW enrollment |
| Arduino `loop` | 1 | — | 1 | Polls incoming ESP-NOW radio frames |

---

## Hardware Wiring

Power off the board before wiring. Constants are defined in [include/config.h](include/config.h).

| Component | Signal | GPIO | Config Constant | Notes |
|---|---|---|---|---|
| **MKE-M03 Buzzer** | SIG | `GPIO5` | `BUZZER_PIN` | `BUZZER_ACTIVE_HIGH = 1` |
| **Red Alarm LED** | SIG | `GPIO6` | `ALARM_LED_PIN` | Active-high; stays ON when buzzer is muted during an active alarm |

---

## Build, Flash, and Test

If `pio` is not on your `PATH`, invoke `~/.platformio/penv/bin/pio` instead. Run commands from `hw/firmware/` (or add `-d hw/firmware` from the repository root).

```bash
# Build firmware
pio run -e yolo_uno

# Flash to YoloUNO over USB
pio run -e yolo_uno -t upload

# Open USB serial monitor (115200 baud, USB CDC enabled at boot)
pio device monitor -b 115200

# Run host-side native unit tests (no hardware required)
pio test -e native
```

The `native` environment runs Unity tests under `test/`: `test_alarm_logic`, `test_enrollment`, `test_peer_smoke`, `test_provision`, and `test_v1frame`.

---

## Configuration & Provisioning

Settings are stored in NVS namespace `cfg` (`ssid`, `wpass`, `host`, `user`, `mpass`, `force`) and loaded once at boot. The MQTT port is fixed at `8883` (`BROKER_TLS_PORT`, TLS only).

- **Boot mode:** If valid settings exist in NVS and `force` is not set, Node 2 boots into **Production** mode. Otherwise, if `include/secrets.h` was compiled in with valid fallback defaults, those are used; if neither is valid (or `force` is set), Node 2 starts in **Setup** mode.
- **No reflash needed for config changes:** Use the AP portal or USB `FireProvision` command.

### Option A — Setup Wi-Fi Portal (Recommended)

1. Flash and power on an unprovisioned board (or click **Reconfigure (AP mode)** on the production page).
2. Join the open setup AP `FireAlarm-Node2-<last 3 MAC bytes hex>` and open `http://192.168.4.1`.
3. Enter:
   - **Wi-Fi SSID** (1–32 chars) and **Wi-Fi Password** (empty for open Wi-Fi, or 8–63 chars for WPA2)
   - **MQTT Host** (numeric IPv4 address of the laptop broker on the hotspot)
   - **MQTT Username** (prefilled `node2`) and **MQTT Password** (matching the `node2` login in `gateway/mosquitto.passwd`)
4. Click **Save & Test Wi-Fi** (20 s test; rejoin the setup AP if the channel changes).
5. Once status shows **connected**, click **Switch to Production** to clear the `force` flag and reboot.

### Option B — USB Serial (`FireProvision`)

Node 2 listens on USB serial in both Setup and Production modes (used automatically by `../../deploy.sh`). Send ASCII lines up to 800 characters:

| Command sent over USB | Board reply | Behavior |
|---|---|---|
| `FireProvision` | `{"FireProvision":"node2"}` | Identifies board role without modifying settings |
| `FireProvision {"ssid":"...","wpass":"...","host":"...","user":"node2","mpass":"..."}` | `{"FireProvision":"ok"}` | Saves settings to NVS and reboots into Production mode |
| `FireProvision <invalid>` | `{"FireProvision":"<reason>"}` | Rejected; existing settings are unchanged |

### Option C — Compile-Time Fallback Defaults (`include/secrets.h`)

Copy [include/secrets.example.h](include/secrets.example.h) to `include/secrets.h` (gitignored) and fill in `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST_DEFAULT`, `MQTT_USERNAME`, and `MQTT_PASSWORD`. Saved NVS settings always take precedence over compiled defaults.

---

## Alarm Logic & Local Fallback

- **Gateway liveness:** `gatewayOnline` remains `true` while heartbeats arrive on `lab/gateway/heartbeat` or `lab/gateway/local` within `GATEWAY_STALE_MS` (15 s). The gateway publishes a healthy heartbeat only while its cloud detections flow, and a local-only heartbeat while the cloud is down or a dismissal is still outstanding, so both keep the gateway present and only the healthy heartbeat makes `cloudDetectionReady` true. A board with a reachable gateway but no cloud detections therefore reports `gatewayOnline = true, cloudDetectionReady = false`; a local-only heartbeat keeps the gateway online and arms the local fallback exactly like an absent gateway.
- **Smoke debounce:** Every 5 s (`CYCLE_INTERVAL_MS`), Node 2 evaluates the latest fresh ESP-NOW smoke reading from Node 1:
  - `smoke >= LOCAL_SMOKE_THRESHOLD_MV` increments `highCount` (and resets `normalCount`).
  - `smoke < LOCAL_SMOKE_THRESHOLD_MV` increments `normalCount` (and resets `highCount`).
  - `saturated` means the ADC clipped. It counts as high smoke and interrupts recovery, while `sensorFault` still reports the clipping. Missing peer frames (5 s), `warming`, and `invalid` reset both counters without raising or clearing an alarm.
- **Local fallback (`LOCAL_ALARM`):** With the gateway offline (`!gatewayOnline`) or online without cloud detections (`!cloudDetectionReady`) and `highCount >= 3`, Node 2 activates `LOCAL_ALARM` and clears any previous mute latch so a new blind-gateway episode always sounds. Three high cycles over a live local-only heartbeat sound the alarm while the gateway is still reachable; if the 3 highs were counted before heartbeats stop, the buzzer sounds within **15–16 s** of the last heartbeat. Three consecutive normal cycles clear `LOCAL_ALARM`.
- **Cloud readiness (`cloudDetectionReady`):** `true` only while the gateway is online on a healthy `lab/gateway/heartbeat`; a local-only heartbeat leaves it `false`, and it is `false` whenever `gatewayOnline` is. It is the field the gateway, dashboard and status page use to tell "gateway up" from "cloud detections flowing", and the local fallback treats it exactly like an absent gateway.
- **Outputs:**
  - `buzzerStatus = (cloudBuzzer || localAlarm) && !muted`
  - `ledStatus = cloudLed || localAlarm` (muting the buzzer never turns off the LED)
  - `fireStatus` is `LOCAL_ALARM` if local alarm is active, else `FIRE_ALARM` if either cloud output is active, else `NORMAL`.

---

## MQTT Contract

- **Client ID:** `node2-<station MAC hex>`
- **Transport:** TLS 1.2+ on port `8883` (broker certificate unverified for isolated hotspot IP changes; no plaintext fallback; no NTP time source required).
- **Timeouts:** Keep-alive `5 s`, TCP connect `1 s`, socket `1 s`, TLS handshake `10 s`, buffer `768 B`, max command payload `511 B`.

| Direction | Topic | QoS / Retain | Payload |
|---|---|---|---|
| Publish | `lab/node2/state` | QoS 0, non-retained | `{"linkFault":false,"sensorFault":null,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"dismissed":false,"gatewayOnline":true,"cloudDetectionReady":true,"ip":"192.168.1.42"}` |
| Subscribe | `lab/actuator/cmd` | QoS 1 | `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true,"muted":false}}` or `{"id":18,"method":"setBuzzer","params":false}` or `{"id":19,"method":"dismissAlarm","params":{}}` |
| Publish | `lab/node2/ack` | QoS 0, non-retained | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` |
| Subscribe | `lab/gateway/heartbeat` | QoS 0 | `1` while the gateway's cloud detections flow (arrival refreshes the presence timer and makes `cloudDetectionReady` true) |
| Subscribe | `lab/gateway/local` | QoS 0 | `1` while the gateway is up without cloud detections (arrival refreshes the presence timer; `cloudDetectionReady` stays false) |
| Publish (LWT) | `lab/node2/status` | QoS 0, **retained** | `online` on connect, `offline` on disconnect |
| Enrollment | `lab/pair/v1/node2/{hello,ack,config}` | QoS 0 | Managed by the gateway for ESP-NOW pairing |

**Command rules:**
- Publish commands **non-retained**.
- `id` must be a 64-bit integer or a 1–32 printable ASCII string (explicit `"id": null` is rejected).
- `setAlarm` accepts optional boolean `muted` to set outputs and mute state atomically.
- `dismissAlarm` accepts an object `params` (contents ignored). It clears cloud and local alarms and mute; when an alarm was active it resets both smoke counters and sets `dismissed` until the next alarm starts. With no active alarm the counters are unchanged.
- On success, Node 2 publishes `lab/node2/state` first and emits `lab/node2/ack` only if the state publish succeeds.

---

## On-Device HTTP API (`port 80`)

All `POST` requests require `Content-Type: application/json`.

### Production Mode
| Endpoint | Description |
|---|---|
| `GET /` | Self-contained HTML status page (polls `/api/status` every 2 s; banners for gateway offline and for gateway online with cloud detections paused; Mute, Dismiss, Self-Test, Reconfigure) |
| `GET /api/status` | JSON status (`linkFault`, `sensorFault`, `buzzerStatus`, `ledStatus`, `fireStatus`, `muted`, `dismissed`, `gatewayOnline`, `cloudDetectionReady`, `mqttConnected`, `mqttHost`, `ip`, `rssi`, `uptimeS`) |
| `POST /api/mute` | Latches mute during an active alarm, cancels any self-test, and wakes MQTT publish |
| `POST /api/dismiss` | Clears cloud and local alarms and mute, resets both smoke counters when an alarm was active, cancels any self-test, and publishes the changed state |
| `POST /api/test` | Runs a 2 s buzzer + LED self-test when `fireStatus` is `NORMAL` (returns `409` if alarm active) |
| `POST /api/setup` | Sets NVS `force` flag and reboots into Setup AP mode |

### Setup Mode (`http://192.168.4.1`)
| Endpoint | Description |
|---|---|
| `GET /` | Setup portal HTML page |
| `POST /api/config` | Validates and saves `ssid`, `wpass`, `host`, `user`, `mpass` to NVS and starts a 20 s Wi-Fi test |
| `GET /api/setup-status` | Returns `{"wifi":"idle\|testing\|ok\|fail","ip":"...","role":"node2","id":"..."}` |
| `POST /api/production` | Clears `force` and reboots into Production mode (returns `409` unless Wi-Fi test is `ok`) |

---

## Manual Verification Recipes

Run from the repository root with Mosquitto running (`GATEWAY_MQTT_PASSWORD` set locally and `BOARD_IP` set from the boot serial log):

```bash
# Watch Node 2 state, status, and ACKs
mosquitto_sub -h 127.0.0.1 -p 8883 --cafile gateway/tls/broker.crt --insecure \
  -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t 'lab/node2/#' -v

# Trigger alarm over MQTT (non-retained)
mosquitto_pub -h 127.0.0.1 -p 8883 --cafile gateway/tls/broker.crt --insecure \
  -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 \
  -m '{"id":1,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}'

# Dismiss via MQTT (clears the alarm and re-arms detection)
mosquitto_pub -h 127.0.0.1 -p 8883 --cafile gateway/tls/broker.crt --insecure \
  -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 \
  -m '{"id":4,"method":"dismissAlarm","params":{}}'

# Mute via on-device HTTP API
curl -s -X POST -H 'Content-Type: application/json' -d '{}' "http://$BOARD_IP/api/mute"
curl -s -X POST -H 'Content-Type: application/json' -d '{}' "http://$BOARD_IP/api/dismiss"
```

Common MQTT CONNACK errors in serial logs: state `4` means wrong username/password; state `5` means unauthorized login.

---

## Security Notes

- The production web UI has **no authentication** and is intended only for an isolated lab hotspot. It does not allow changing MQTT host or credentials; reconfiguration requires either the physical USB port or entering Setup AP mode.
- Local MQTT TLS encrypts traffic without verifying the broker certificate, so keep the 2.4 GHz hotspot isolated with a strong WPA2 password.
