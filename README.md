# 🔥 Smart Fire Alarm System — Quick Start Guide

> **Phase 3 software, not a deployment guide.** The wiring below describes the legacy setup. This revision expects smoke on Node 1, not Node 2. Do not flash it onto the legacy layout. See the [bench procedure](docs/t01-tasmota-sensor-node.md) before changing hardware. Production enrollment is not enabled in the shipped ACL.

HK261 IoT course project: two YoloUNO (ESP32-S3) boards report room temperature and smoke to a laptop Mosquitto broker, a local Python gateway forwards them to CoreIOT, and a CoreIOT dashboard raises the alarm and can mute the buzzer remotely. The Spring Boot backend and the Expo mobile app are the optional N05 bonus path.

Nothing in this guide is evidence that the hardware path works: the boards, broker, cloud tenant and thresholds still need the acceptance checks listed at the end, on the real hardware.

```
YoloUNO #1 (Tasmota + AM2301B) ─┐
                                ├─ Mosquitto (laptop, authenticated) ─ Python gateway ─ CoreIOT (dashboard, rule chain)
YoloUNO #2 (buzzer + LED ring) ─┘                                                         │
                                                                       optional: be/ Spring Boot + fe/ Expo app
```

## 🧭 Repository map

| Path | What it is |
|---|---|
| [`gateway/`](gateway/README.md) | Mosquitto config, ACL and password setup; the Python gateway (`main.py`, T08/T15) and its local HTTP API for T10; optional N05 bridge to `be/` |
| [`docs/t01-tasmota-sensor-node.md`](docs/t01-tasmota-sensor-node.md) | Node 1: custom Tasmota build, flash, provisioning, MQTT contract |
| `hw/firmware/` | Node 2 firmware and its MQTT contract |
| `hw/tasmota/` | Node 1 build script, override and provisioning commands |
| `CoreIOT/` | Dashboard and rule-chain exports, simulator assets |
| `fe/fire-smoke-figma/` | Local LAN UI for T10 |
| `be/`, `fe/` | Spring Boot backend and Expo mobile app (N05) |
| [`firealarm-docs/`](firealarm-docs/HK261_IoT_System_Design_and_Plan.md) | System design and plan |
| `docs/02-system-analysis.md` | System analysis |

## 🔗 Shared wire contract

Keep these names fixed; every component depends on them.

| Link | Topic / endpoint | Content |
|---|---|---|
| Node 1 → broker | `tele/lab_node1/SENSOR`, `tele/lab_node1/LWT` | Tasmota sensor JSON on the 5 s rule cadence; retained LWT `Online`/`Offline` |
| Node 2 → broker | `lab/node2/state` | `{sampleId, smoke, buzzerStatus, ledStatus, fireStatus, muted, gatewayOnline}`; `sampleId` is a per-boot, per-ADC-cycle string that stays constant across publishes that change only outputs |
| Node 2 → broker | `lab/node2/ack`, `lab/node2/status` | Command ack; retained `online`/`offline` |
| Gateway → Node 2 | `lab/actuator/cmd` | Non-retained `{"id","method","params"}`, under 512 bytes; `setAlarm` may carry an optional `muted` boolean applied together with the outputs |
| Gateway → Node 2 | `lab/gateway/heartbeat` | Liveness; 5 s while CoreIOT is reachable |
| Gateway ↔ CoreIOT | `v1/gateway/*` | Sensor telemetry carries `sampleTs` (epoch ms) on each nonempty 5 s record and sends only the fresh, valid channels; sensor attributes carry `smokeValid`/`tempValid`, actuator attributes carry `fireStatus` |
| CoreIOT → gateway | RPC `setAlarm` / `setBuzzer` | After the first incident of a boot, an accepted telemetry record may also carry `{"buzzerStatus","ledStatus","revision"}`; `revision` is a positive epoch ms that changes only on enter or clear. The gateway ignores older revisions, applies an equal one (honoring `muted`) and reconciles missing delivery |

## 🌐 Authenticated local network

Broker access is per client login: the gateway uses `gateway`, Node 1 uses `node1`, Node 2 uses `node2`; `monitor` (read-only, node topics) and `simulator` (bench only) are optional. Create the passwords with `mosquitto_passwd` as shown at the top of [`gateway/mosquitto.conf`](gateway/mosquitto.conf); the password file is never committed.

MQTT requires verified TLS on port `8883` locally and on CoreIOT. Mosquitto binds only `127.0.0.1` by default. For boards, pass the laptop's hotspot IPv4 address to `bash gateway/create-tls.sh` to issue the certificate and configure the second TLS listener together. Both listeners enforce logins and ACLs.

Board credentials are set once, during provisioning (Node 1 over USB serial per `docs/t01-tasmota-sensor-node.md`; Node 2 in `hw/firmware/include/secrets.h`), and nothing here changes a board's host or credentials at run time.

The gateway HTTP API (polled by T10 over plain HTTP; no WebSocket) binds to `127.0.0.1:8000` and accepts POSTs only as `application/json`; when `GATEWAY_API_TOKEN` is set, they also need `X-Gateway-Token`. CORS allows only the T10 dev origins and is not authentication. To use T10 from another LAN device, set an API token and bind to the hotspot address; never expose the API beyond the hotspot.

## 🚀 Step 1 — Local gateway and broker (core path)

