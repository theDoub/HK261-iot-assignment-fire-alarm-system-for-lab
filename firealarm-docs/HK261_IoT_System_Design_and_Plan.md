# HK261 IoT — Lab Fire Alarm System Design and Deployment Plan

**Software status:** `main` implements the two-board system. Node 1 is the only source of smoke, temperature and humidity. Node 2 receives measurements directly from Node 1 and controls the buzzer and LED ring. The gateway reads smoke from Node 1, not from Node 2.

**Deployment status:** Hardware acceptance, calibration and live CoreIOT verification remain open. The [broker ACL](../gateway/mosquitto.acl) allows `bench_node2`, not `node2`, to enroll as the receiver. Do not run this software on the old wiring with the smoke sensor on Node 2. Keep the previous matched firmware, wiring and gateway together until the replacement passes acceptance.

## 1. System architecture

```mermaid
flowchart LR
    N1["Node 1 · Tasmota<br/>AM2301B + SEN0570"]
    N2["Node 2 · Arduino<br/>Buzzer, LED ring, web UI :80"]
    subgraph Laptop
        MQ["Mosquitto · TLS :8883"]
        GW["Python gateway · HTTP :8000"]
        UI["Local dashboard"]
    end
    Cloud["CoreIOT<br/>Alarm rules, notifications, dashboard"]
    BE["Optional Spring Boot backend"]
    App["Expo mobile app"]
    N1 -->|Encrypted ESP-NOW · 1 s| N2
    N1 <-->|Sensor reports and pairing| MQ
    N2 <-->|State, commands, heartbeat and pairing| MQ
    MQ <--> GW
    UI <-->|HTTP| GW
    GW <-->|MQTT TLS · v1/gateway/*| Cloud
    GW <-.-> BE
    BE <--> App
```

The direct radio link keeps smoke readings off the critical path through the laptop and cloud. Once paired, both boards load their keys from flash before connecting to Wi-Fi. **Local detection still depends on Node 1 and the radio link.** Node 2 has no independent smoke sensor in this design. This is a course prototype, not a certified fire alarm.

The local dashboard and CoreIOT integration do not require Docker, PostgreSQL, Spring Boot or Expo. The optional mobile bridge runs separately so backend outages do not block the gateway.

## 2. Implemented behavior

### Node 1 — sampling and delivery

The [custom Tasmota build](../hw/tasmota/build.sh) pins `v16.0.0` and includes the [AHT driver](../hw/tasmota/patches/aht2x-fresh-sample.patch), [sensor and radio driver](../hw/tasmota/patches/firealarm-node.patch) and [MQTT TLS changes](../hw/tasmota/patches/mqtt-tls.patch).

- The AM2301B uses I²C address `0x38`. The driver starts a conversion every five seconds. Failed reads do not refresh the measurement; temperature and humidity expire after 30 seconds.
- The SEN0570 uses a dedicated ADC1 input. Each one-second batch averages valid readings in millivolts, not ppm. During warm-up, invalid input or clipping, `smokeFault` replaces `smoke` with `warming`, `invalid` or `saturated`. A missing reading is not a zero.
- Each snapshot goes to the paired receiver as an encrypted ESP-NOW v1 frame of at most 250 bytes. The existing Tasmota `SENSOR` publisher sends the latest snapshot about every five seconds. It does not replay missed snapshots after reconnecting.

