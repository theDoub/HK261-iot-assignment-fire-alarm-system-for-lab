# Local IoT Gateway (`gateway/`) — Tasks T08 & T15

Python IoT Gateway running on the lab laptop. It bridges **Node 1** (T01 Tasmota AM2301B), **Node 2** (T07 YoloUNO SEN0570 + buzzer/LED), and **CoreIOT Cloud** via the **CoreIOT Gateway MQTT API** (`v1/gateway/*`), while exposing a lightweight local HTTP API (`:8000`) for the Local Gateway UI (T10) and Mobile App.

## 1. Setup

```powershell
cd gateway
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set COREIOT_GATEWAY_TOKEN (from a CoreIOT device with "Is gateway" enabled)
```

## 2. Run

1. Start the local Mosquitto broker (from repo root):
   ```powershell
   mosquitto -c gateway/mosquitto.conf -v
   ```
2. Start the Local IoT Gateway:
   ```powershell
   cd gateway
   python main.py
   ```
3. *(Optional, without physical hardware)* Start the dual-node simulator in another terminal:
   ```powershell
   cd gateway
   python simulator.py --temp 47 --smoke 500
   ```

## 3. Local HTTP API (for T10 UI & Mobile App)

- `GET http://127.0.0.1:8000/api/health` — CoreIOT & node online summary
- `GET http://127.0.0.1:8000/api/state` — Latest temperature, humidity, smoke, sensorFault, buzzer/LED state
- `POST http://127.0.0.1:8000/api/mute` — Sends `setBuzzer(false)` to Node 2 (`lab/actuator/cmd`)
- `POST http://127.0.0.1:8000/api/alarm` — Sends `setAlarm(buzzerStatus, ledStatus)` to Node 2

## 4. Run Unit Tests

```powershell
cd gateway
python -m pytest -v
```
