# CoreIOT — Lab Fire Alarm System

Cloud configuration and simulation handover for the Lab Fire Alarm System (ThingsBoard / CoreIOT v4.3.x).

## 1. Configure CoreIOT

1. **Provision devices (two options):**
   - **Gateway mode (recommended for real hardware / T15):** Create one Gateway device in the target tenant (tick **Is gateway**) and obtain its access token privately. When the laptop gateway connects via `v1/gateway/connect`, CoreIOT automatically creates and binds the two sub-devices `Fire_Sensor_Test` and `Fire_Actuator_Test`. Do not pre-create standalone devices with those exact names if you want the Gateway to own them.
   - **Direct simulator mode (standalone testing):** Create two devices named `Fire_Sensor_Test` and `Fire_Actuator_Test` and obtain their separate access tokens privately. Never commit credentials or tokens.
2. **Import Rule Chain (`fire_alarm_detection.json`):**
   - Import `fire_alarm_detection.json` under **Rule chains** (non-root rule chain).
   - Open the existing **Root Rule Chain**, add a **Rule Chain** flow node pointing to `Fire Alarm Detection`, and connect **Save Timeseries** (`Success`) → **Fire Alarm Detection** so each `POST_TELEMETRY_REQUEST` is routed once while keeping normal timeseries storage intact. Do not replace the Root Rule Chain. `root_rule_chain.json` is the Root Rule Chain exported from the configured CoreIOT tenant, for reference; its Rule Chain node stores that tenant's `Fire Alarm Detection` id, so in another tenant reselect the target chain in that node instead of importing the file as-is.
   - **Calibrate `SMOKE_THRESHOLD`:** In `Calculate Alarm State`, `TEMP_THRESHOLD = 40` and `SMOKE_THRESHOLD = 400` are provisional demo values. Measure the real SEN0570 after a 5-minute warm-up and set the rule chain and firmware thresholds from §3.1; do not copy the simulator's numbers as physical calibration.
   - **Provision the once-per-incident Notification (T13):** Both `Notify Fire Alarm` (`TbNotificationNode`) and `Build Discord Alert` → `Send Discord Notification` (`TbRestApiCallNode`) are wired to the **`Created`** relation of `Create Fire Alarm`, so one fire episode notifies once and later `Updated` samples never reach them. ThingsBoard stores the template/target as tenant UUIDs and the Discord Webhook URL is kept as a placeholder in git; provisioning is a manual UI step plus an offline patch:
     1. In the CoreIOT UI create the `Fire Alarm Critical Notification` **Rule node** notification template and the `Fire Alarm Operators` **platform users** notification target.
     2. *(For Discord)* In your Discord server channel, go to **Edit Channel → Integrations → Webhooks → New Webhook** and copy the Webhook URL. Never commit the real Webhook URL.
     3. Patch the export offline and import the result under **Rule chains**:
        ```bash
        python3 configure_notifications.py --template-id <template-uuid> --target-id <target-uuid> --discord-webhook "<discord-webhook-url>"
        ```
        The script makes no network calls and touches no tenant state. It writes `fire_alarm_detection.provisioned.json` by default (use `--output <file>` for another path, `--force` to overwrite); `--print-only` is still accepted but is now a no-op.
     - Manual alternative: open `Notify Fire Alarm` (select template/target) and `Send Discord Notification` (paste the Discord Webhook URL), then save.
     - If you import the committed JSON before provisioning, delete `Notify Fire Alarm` or replace the placeholder Discord URL first; everything else in the chain is tenant-independent.
3. **Import Dashboard (`lab_fire_alarm_system.json`):**
   - Import `lab_fire_alarm_system.json` under **Dashboards**.
   - Every widget binds through two `entityName` aliases (`Fire Sensor` → `Fire_Sensor_Test`, `Fire Actuator` → `Fire_Actuator_Test`), so no hardcoded device UUIDs need manual per-widget rebinding as long as the device names match.
   - `Fire Alarm History` has `allowClear: false` intentionally so manual dashboard clearing cannot desynchronize active actuator/mute states; operators acknowledge alarms instead, while recovery automatically clears them.
- Every status card renders `UNKNOWN`/grey when its key has never arrived (removed node, fresh gateway start), so silence is never displayed as a healthy `NORMAL`/`OFF` reading.
- `node CoreIOT/test_dashboard.js` checks the widget bindings, layout, charts, mute button and all card rendering functions without a browser: `node CoreIOT/test_dashboard.js`.