Both transports identify a snapshot by `(boot, seq)`. A new snapshot can carry the same temperature reading: count a new AHT conversion only when `(boot, ahtMs)` changes. See the [wire and MQTT examples](../docs/t01-tasmota-sensor-node.md#8-wire-and-mqtt-contracts).

### Node 2 — local alarm and controls

The [Arduino firmware](../hw/firmware/src/main.cpp) includes [encrypted reception and enrollment](../hw/firmware/src/peer_transport.cpp). Its [smoke input](../hw/firmware/lib/alarm_logic/peer_smoke.h) and [alarm logic](../hw/firmware/lib/alarm_logic/alarm_logic.cpp) run independently of MQTT connectivity.

| Condition | Local behavior |
|---|---|
| Fresh smoke readings | Count at most one reading per five-second decision window. |
| No accepted frame for five seconds | Report `linkFault`. Do not count readings from before the gap toward a new incident. |
| Frames arrive without valid smoke | Report `sensorFault` separately from radio loss. Missing data cannot clear an active alarm. |
| Three consecutive high windows and no gateway heartbeat for 15 seconds | Start `LOCAL_ALARM`. If three highs are already counted, do not wait for another window. A new local alarm sounds even if the cloud alarm was muted. |
| Three consecutive normal windows | Clear the local alarm. A cloud command alone cannot clear a local incident. |

The board serves status, mute and a two-second self-test on port `80` via `GET /api/status`, `POST /api/mute` and `POST /api/test`. The separate [bench receiver](../hw/tasmota/bench/receiver/README.md) records frames for comparison only. **Flashing it on Node 2 disables the buzzer and LED controls.**

### Gateway — MQTT, pairing and state

[Mosquitto](../gateway/mosquitto.conf) uses authenticated TLS 1.2 on port `8883` with per-client logins and permissions; there is no plaintext listener. The [gateway](../gateway/main.py) does not verify the local broker certificate and uses system trust for CoreIOT. Neither connection should fall back to plaintext. Accepted risk: someone on the hotspot who impersonates the broker can read the board passwords and the ESP-NOW pairing keys, while passive sniffing sees only TLS, so keep the hotspot isolated with a strong WPA2 password.

| Local MQTT topic | Direction | Contract |
|---|---|---|
| `tele/lab_node1/SENSOR` | Node 1 → gateway | Non-retained `Fire.smoke` or `Fire.smokeFault`, plus AHT values when fresh. Smoke remains usable without `TempUnit`. |
| `tele/lab_node1/LWT` | Node 1 → gateway | Retained availability. Going offline invalidates the sensor channels. |
| `lab/node2/state` | Node 2 → gateway | Outputs, alarm, mute, gateway connectivity, `linkFault` and `sensorFault`. No `smoke` or ADC `sampleId`. |
| `lab/node2/ack`, `lab/node2/status` | Node 2 → gateway | Command acknowledgments and retained availability. |
| `lab/actuator/cmd` | Gateway → Node 2 | Non-retained `setAlarm` and `setBuzzer` commands. |
| `lab/gateway/heartbeat` | Gateway → Node 2 | Every five seconds while the cloud connection is healthy. |
| `lab/pair/v1/{node1,node2}/{hello,config,ack}` | Boards ↔ gateway | Role-specific enrollment only. Each board publishes `hello` and `ack` and receives its own `config`. |

[Pairing](../gateway/pairing.py) requires local operator approval of both station addresses and the radio channel. Both devices stage the same key generation before activation. Confirm delivery at the receiver, not just from acknowledgments. The broker and gateway are trusted with the keys. Keep pairing data out of logs, HTTP, monitoring, simulation and cloud traffic.

The [parser](../gateway/parsers.py) and [state store](../gateway/state.py) track smoke and AHT freshness separately. The gateway forwards fresh measurements with `sampleTs` and reports `smokeValid` and `tempValid`. It persists desired actuator state and reconciles it after reconnects without undoing a mute for the same alarm revision.

### CoreIOT and user interfaces

- **CoreIOT:** The [cloud client](../gateway/coreiot_client.py) uses `v1/gateway/*` for `Fire_Sensor_Test` and `Fire_Actuator_Test`. The [rule chain](../CoreIOT/fire_alarm_detection.json) evaluates consecutive samples, raises an alarm after three high windows and requires three normal windows on all triggering channels to recover. Duplicate or missing samples must not clear an alarm. The [dashboard](../CoreIOT/lab_fire_alarm_system.json) supports remote mute. The notification node uses the alarm's `Created` output, not every high reading.
- **Local dashboard:** The [dashboard session](../fe/fire-smoke-figma/src/app/session.tsx) polls the [gateway HTTP API](../gateway/api.py) every two seconds through its [API client](../fe/fire-smoke-figma/src/app/api.ts). It reads `/api/state` and `/api/devices` and posts to `/api/ack` and `/api/mute`. A queued command is not proof that the physical buzzer stopped.
- **Optional mobile app:** `ENABLE_BACKEND_BRIDGE` enables the [REST bridge](../gateway/backend_bridge.py) to Spring Boot and the [Expo app](../fe/README.md) for incident creation, resolution and time-limited mute requests.

## 3. Hardware and calibration

These are **design assignments, not verified pin mappings**. Check the [parts list](../hw/hardware_docs/bill_of_materials/README.txt), [header mapping](../hw/hardware_docs/pin_mapping/README.txt) and [wiring record](../hw/hardware_docs/wiring_diagram/README.txt) against both YoloUNO ESP32-S3 boards before applying power.

| Board | Component | Supply and signal | Verify on the actual hardware |
|---|---|---|---|
| Node 1 | AM2301B | 3.3 V; SDA GPIO11, SCL GPIO12 proposed | Cable order, header labels and `I2CScan` result `0x38` |
| Node 1 | SEN0570 | 3.3 V only; analog output to a free ADC1 pin | Measure the output range. Set `FIRE_ADC_GPIO` explicitly and leave that pin unassigned in Tasmota. GPIO4 was a build-test value, not a recommendation. |
| Node 2 | MKE-M03 buzzer | 5 V; GPIO5 proposed | Signal polarity and `BUZZER_ACTIVE_HIGH` |
| Node 2 | WS2812 ring | 5 V; GPIO7 proposed | LED count, data direction and supply stability with the buzzer and Wi-Fi active. Keep brightness at 40. |

Power down before rewiring. Connect ground first and use a common ground for any external supply. Avoid boot, USB, flash and PSRAM pins. Do not infer GPIO numbers from header names or assign the smoke input to ADC2.

Remove the SEN0570 protective film and allow at least five minutes of warm-up after power-up. Record the baseline, controlled stimulus, peak, clipping and recovery in the [calibration record](../hw/hardware_docs/calibration/README.txt). A floating input can look valid; do not claim cable-fault detection without a hardware diagnostic.

**Provisional thresholds:** 400 mV for smoke and 40 °C for temperature. Set `LOCAL_SMOKE_THRESHOLD_MV` in [Arduino configuration](../hw/firmware/include/config.h) and `SMOKE_THRESHOLD` in the CoreIOT rule chain to the same measured smoke threshold. Validate `TEMP_THRESHOLD` separately.

## 4. Deployment and acceptance checklist

The following checks require actual boards or the team's CoreIOT tenant. Repository tests and [earlier simulator evidence](../CoreIOT/evidence/test_summary.md) do not establish a pass. Record measurements and image hashes in the [bench acceptance record](../docs/t01-tasmota-sensor-node.md#10-bench-acceptance).

- [ ] **Prepare an isolated bench.** Confirm the course permits Node 1 to own smoke sensing. Back up both working images, configurations, wiring, gateway and cloud settings privately. Verify the pins above. Use a fixed 2.4 GHz channel and a stable laptop IPv4 address.
- [ ] **Verify trust and access.** Follow the [broker setup](../gateway/README.md). Reject plaintext, anonymous access and unauthorized topics. Confirm both boards reach MQTT on an offline hotspot without a time source while an installed pair keeps operating.
- [ ] **Prove radio delivery before moving the sensor.** Enroll `node1` and `bench_node2` from empty storage. Interrupt staging and activation, restart, rotate keys and reject the retired peer. Measure normal operation, broker loss, AP loss and cold boot without the AP separately. Target the first frame within 10 seconds of radio readiness, at least 57 distinct frames per stable minute and no gap of five seconds or longer. Restore the AP on a different channel and verify both paths recover within 30 seconds without rebooting.
- [ ] **Verify both sensors on the isolated bench.** With power off, temporarily connect the SEN0570 to Node 1. Calibrate it and capture five healthy minutes after warm-up. Check MQTT intervals of 4–7 seconds and [compare](../hw/tasmota/bench/receiver/tools/compare_rx_mqtt.py) at least ten matching snapshots. Require three distinct AHT conversions before and after a broker outage and continued conversions over radio during it. Test stale AHT, warm-up, invalid ADC, saturation and sender restart. Restore the previous wiring before returning to service.
- [ ] **Enable the actuator receiver under supervision.** Stop Mosquitto, revoke `bench_node2` and move its three exact receiver enrollment grants to `node2` without changing actuator grants. Restart the broker, update and rerun the [broker ACL tests](../gateway/tests/test_pairing.py) with `PAIRING_DOCKER_TEST=1`, and verify the retired login fails. Repeat enrollment, replacement and radio checks using the actuator firmware.
- [ ] **Verify local safety and controls.** With three high windows already counted, stop heartbeats and measure `LOCAL_ALARM` at 15–16 seconds. Drop the peer during the alarm and confirm no false clear. Test mute, self-test, LED behavior, HTTP response time (target under 300 ms), power stability and recovery without unintended unmuting.
- [ ] **Verify CoreIOT and the dashboards.** Configure the [notification template and target](../CoreIOT/configure_notifications.py) with real tenant IDs. Connect the rule chain after `Save Timeseries` without overwriting the tenant's root chain. Check both devices and partial telemetry. One high window followed by recovery must produce no alarm. Three consecutive highs followed by sustained highs must produce one incident and one notification. Verify mute, reconnect, three normal windows, and the local dashboard's acknowledgment and mute feedback. Test with the optional backend off, then on if claiming N05.
- [ ] **Switch the complete system together.** Rehearse rollback first. Schedule a supervised outage, power down, install the matched wiring, firmware, gateway, ACL and thresholds, then repeat warm-up and end-to-end checks. Update deployment guides only after the checks pass.

**If a check fails:** Stop the demonstration. Follow the [rollback procedure](../docs/t01-tasmota-sensor-node.md#rollback). Restore the previous wiring and compatible software as a set, without restoring revoked keys or plaintext MQTT. Images built before this change trust only the old lab CA and wait for a synchronized clock, so they cannot connect to the new self-signed broker; a rollback needs the old lab CA identity they were built for. Verify fresh smoke on `lab/node2/state` only for that previous setup, plus Node 1 temperature and local fallback. Never mix the two layouts.

## 5. Course requirements and evidence

Weights are rubric values, not awarded marks. The technical criteria total 8 points, the report contributes up to 2 and the optional extension adds up to 1, with a final cap of 10.

| Criterion | Weight | Implementation or test evidence |
|---|---:|---|
| T01 · Sensor node | 0.5 | [Snapshot tests](../hw/tasmota/tests/fire-snapshot-test.cpp), [pairing tests](../hw/tasmota/tests/fire-pair-test.cpp) |
| T07 · Local communication and actuators | 1.0 | [Peer input tests](../hw/firmware/test/test_peer_smoke/test_main.cpp), [alarm tests](../hw/firmware/test/test_alarm_logic/test_main.cpp) |
| T08 · Local gateway | 1.0 | [Gateway tests](../gateway/tests/test_gateway.py), [pairing and ACL tests](../gateway/tests/test_pairing.py) |
| T10 · LAN dashboard | 1.0 | [Dashboard session tests](../fe/fire-smoke-figma/tests/session.test.ts) |
| T11 · CoreIOT dashboard | 1.0 | [Dashboard checks](../CoreIOT/test_dashboard.js) |
| T12 · Detection rules | 1.0 | [Rule-chain checks](../CoreIOT/test_detection.js) |
| T13 · Notifications | 0.5 | [Notification configuration](../CoreIOT/configure_notifications.py); live delivery still needs tenant evidence |
| T15 · CoreIOT gateway | 2.0 | [Service tests](../gateway/tests/test_service.py), [simulator](../CoreIOT/gateway_simulator.py) |
| N05 · Optional mobile integration | +1.0 | [Bridge tests](../gateway/tests/test_backend_bridge.py) |

For submission, prepare a 5–10 minute demonstration and a PDF report distinguishing reused components from team contributions. Include measured results and sanitized captures only. Exclude passwords, private keys, pairing payloads, flash backups and raw Tasmota `STATE` messages.
