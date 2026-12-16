# CoreIOT Cloud Integration (`CoreIOT/`)

ThingsBoard / CoreIOT v4.3.x rule chain, dashboard, notification helper, and cloud simulators for the Lab Fire Alarm System.

---

## 1. Setup in CoreIOT

### Step 1 — Provision Devices

Choose one mode depending on how you connect:

- **Gateway mode (recommended for real hardware & `gateway/main.py`):** Create a single CoreIOT device with **Is gateway** enabled and copy its access token privately. When the laptop gateway connects on `v1/gateway/connect`, CoreIOT automatically creates and binds `Fire_Sensor_Test` and `Fire_Actuator_Test`. Do not pre-create standalone devices with those names.
- **Direct simulator mode (standalone cloud testing):** Create two standalone devices named `Fire_Sensor_Test` and `Fire_Actuator_Test` and copy their separate access tokens privately.

Never commit access tokens or webhook URLs to git.

### Step 2 — Configure Notifications (Optional)

Notifications fire once per alarm episode (on the **`Created`** relation of `Create Fire Alarm`). Because tenant UUIDs and Discord webhooks are environment-specific, patch [fire_alarm_detection.json](fire_alarm_detection.json) offline before importing:

1. In CoreIOT, create a **Rule node** notification template (`Fire Alarm Critical Notification`) and a **platform users** target (`Fire Alarm Operators`), and copy their UUIDs.
2. *(Optional Discord)* Create a channel webhook in Discord and copy the Webhook URL.
3. Generate a provisioned rule chain file offline (no network calls):
   ```bash
   cd CoreIOT
   python3 configure_notifications.py \
     --template-id <template-uuid> \
     --target-id <target-uuid> \
     --discord-webhook "<discord-webhook-url>"
   ```
   This writes `fire_alarm_detection.provisioned.json` (pass `--output <file>` or `--force` to overwrite). You can provide platform UUIDs, a Discord webhook, or both.

> If you import the unpatched [fire_alarm_detection.json](fire_alarm_detection.json) directly, configure or remove `Notify Fire Alarm` and `Send Discord Notification` in the UI before saving.

### Step 3 — Import the Rule Chain

1. Under **Rule chains**, import `fire_alarm_detection.provisioned.json` (or `fire_alarm_detection.json`).
2. Open your tenant's existing **Root Rule Chain**, add a **Rule Chain** flow node pointing to `Fire Alarm Detection`, and connect **Save Timeseries (`Success`) → Fire Alarm Detection**. Do not replace the Root Rule Chain directly ([root_rule_chain.json](root_rule_chain.json) is included as a reference export only).

### Step 4 — Import the Dashboard

1. Under **Dashboards**, import [lab_fire_alarm_system.json](lab_fire_alarm_system.json).
2. All widgets bind by device name (`Fire_Sensor_Test` and `Fire_Actuator_Test`), so no manual UUID rebinding is needed as long as device names match.

| Dashboard Widget | Device | Key / Type |
|---|---|---|
| Indoor temperature, Temperature History | `Fire_Sensor_Test` | `temperature` (timeseries, °C) |
| Smoke reading, Smoke History | `Fire_Sensor_Test` | `smoke` (timeseries, mV) |
| Cloud fire status (sensor) | `Fire_Sensor_Test` | `fireStatus` (server attribute: `NORMAL` / `WARNING` / `FIRE_ALARM`) |
| Smoke channel valid / Temp channel valid | `Fire_Sensor_Test` | `smokeValid`, `tempValid` (client attributes) |
| Sensor node online / Temp sensor fault | `Fire_Sensor_Test` | `node1Online`, `tempSensorFault` (client attributes) |
| Fire Alarm History | `Fire_Sensor_Test` | Alarm feed (`allowClear: false`; acknowledge or Dismiss Alarm to reset an active episode, auto-clears on recovery) |
| Buzzer status / LED status | `Fire_Actuator_Test` | `buzzerStatus`, `ledStatus` (timeseries) |
| Actuator fire status (board) | `Fire_Actuator_Test` | `fireStatus` (attribute: `NORMAL` / `FIRE_ALARM` / `LOCAL_ALARM`) |
| Actuator node online / Gateway online | `Fire_Actuator_Test` | `node2Online`, `gatewayOnline` (client attributes) |
| Remote Buzzer Control (`Mute Buzzer`) | `Fire_Actuator_Test` | Two-way RPC `setBuzzer(false)` |
| Reset Fire Alarm (`Dismiss Alarm`) | `Fire_Actuator_Test` | Two-way RPC `dismissAlarm({})` |

Existing tenants must re-import both the rule chain and dashboard to use dismissal.

Widgets display `UNKNOWN` when data has never arrived, so missing telemetry is never shown as healthy.