| Dashboard widget | Alias / Device | Key / Type |
|---|---|---|
| Indoor temperature, Temperature History | Fire Sensor (`Fire_Sensor_Test`) | `temperature` / timeseries (`°C`) |
| Smoke reading, Smoke History | Fire Sensor (`Fire_Sensor_Test`) | `smoke` / timeseries (`mV`) |
| Cloud fire status (sensor) | Fire Sensor (`Fire_Sensor_Test`) | `fireStatus` / server attribute (`NORMAL` / `WARNING` / `FIRE_ALARM`) |
| Smoke channel valid | Fire Sensor (`Fire_Sensor_Test`) | `smokeValid` / client attribute (`VALID` / `INVALID` / `UNKNOWN`) |
| Temperature channel valid | Fire Sensor (`Fire_Sensor_Test`) | `tempValid` / client attribute (`VALID` / `INVALID` / `UNKNOWN`) |
| Sensor node online | Fire Sensor (`Fire_Sensor_Test`) | `node1Online` / client attribute (`ONLINE` / `OFFLINE` / `UNKNOWN`) |
| Temperature sensor fault | Fire Sensor (`Fire_Sensor_Test`) | `tempSensorFault` / client attribute (`FAULT` / `OK` / `UNKNOWN`) |
| Fire Alarm History | Fire Sensor (`Fire_Sensor_Test`) | alarm source (`allowClear: false`) |
| Buzzer status | Fire Actuator (`Fire_Actuator_Test`) | `buzzerStatus` / timeseries (`ON` / `OFF` / `UNKNOWN`) |
| LED status | Fire Actuator (`Fire_Actuator_Test`) | `ledStatus` / timeseries (`ON` / `OFF` / `UNKNOWN`) |
| Actuator fire status (board) | Fire Actuator (`Fire_Actuator_Test`) | `fireStatus` / attribute (`NORMAL` / `FIRE_ALARM` / `LOCAL_ALARM`) |
| Actuator node online | Fire Actuator (`Fire_Actuator_Test`) | `node2Online` / client attribute (`ONLINE` / `OFFLINE` / `UNKNOWN`) |
| Gateway online (board) | Fire Actuator (`Fire_Actuator_Test`) | `gatewayOnline` / client attribute (`ONLINE` / `OFFLINE` / `UNKNOWN`) |
| Remote Buzzer Control (`Mute Buzzer`) | Fire Actuator (`Fire_Actuator_Test`) | two-way RPC `setBuzzer`, Boolean `false` |

## 2. Run the simulation

### A. Gateway mode (one terminal)

`gateway_simulator.py` stands in for the laptop gateway and both boards before they exist. It logs in with the **Gateway** device token, attaches `Fire_Sensor_Test` and `Fire_Actuator_Test` through `v1/gateway/connect` (CoreIOT creates them on first run), replays the same test sequence as `sensor_test.py` on `v1/gateway/telemetry`, and answers `setAlarm` / `setBuzzer` on `v1/gateway/rpc` like `actuator_simulator.py`, publishing the new actuator state before each reply.

```bash
python3 -m pip install -r requirements.txt
python3 gateway_simulator.py --manual
```

Enter the **gateway** token at the hidden prompt and follow the prompts against the dashboard (TEST 4 waits for the Mute Buzzer click). Remove `--manual` for the timed sequence. The sequence sends the raw `smoke: -1` sentinel on purpose to test the Rule Chain's defensive handling; the real gateway omits it. On exit the simulator detaches both devices with `v1/gateway/disconnect`.

### B. Direct simulator mode (two terminals)

Start the actuator simulator in one terminal (macOS / Linux / Windows):

```bash
python3 -m pip install -r requirements.txt
python3 actuator_simulator.py
```

Enter the **actuator** token at the hidden prompt and keep it running. Both MQTT simulators require verified TLS, defaulting to `app.coreiot.io:8883` with system trust roots. Remove the old `--tls` switch. For another deployment use `--host` and `--port` with its certified MQTT endpoint; there is no plaintext fallback. If the token is rejected, the simulator disconnects and exits with code `1` rather than looping forever.

