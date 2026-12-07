# CoreIOT — Lab Fire Alarm System

Cloud configuration and simulation handover. The two JSON files are unchanged exports from the tested CoreIOT account. The Python and PowerShell scripts are reconstructed from the demonstrated interface and test sequence, not copies of the original local scripts.

## 1. Configure CoreIOT

1. Create two devices in the target tenant: `Fire_Sensor_Test` and `Fire_Actuator_Test`. Obtain their separate access tokens privately. Do not use another device's token or commit credentials.
2. Import `fire_alarm_detection.json` under Rule chains. It is a non-root rule chain. In the existing Root Rule Chain, ensure sensor POST_TELEMETRY_REQUEST messages are routed to the imported chain exactly once, while retaining normal Save Timeseries processing. Use a Rule Chain flow node on a telemetry branch (e.g., after successful Save Timeseries, if supported by the existing chain). Do not replace the existing root or discard unrelated device messages. The root-chain configuration is not included in the export.
3. The filter node matches the exact sensor device name and requires both `temperature` and `smoke` to be JSON numbers. Both Change Originator nodes select the actuator by exact device name. The old relation settings in the export are not used in this selection mode. If names change, update the filter and both selection nodes.
4. Import `lab_fire_alarm_system.json` under Dashboards. In Edit mode, reselect the newly created devices in the data source of every widget. Original device IDs belong to the source tenant. The export retains unused classroom aliases from its original template; remove/rebind them if needed. Rename the root state `Classroom air` if desired. Save.

| Dashboard widget | Device | Key/type |
|---|---|---|
| Temperature, Temperature History | Fire_Sensor_Test | temperature / timeseries |
| Smoke level, Smoke History | Fire_Sensor_Test | smoke / timeseries |
| Fire Status | Fire_Sensor_Test | fireStatus / server attribute |
| Fire Alarm History | Fire_Sensor_Test | alarm source |
| Buzzer Status | Fire_Actuator_Test | buzzerStatus / timeseries |
| LED Status | Fire_Actuator_Test | ledStatus / timeseries |
| Mute Buzzer | Fire_Actuator_Test | two-way RPC setBuzzer, Boolean false |

Ensure the LED widget has no temperature unit if it is displayed. The export retains the original styling, including an incorrect °C unit setting on that widget and the old root state name. These cosmetic settings can be corrected after import.

## 2. Run the simulation

In a Windows PowerShell terminal opened in this directory:

```powershell
conda create -n iot python=3.11 -y  # skip if already created
conda activate iot
python -m pip install -r requirements.txt
python actuator_simulator.py
```

Enter the **actuator** token at the hidden prompt. Keep this terminal running. Default MQTT connection is `app.coreiot.io:1883` (unencrypted, lab testing only), as documented at https://coreiot.io/docs/ket-noi-va-gui-du-lieu/. Use a verified TLS endpoint and `--tls --port <port>` if supported. Rotate any exposed test tokens. Do not run against deployed safety equipment.

In a second PowerShell terminal in this directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\sensor_test.ps1 -Manual
```

Enter the **sensor** token. Confirm each expected state on the dashboard; press Enter to proceed. At TEST 5 click Mute Buzzer before continuing. Remove `-Manual` for the timed test sequence. The script sends HTTPS telemetry; it does not directly set actuator state.

## 3. Business rules and expected results

Abnormal = temperature >= 40 OR smoke >= 400. The consecutive abnormal counter is capped at 3 and reset to 0 by a normal reading. The rule chain persists `abnormalCount` and `fireStatus` as server attributes. On a new critical Fire Alarm (`Created`), it sends `setAlarm(true,true)`; on `Cleared`, it sends `setAlarm(false,false)`. Mute sends `setBuzzer(false)` only; it does not clear the alarm or switch off the LED. An updated existing alarm does not automatically reactivate the muted buzzer.

| Test | Input (temperature, smoke) | Count | Fire status | Buzzer | LED |
|---|---|---:|---|---|---|
| Normal | 28,100 | 0 | NORMAL | OFF | OFF |
| Warning 1 | 45,150 | 1 | WARNING | OFF | OFF |
| Warning 2 | 46,200 | 2 | WARNING | OFF | OFF |
| Activation | 47,500 | 3 | FIRE_ALARM | ON | ON |
| Remote mute | Mute Buzzer | 3 | FIRE_ALARM | OFF | ON |
| Recovery | 28,100 | 0 | NORMAL | OFF | OFF |

The above states assume an initially consistent system and successful delivery of RPC commands. Alarm creation and clearing are recorded separately in Fire Alarm History.

## 4. ESP32 integration contract

Sensor publishes JSON numbers to `v1/devices/me/telemetry` using its own token:

```json
{"temperature":47,"smoke":500}
```

Actuator subscribes to `v1/devices/me/rpc/request/+` using its own token. Supported commands:

```json
{"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}
{"method":"setAlarm","params":{"buzzerStatus":false,"ledStatus":false}}
{"method":"setBuzzer","params":false}
```

The firmware should apply the commands to its outputs, publish actual output states as Boolean telemetry, and reply to `v1/devices/me/rpc/response/<requestId>` with a JSON result, e.g. `{"success":true,"buzzerStatus":false,"ledStatus":true}`. If using one physical ESP32 for two logical roles, coordinate device credentials and connections with the firmware owner; do not assume one device token can represent both roles in these exports.

## 5. Evidence and remaining work

The source-account simulator logs showed successful automatic activation, mute and recovery. Screenshots in `evidence/` document the tested original setup, not a fresh execution of the reconstructed scripts. Confirm warning states in the final repeat run and check that the alarm history shows Cleared. This package does not contain the original local Python file or a Root Rule Chain export. The new Python script is syntax-checked and its command logic is tested offline; the new scripts and imported configuration must be retested in the destination tenant.

The original rule chain sends commands only on alarm creation and clearing. It has no explicit retry/reconciliation path for failed RPC or device resets. Manual alarm clearing on the dashboard, concurrent telemetry, connection failure, real ESP32 integration and backend/mobile integration are not verified. Thresholds are demonstration settings, not certified fire safety criteria. The prototype is not a substitute for a certified fire alarm system.