---

## 2. Detection & Recovery Rules

- **Thresholds (provisional):** `TEMP_THRESHOLD = 40` (°C) and `SMOKE_THRESHOLD = 400` (mV). Update `SMOKE_THRESHOLD` in `Calculate Alarm State` together with `LOCAL_SMOKE_THRESHOLD_MV` in [../hw/firmware/include/config.h](../hw/firmware/include/config.h) after bench calibration of the SEN0570.
- **Partial-channel resilience:** Accept `temperature`, `smoke >= 0`, `smokeFault: "saturated"`, or a positive `dismissedRevision`. Saturation counts as high smoke even without temperature and resets recovery. Negative smoke, warming, invalid and stale readings do not count as smoke or clean air.
- **Debounce & cadence:** One sample is evaluated per 5 s slot (`4`–`7 s` step via `sampleTs`).
  - **Activation:** 3 consecutive abnormal samples transition `NORMAL → WARNING → FIRE_ALARM`, create one Critical alarm, trigger notifications once, and send `setAlarm({buzzerStatus: true, ledStatus: true, revision})`. A normal sample or missed tick (`>= 10 s`) during `WARNING` resets back to `NORMAL`.
  - **Recovery:** 3 consecutive normal samples covering every channel that triggered the episode (`triggerTemp` / `triggerSmoke`) clear `FIRE_ALARM → NORMAL` and send `setAlarm({buzzerStatus: false, ledStatus: false, revision})`. A cadence gap restarts recovery without clearing an active alarm.
- **Versioned RPC sync:** `revision` is a positive epoch-ms value that changes only on alarm enter or clear. After the first incident, repeated telemetry samples re-emit `setAlarm` with the current revision so lost commands converge without un-muting an operator-muted buzzer.
- **Remote mute:** Clicking **Mute Buzzer** sends `setBuzzer(false)`, silencing the buzzer while keeping the alarm active and LED on.
- **Remote dismiss:** Clicking **Dismiss Alarm** sends `dismissAlarm({})`, resetting an active alarm to `NORMAL`, turning both outputs off, clearing its counters and triggers, and advancing the revision; the gateway follows with sensor telemetry carrying the dismissed revision, and the alarm history records `Dismissed by operator`. Unlike mute, it ends the episode; three new consecutive high readings raise the same fire again as a new alarm and notification. The last sample time stays unchanged so the next scheduled reading is accepted.
- **Dismissal acknowledgement:** The gateway keeps publishing `{"dismissedRevision": N}` until it receives a `setAlarm` with a newer revision, so a `setAlarm` ack lost on the way does not mute detection. Every such telemetry message that the cloud has already applied (a dismissal at or below the stored `alarmRevision`) re-sends the current revision without touching the counters, triggers or revision, and a dismissal older than a newly raised alarm re-sends that new episode's revision.

---

## 3. Running Cloud Simulators

All simulators connect to `app.coreiot.io:8883` over verified TLS (override with `--host` and `--port` if needed) and prompt for device tokens interactively.

### Gateway Mode (Single Terminal)

`gateway_simulator.py` stands in for the laptop gateway and both boards before they exist. It logs in with the **Gateway** device token, attaches `Fire_Sensor_Test` and `Fire_Actuator_Test` through `v1/gateway/connect` (CoreIOT creates them on first run), replays the same test sequence as `sensor_test.py` on `v1/gateway/telemetry`, and answers `setAlarm` / `setBuzzer` / `dismissAlarm` on `v1/gateway/rpc` like `actuator_simulator.py`, publishing the new actuator state before each reply. After a dismissal with a known revision, it publishes sensor dismissal telemetry between the actuator state and reply.

```bash
cd CoreIOT
python3 -m pip install -r requirements.txt
python3 gateway_simulator.py --manual
```

Omit `--manual` to run the timed sequence automatically (it still pauses for the dashboard Mute Buzzer check).

### Direct Device Mode (Two Terminals)

Terminal 1 — Actuator simulator:

```bash
cd CoreIOT
python3 -m pip install -r requirements.txt
python3 actuator_simulator.py
```

Direct mode can turn off the simulated outputs on dismissal, but its actuator token cannot publish sensor telemetry, so it cannot reset the rule chain.

Terminal 2 — Sensor test sequence (macOS / Linux / Windows):

```bash
cd CoreIOT
python3 sensor_test.py --manual
```

Or on Windows PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\sensor_test.ps1 -Manual
```

---

## 4. Offline Verification Tests

Run these without a CoreIOT tenant or broker to validate the rule chain JS logic and dashboard JSON bindings:

```bash
node CoreIOT/test_detection.js
node CoreIOT/test_dashboard.js
```

Separate manual check: raise the alarm, click Dismiss Alarm, then send three more high readings.