In a second terminal, run the cross-platform Python sensor test sequence (works on macOS, Linux, and Windows using stdlib only):

```bash
python3 sensor_test.py --manual
```

Or on Windows PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\sensor_test.ps1 -Manual
```

Enter the **sensor** token at the hidden prompt. Remove `--manual` / `-Manual` for the timed sequence (it still pauses for the manual Mute Buzzer click).

## 3. Business rules and expected results

- **Partial telemetry fault resilience:** `Filter Fire Telemetry` accepts any `POST_TELEMETRY_REQUEST` from `Fire_Sensor_Test` carrying a finite numeric `temperature`, a finite numeric `smoke >= 0`, or both. If one sensor fails (e.g., AM2301B goes offline > 30s and the gateway omits `temperature`), smoke-only telemetry still triggers fire detection. A message carrying only `{"smoke": -1}` is dropped cleanly without modifying alarm state.
- **Invalid smoke (`smokeFault`):** Node 1 (Tasmota, `hw/tasmota/patches/firealarm-node.patch`) reports `smokeFault` — `warming`, `invalid` or `saturated` — instead of a `smoke` value whenever the ADC batch is unusable, and never sends `smoke: 0` or `smoke: -1`. The gateway **omits `smoke` when the reading is invalid or stale** (no snapshot for 15 s), just like omitting `temperature` when no fresh AHT conversion is available (> 30 s). The Rule Chain still treats `smoke < 0` defensively as no evidence at all: it is neither smoke nor clean air. A record carrying only `{"smoke": -1}` is dropped before any state change, and an invalid smoke channel can never satisfy the smoke half of sparse recovery (a temperature-triggered episode may still recover on fresh normal temperature samples, which is exactly the intended fallback).
- **Smoke units (`mV`):** `smoke` telemetry is Node 1's calibrated ADC1 millivolts (12 dB attenuation; a batch is clipped at raw 4095 or ≥ 3100 mV, so valid readings are `0 < smoke < 3100`). Node 2's `lab/node2/state` and status page carry no smoke value. `SMOKE_THRESHOLD` in `fire_alarm_detection.json` and `LOCAL_SMOKE_THRESHOLD_MV` in `hw/firmware/include/config.h` (both provisional 400 mV) **must be updated together** after bench calibration of the SEN0570.
 - **Thresholds & debounce:**
   - `abnormal` = `(hasTemp && temperature >= 40) || (hasSmoke && smoke >= 400)`, where `hasSmoke` requires a finite `smoke >= 0` (the `-1` sentinel never counts as clean air or as smoke).
   - Entering `FIRE_ALARM` requires **3 consecutive accepted abnormal readings** (`abnormalCount` capped at 3). A normal reading during `WARNING` (`count = 1..2`) resets immediately to `NORMAL` (transient spike filtering).
   - Clearing `FIRE_ALARM` requires **3 consecutive accepted normal readings** (`normalCount` capped at 3), matching `hw/firmware/lib/alarm_logic/alarm_logic.cpp` and preventing single-sample flapping.
   - **Safe sparse recovery:** clearing also requires fresh normal evidence from **every channel that raised the episode** (`triggerTemp` / `triggerSmoke`). A temperature-triggered alarm cannot be cleared by smoke-only normal samples, and `smoke < 0` is not clean air. During `FIRE_ALARM` recovery a missing channel never counts as normal: a record that cannot cover every trigger leaves both counters unchanged. During `WARNING`, by contrast, any accepted normal record — even a smoke-only one — resets both counters and returns to `NORMAL`. A channel that goes high while the alarm is already active is added to the trigger set, so recovery then needs clean evidence from it too. An active alarm persisted before trigger tracking (no `triggerTemp` / `triggerSmoke`) fails safe: both channels must show clean evidence.
   - **Unique 5 s cadence:** `Calculate Alarm State` counts one record per 5 s slot using `sampleTs` (falling back to the message `ts`, then the server clock). A step shorter than 4 s (jitter tolerance) is a duplicate publish of the same slot and changes nothing; only steps of roughly 4–7 s continue the run. A longer step — one missed 5 s tick (a 10 s step) is enough — expires `WARNING`, resets both counters, and makes the new record the first of a fresh run. A gap while `FIRE_ALARM` restarts recovery (recovery never advances without consecutive normal evidence) but **never clears an active alarm**.
   - Server attributes persisted: `abnormalCount`, `normalCount`, `fireStatus`, `lastSampleTs`, `alarmRevision`, `triggerTemp`, `triggerSmoke`.
 - **Versioned RPC sync (lost-delivery recovery):**
   - After the **first** incident (`alarmRevision > 0`), every accepted sample sends `setAlarm({"buzzerStatus": ..., "ledStatus": ..., "revision": <epoch ms>})`: ON while `FIRE_ALARM`, OFF once it is not. A lost `Created`/`Cleared` RPC therefore converges on the next accepted sample.
   - `revision` is a positive epoch-ms value that changes **only** on entering or clearing an alarm. The gateway persists it, answers an older revision with `success: false, stale: true` without sending anything to the board, and answers a repeat of the current revision from the board's confirmed outputs instead of resending it. While those outputs are unconfirmed it replies `success: false, pending: true` and reconciles. A repeat never resets the stored mute latch, so it cannot re-sound the buzzer.
   - Alarm history stays event-driven: `Create Fire Alarm` only on `Created`, `Clear Fire Alarm` only on `Cleared`.
 - **RPC actions:**
   - `Create Fire Alarm` (`Created`) → one Critical alarm and the first notification of the episode.
   - `Clear Fire Alarm` (`Cleared`) → alarm history records `Cleared`; the OFF sync carries the new revision.
   - Dashboard `Mute Buzzer` → `setBuzzer(false)` only (turns buzzer OFF while leaving LED ON and alarm active). Repeated ON syncs keep the same revision, so they must not un-mute.
 - **Offline check:** `node CoreIOT/test_detection.js` runs the chain's real JS in a mini rule engine (repeated highs, duplicate/short steps, 10 s missed-tick reset, recovery restart, new high channels during an alarm, unknown legacy trigger fail-safe, sparse and invalid channels, clear, revision sync, notification routing). No tenant or broker is contacted.

| Test | Input (`temperature`, `smoke`) | `abnormalCount` / `normalCount` | `fireStatus` | Buzzer | LED |
|---|---|---:|---|---|---|
 | Normal baseline | `28, 100` (×3) | `0 / 0` | `NORMAL` | `OFF` | `OFF` |
 | Transient spike | `45, 150` → `28, 100` | `1 / 0` → `0 / 0` | `WARNING` → `NORMAL` | `OFF` | `OFF` |
 | Cadence gap | `45, 150` → (16 s pause) → `46, 200` | `1 / 0` → `1 / 0` | `WARNING` → `WARNING` | `OFF` | `OFF` |
 | Single missed tick | `45, 150` → `46, 200` → (10 s) → `47, 500` | `2 / 0` → `1 / 0` | `WARNING` → `WARNING` | `OFF` | `OFF` |
 | Partial smoke + Warnings | `(smoke=500)` → `46, 200` | `1 / 0` → `2 / 0` | `WARNING` | `OFF` | `OFF` |
 | Activation | `47, 500` | `3 / 0` | `FIRE_ALARM` | `ON` | `ON` |
 | Repeated ON sync | `48, 520` | `3 / 0` | `FIRE_ALARM` | `ON` | `ON` |
 | Remote mute + extra abnormal | Mute Buzzer → `48, 520` | `3 / 0` | `FIRE_ALARM` | `OFF` | `ON` |
 | Invalid smoke during alarm | `smoke=-1` alone (dropped); then `28, -1` | `3 / 0` (unchanged) | `FIRE_ALARM` | `OFF` | `ON` |
 | Anti-flapping normal dip | `28, 100` (×1, ×2) | `3 / 1` → `3 / 2` | `FIRE_ALARM` | `OFF` | `ON` |
 | Automatic recovery | `28, 100` (×3) | `0 / 0` | `NORMAL` | `OFF` | `OFF` |
 | Repeated OFF sync | `28, 100` (once more) | `0 / 0` | `NORMAL` | `OFF` | `OFF` |

 Samples must stay 4–7 s apart (one per 5 s slot; a 10 s step is a missed tick); `sensor_test.py` paces them at 5 s and stamps `sampleTs`.

 ### 3.1 SEN0570 calibration (`mV`, qualitative)

 1. Remove the nylon protective film, power the board at 3.3 V, and let the sensor warm up ≥ 5 minutes (alcohol vapour and smoke both respond; humidity drifts the baseline).
 2. Log `smokeMv` (the firmware averages 10 `analogReadMilliVolts()` samples) for ≥ 2 minutes in clean air and record the steady baseline `B`.
 3. Expose the sensor to a small amount of 70° alcohol vapour or match smoke from a safe distance and record the peak `P`. This is a qualitative bench check, not a certified detector calibration.
 4. Choose `SMOKE_THRESHOLD = B + 0.6 × (P − B)`, rounded, keeping at least a 100 mV margin over baseline noise; if `P` is not clearly above `B`, replace or re-seat the sensor instead of lowering the threshold.
 5. Update **both** `SMOKE_THRESHOLD` in `fire_alarm_detection.json` and `LOCAL_SMOKE_THRESHOLD_MV` in `hw/firmware/include/config.h` to the same value, re-import the chain, and re-run the sequence. The 400 mV in this repository is a simulator default, not a calibrated SEN0570 value.

## 4. Hardware & Gateway integration contract

### A. Real system via Laptop Gateway (CoreIOT Gateway MQTT API — T15)

Because temperature and smoke (YoloUNO #1, Tasmota) and the buzzer + LED (YoloUNO #2, Arduino `hw/firmware/`) live on two separate boards on the demo LAN, `gateway/main.py` connects to CoreIOT using the **Gateway** device token:

- Connect sub-devices on `v1/gateway/connect`:
  ```json
  {"device": "Fire_Sensor_Test"}
  {"device": "Fire_Actuator_Test"}
  ```
- Publish aggregated telemetry on `v1/gateway/telemetry`:
  ```json
  {
     "Fire_Sensor_Test": [{"values": {"temperature": 31.5, "smoke": 420, "sampleTs": 1796680005000}}],
     "Fire_Actuator_Test": [{"values": {"buzzerStatus": false, "ledStatus": false}}]
   }
   ```
   *(Publish at most one sensor record per 5 s and only for a new sample; carry `sampleTs` — the gateway's epoch-ms time at the telemetry tick, not the time Node 1 took the reading — so the Rule Chain can dedupe and detect gaps. If YoloUNO #1 has no fresh AHT conversion for > 30 s, omit `"temperature"` rather than repeating stale values; if Node 1 reports `smokeFault` instead of a value, or the smoke snapshot is older than 15 s, omit `"smoke"`. The Rule Chain evaluates whichever valid key is present and ignores `smoke < 0` even if it slips through.)*
- Subscribe and reply on `v1/gateway/rpc`:
  - Incoming request from CoreIOT:
    ```json
    {"device": "Fire_Actuator_Test", "data": {"id": 1, "method": "setBuzzer", "params": false}}
    ```
  - Relay `data` (`id`, `method`, `params`) to local Mosquitto `lab/actuator/cmd`, read ack from `lab/node2/ack`, and reply on `v1/gateway/rpc` with the matching `id`:
    ```json
     {"device": "Fire_Actuator_Test", "id": 1, "data": {"success": true, "buzzerStatus": false, "ledStatus": true}}
   ```
 - **Versioned `setAlarm` from the Rule Chain:** after the first incident the chain repeats `setAlarm` on every accepted sensor sample with `params.revision` (positive epoch ms). The gateway persists the latest revision, answers an RPC whose revision is older with `{"success": false, "stale": true}` and sends nothing to the board, answers a repeat of the current revision from the board's confirmed outputs instead of resending it (`pending: true` while they are unconfirmed) and keeps the stored mute, and reconciles missing delivery by resending one `setAlarm` built from its persisted desired state — carrying `muted: true` when muted — when Node 2 comes back. `setBuzzer(false)` stays the dashboard mute path and carries no revision.

**YoloUNO #2 firmware constraints the gateway must honor** (from `hw/firmware/README.md`):

- **Heartbeat:** publish `lab/gateway/heartbeat` every 5 s, **only while the CoreIOT cloud session is up** (any payload works; only its arrival matters). Without a fresh heartbeat for `GATEWAY_STALE_MS` (15 s) the node enters local mode; with 3 high smoke cycles already counted it raises `LOCAL_ALARM` about **15–16 s** after the last heartbeat — even over a muted cloud alarm, because the fallback is a new episode and clears the mute latch.
- **Commands:** publish `lab/actuator/cmd` **non-retained**, QoS 0, payload **< 512 bytes** (`MAX_COMMAND_PAYLOAD = 511`; a payload of 512 bytes or more is dropped before parsing, with no ack). `id` must be an integer in the signed or unsigned 64-bit range, or a string of 1–32 printable ASCII characters (`0x20`–`0x7E`); **never send an explicit `"id": null`** (it fails with `success: false`). A missing `id` is accepted and echoed as `null`, for manual tests only.
- **Acks:** `lab/node2/ack` is emitted **only after `lab/node2/state` publishes successfully**; when the state publish fails the ack is withheld, so a missing ack is retryable by the gateway. The ack's `buzzerStatus`/`ledStatus` reflect the physical outputs **after the safety task** services the command: while `LOCAL_ALARM` is active, `setAlarm(false, false)` still acks `success: true` with `buzzerStatus: true, ledStatus: true`, because the local alarm outranks the cloud outputs.
- **Board reset / offline reconciliation (gateway replay):** when retained `lab/node2/status` becomes `online`, the gateway resends one `setAlarm` built from its persisted desired state, carrying `muted: true` when the alarm is muted — not a separate `setBuzzer(false)`. This restores the cloud outputs after a board reset or a command lost while the board was offline.
- **Two separate `fireStatus` fields:** node 2's `lab/node2/state` `fireStatus` is `NORMAL` / `FIRE_ALARM` (cloud outputs on) / `LOCAL_ALARM` (local smoke rule); CoreIOT's `Fire_Sensor_Test` server attribute `fireStatus` is `NORMAL` / `WARNING` / `FIRE_ALARM` (Rule Chain debounce state). They are separate state machines — the dashboard Fire Status widget shows the CoreIOT server attribute, not the node's.

### B. Direct-device MQTT contract (standalone simulator)

 - Sensor publishes to `v1/devices/me/telemetry` one record per 5 s with only the valid channels plus the sample time: `{"temperature": 47, "smoke": 500, "sampleTs": 1796680005000}` (or either key individually; `sampleTs` is optional and falls back to the message timestamp).
 - Actuator subscribes to `v1/devices/me/rpc/request/+` and replies to `v1/devices/me/rpc/response/<requestId>` for:
   ```json
   {"method": "setAlarm", "params": {"buzzerStatus": true, "ledStatus": true, "revision": 1796680015000}}
   {"method": "setAlarm", "params": {"buzzerStatus": false, "ledStatus": false, "revision": 1796680065000}}
   {"method": "setBuzzer", "params": false}
   ```
   The simulator accepts the extra `revision` field; the gateway/firmware side uses it to ignore stale copies and to keep a mute at equal revision.

## 5. Evidence and remaining work

Screenshots in `evidence/` document the initial 8 December 2026 simulator run on the original account (before the rule chain, dashboard, and test script fixes above). Re-run `actuator_simulator.py` + `sensor_test.py --manual` (and later the full Gateway + 2× YoloUNO integration) on the shared team tenant to capture updated evidence covering:
- Root Rule Chain routing and the provisioned once-per-incident Notification node,
- Dashboard `WARNING`, `FIRE_ALARM`, muted (`FIRE_ALARM / OFF / ON`), and `NORMAL` states with unclipped terminal/RPC logs,
- Calibrated SEN0570 `SMOKE_THRESHOLD` and Gateway sub-device synchronization (T15),
- one notification only per episode, with repeated ON/OFF syncs carrying the same revision in the RPC log.

Run `node CoreIOT/test_detection.js` first; it checks the chain offline without touching the tenant.

Reconciliation after a board reset or a command lost while the board was offline is the **gateway replay contract** (§4.A): when `lab/node2/status` becomes `online`, the gateway resends one `setAlarm` built from its persisted desired state (with `muted: true` when muted), and a missing `lab/node2/ack` — the firmware withholds the ack when its state publish fails — is retryable. The local hardware safety fallback (with 3 high smoke cycles already counted, `LOCAL_ALARM` sounds about 15–16 s after the last heartbeat — when the gateway goes stale — even over a muted cloud alarm) is handled on YoloUNO #2 in `hw/firmware/lib/alarm_logic/`. Thresholds are demonstration settings and not certified fire safety criteria.