1. For a new installation follow [broker setup](gateway/README.md#broker-authentication-and-listener). Run these commands once, adding the laptop's hotspot IPv4 to the first command for physical boards. Skip certificate and password creation if already provisioned:
   ```bash
   bash gateway/create-tls.sh
   mosquitto_passwd -c gateway/mosquitto.passwd gateway
   mosquitto_passwd gateway/mosquitto.passwd node1
   mosquitto_passwd gateway/mosquitto.passwd node2
   mosquitto_passwd gateway/mosquitto.passwd simulator  # simulation only
   mosquitto -c gateway/mosquitto.conf -v
   ```
2. In `gateway/`, install and configure:
   ```bash
   python -m pip install -r requirements.txt
   cp .env.example .env
   ```
   Set `COREIOT_GATEWAY_TOKEN` from a CoreIOT device with **Is gateway** enabled, plus `LOCAL_MQTT_USERNAME=gateway` and `LOCAL_MQTT_PASSWORD`. The bridge settings (`ENABLE_BACKEND_BRIDGE`, `BACKEND_URL`, `BACKEND_EMAIL`, `BACKEND_PASSWORD`, `BACKEND_DEVICE_ID`, and the optional `BACKEND_DEVICE_LABEL`, `BACKEND_TIMEOUT_SEC`, `BACKEND_POLL_SEC`, `BACKEND_MUTE_WINDOW_SEC`) live in `.env.example`; leave the bridge disabled unless Step 2 runs.
3. Start it: `python main.py`. Check `http://127.0.0.1:8000/api/health`.
4. Provision Node 1 per `docs/t01-tasmota-sensor-node.md` and flash Node 2 per `hw/firmware/README.md`, pointing both at the laptop's hotspot address. Without hardware, run `python simulator.py --username simulator`.

Detailed broker, ACL, contract and known-limitation notes: [`gateway/README.md`](gateway/README.md).

## 🛠️ Step 2 (optional, bonus N05) — Backend API and mobile app

The backend uses PostgreSQL and a Spring Boot API server packaged via Docker.

### 1. Package the Backend application
Open a terminal in the `be/` folder and build the production-ready `.jar` archive:
```bash
cd be
mvn clean package -DskipTests
```
*Alternatively, if you have Docker but don't want to install Maven/JDK locally, use a Maven container:*
```bash
docker run --rm -v "${PWD}:/app" -w /app maven:3.9-eclipse-temurin-17 mvn clean package -DskipTests
```

### 2. Launch the Services with Docker Compose
Start both the PostgreSQL Database (`fire_alarm_db`) and the API Gateway (`fire_alarm_api`):
```bash
docker compose up -d
```

### 3. Verify Backend Telemetry is Live
```bash
docker compose ps
docker logs -f fire_alarm_api
```
Health check: **[http://localhost:8080/api/](http://localhost:8080/api/)**.

The mobile app is an Expo-managed TypeScript project:

1. `cd fe && npm install --legacy-peer-deps`
2. Point `BASE_URL` in `fe/src/api/client.ts` at your PC: `http://<YOUR_PC_IP>:8080/api`. Never use `localhost` from a physical phone; an Android emulator uses `http://10.0.2.2:8080/api`.
3. `npx expo start --clear`, then scan the QR code in Expo Go (`exp://<YOUR_PC_IP>:8081`).

> 💡 **Determining Your IP Address:** run `ipconfig` in Windows PowerShell and read the IPv4 address of the active Wi-Fi adapter.

To let the gateway feed the backend, set `ENABLE_BACKEND_BRIDGE=true` with `BACKEND_URL`, `BACKEND_EMAIL`, `BACKEND_PASSWORD` and `BACKEND_DEVICE_ID` in `gateway/.env`. `gateway/backend_bridge.py` exports `BackendBridge.from_env(state.snapshot, mute)`, which returns `None` when the bridge is disabled and otherwise an instance with `start()`/`stop()`; the constructor takes the snapshot callable and the mute callable.

---

## 🔑 Default Testing Credentials

Use the following pre-registered credentials on the login screen to sync immediately with the backend API:

* **Email Address**: `vanang@gmail.com`
* **Password**: `123456`

---

## 🧪 Calibration and hardware acceptance

Thresholds are provisional until measured: the SEN0570 baseline and alcohol-vapor trigger after a five-minute warm-up, and the temperature alarm level, must be adopted by both Node 2's local threshold and T12's cloud `SMOKE_THRESHOLD`.

On the real boards and hotspot, before demo:

- [ ] Node 1: `I2CScan` shows `0x38`, the Information page reads `firealarm`, and `SENSOR` arrives every 5 s (with the boot-armed rule).
- [ ] Broker: plaintext, anonymous and wrong-CA clients are refused; `monitor`/`gateway` clients work over TLS. `lsof -nP -iTCP:8883 -sTCP:LISTEN` lists only the intended sockets. No listener on 1883.
- [ ] Node 2: `lab/node2/state`, `ack` and the heartbeat/stale fallback behave as `hw/firmware/README.md` describes.
- [ ] Cloud: a real reading raises `FIRE_ALARM`, dashboard Mute silences the buzzer, `buzzerStatus=false` shows on both sides, and Clear returns to `NORMAL`.

---

## 🛠️ Quick Troubleshooting

### Backend Connection Failures
If the backend does not respond from external devices, add a Windows Defender Firewall rule to open port `8080` (Run PowerShell as Administrator):
```powershell
New-NetFirewallRule -DisplayName "Spring Boot 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow
```

### Resetting Frontend Caches
```bash
npx expo start --clear
```
