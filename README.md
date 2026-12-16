# Lab Fire Alarm System (HK261 IoT)

A two-node ESP32-S3 fire and smoke alarm system with a local laptop gateway, real-time web dashboard, CoreIOT cloud integration, and optional mobile app.

- **Node 1 (Sensor Node)** reads temperature, humidity, and smoke, streams encrypted **ESP-NOW** snapshots directly to Node 2 every second, and publishes telemetry to the local MQTT broker over TLS.
- **Node 2 (Actuator Node)** drives the alarm buzzer and red LED, responds to cloud/dashboard commands, hosts an on-device status page, and automatically falls back to a local smoke alarm if the gateway or cloud goes offline.
- **Laptop Gateway** runs a local TLS Mosquitto broker, bridges both boards to **CoreIOT**, serves the **Local Web Dashboard** API, and manages ESP-NOW pairing.

> **Note:** This is a course prototype, not a certified life-safety device. Default alarm thresholds (`40 °C`, `400 mV` smoke) are provisional and should be calibrated against your physical SEN0570 sensor before live demos.

---

## Architecture

| Link | Protocol / Port | Purpose |
|---|---|---|
| **Node 1 → Node 2** | Encrypted ESP-NOW (2.4 GHz) | 1 s smoke snapshots so Node 2 can raise `LOCAL_ALARM` even when the laptop or Wi-Fi is down. |
| **Node 1 → Mosquitto** | MQTT TLS (`8883`) | Publishes `tele/lab_node1/SENSOR` (~5 s) with temperature, humidity, and `Fire.smoke` (mV) or `Fire.smokeFault`, plus retained LWT on `tele/lab_node1/LWT`. |
| **Node 2 ↔ Mosquitto** | MQTT TLS (`8883`) | Publishes `lab/node2/state`, `lab/node2/ack`, and retained `lab/node2/status`; subscribes to `lab/actuator/cmd`, `lab/gateway/heartbeat` (cloud ready) and `lab/gateway/local` (gateway present, local fallback). |
| **Gateway ↔ CoreIOT** | MQTT TLS (`8883`, `v1/gateway/*`) | Syncs `Fire_Sensor_Test` telemetry, `Fire_Actuator_Test` state, attributes, and RPCs (`setAlarm`, `setBuzzer`). |
| **Web Dashboard ↔ Gateway** | HTTP (`http://127.0.0.1:8000`) | Polls node state/health every 2 s; handles Acknowledge, Mute Buzzer, and ESP-NOW pairing. |
| **Mobile App ↔ Backend** *(optional)* | HTTP (`http://<host>:8080/api`) | Spring Boot + PostgreSQL backend synced via the gateway's optional backend bridge. |

---

## Hardware Pinout

Both boards are **YoloUNO (ESP32-S3)**. Always power off boards before wiring and connect a common ground.

### Node 1 — Sensor Node (`hw/tasmota/`)
| Component | Signal    | GPIO | Notes |
|---|------------- |---|---|
| **AM2301B (AHT2x)** | I2C SDA / SCL| `GPIO11` / `GPIO12` | 3.3 V, I2C address `0x38` (preset on first boot) |
| **SEN0570 Smoke Sensor** | Analog Out    | `GPIO1` (default) | 3.3 V only; configurable via `FIRE_ADC_GPIO` (`1`–`10`) |

### Node 2 — Actuator Node (`hw/firmware/`)
| Component | Signal | GPIO | Config Constant |
|---|---|---|---|
| **MKE-M03 Buzzer** | SIG | `GPIO5` | `BUZZER_PIN` (`BUZZER_ACTIVE_HIGH = 1`) |
| **Red Alarm LED** | SIG | `GPIO6` | `ALARM_LED_PIN` (active-high) |

---

## Repository Structure

```text
.
├── deploy.sh               # Interactive all-in-one setup, build, flash, gateway & pairing CLI
├── hw/
│   ├── tasmota/            # Custom Tasmota v16.0.0 build kit & patches for Node 1
│   ├── firmware/           # PlatformIO (Arduino/ESP32-S3) firmware & native tests for Node 2
│   └── hardware_docs/      # BOM, pin mapping, wiring records, and calibration logs
├── gateway/                # Python FastAPI gateway, Mosquitto TLS/ACL config, pairing & simulator
├── fe/
│   ├── fire-smoke-figma/   # Local LAN React + Vite web dashboard (port 5173)
│   └── src/                # Optional React Native (Expo SDK 54) mobile app
├── be/                     # Optional Spring Boot 3.4 + PostgreSQL backend (port 8080)
└── CoreIOT/                # ThingsBoard/CoreIOT rule chain, dashboard JSON, and test scripts
```

---

## Prerequisites

- **OS:** macOS or Linux (for `deploy.sh` and local shell commands)
- **Core tools:** Python **3.11+**, Mosquitto **2.x** (with `mosquitto_passwd`), OpenSSL **3+**, Bash, Git
- **Frontend:** Node.js **18+** and `npm` (or `pnpm`)
- **Firmware (for real boards):** PlatformIO (`pio`) and USB data cables for both YoloUNO boards
- **Optional mobile backend:** Java **17**, Maven, Docker & Docker Compose, and Expo Go (**SDK 54**) on your phone

---

## Usage Instructions

Choose the workflow that fits what you want to run:

1. [Automated Setup with Real Boards (`./deploy.sh`)](#1-automated-setup-with-real-boards-recommended) — fastest way to build, flash, configure, start services, and pair both boards.
2. [Quick Start Without Hardware (Simulator)](#2-quick-start-without-hardware-simulator) — test the broker, gateway, and web dashboard using simulated boards.
3. [Manual Hardware Setup & Pairing](#3-manual-hardware-setup--pairing) — step-by-step manual control over each component.
4. [Connect CoreIOT Cloud](#4-connect-coreiot-cloud) — enable cloud rules, history, dashboard, and Discord/platform notifications.
5. [Run Optional Mobile App & Backend](#5-optional-mobile-app--spring-boot-backend) — run the Spring Boot API and Expo mobile app.

---

### 1. Automated Setup with Real Boards (Recommended)

Connect to the internet first (for Python/npm/PlatformIO dependencies), then run from the repository root:

```bash
./deploy.sh
```

The interactive menu walks you through configuration prompts (GPIO, smoke threshold, hotspot SSID/password, optional CoreIOT token, dashboard token) and then runs the selected steps:

```text
 1) Fresh all-in-one   rebuild, new TLS certificate, erase + flash + set up both boards, optional pairing
 2) Build firmware
 3) Deploy local gateway
 4) Flash and set up both boards
 4a) Flash and set up Node 1 only (sensors)
 4b) Flash and set up Node 2 only (buzzer and LED)
 5) Pair boards
 6) Status
 7) Stop local gateway
```

You can also invoke steps directly from the command line or combine them:

```bash
./deploy.sh fresh          # Full clean setup from scratch
./deploy.sh 2,4            # Rebuild firmware, then flash & provision both boards
./deploy.sh node1          # 4a: flash & provision Node 1 using the image from step 2
./deploy.sh node2          # 4b: flash & provision Node 2 only
./deploy.sh gateway        # Start Mosquitto (8883), Gateway API (8000), and Web Dashboard (5173)
./deploy.sh pair           # Run ESP-NOW pairing & confirmation
./deploy.sh status         # Check running processes, ports, node health, and CoreIOT status
./deploy.sh stop           # Stop background services started by deploy.sh
```

> **Notes:**
> - For separate flashes, start the gateway first. Run `./deploy.sh pair` after both nodes are online if they need pairing.
> - Background service logs live in `gateway/.run/` (`mosquitto.log`, `gateway.log`, `dashboard.log`).
> - Services do not auto-start on reboot; after restarting your laptop, reconnect to the hotspot and run `./deploy.sh gateway`.
> - If your default `python3` is older than 3.11, run `PYTHON=python3.13 ./deploy.sh`.

---

### 2. Quick Start Without Hardware (Simulator)

Run the broker, gateway, simulated boards, and local web dashboard in four terminals from the repository root (no CoreIOT account or hardware required).

#### Step 1 — Generate TLS cert, create logins, and start Mosquitto

```bash
bash gateway/create-tls.sh
mosquitto_passwd -c gateway/mosquitto.passwd gateway
mosquitto_passwd gateway/mosquitto.passwd simulator
chmod 600 gateway/mosquitto.passwd
mosquitto -c gateway/mosquitto.conf -v
```

> Omit `-c` if `gateway/mosquitto.passwd` already exists, as `-c` overwrites the file.

#### Step 2 — Start the Python Gateway

```bash
cd gateway
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

Edit `gateway/.env` and set:
- `LOCAL_MQTT_USERNAME=gateway`
- `LOCAL_MQTT_PASSWORD=<password you chose for gateway>`
- Leave `COREIOT_GATEWAY_TOKEN` empty for local-only mode and `ENABLE_BACKEND_BRIDGE=false`.

Start the gateway:

```bash
python main.py
```

Verify it is running at `http://127.0.0.1:8000/api/health`.

#### Step 3 — Start the Board Simulator

In a new terminal:

```bash
cd gateway
source .venv/bin/activate
read -rsp 'Simulator MQTT password: ' LOCAL_MQTT_PASSWORD; echo
export LOCAL_MQTT_PASSWORD
python simulator.py --username simulator
```

To simulate an alarm condition immediately:

```bash
python simulator.py --username simulator --temp 47 --smoke 500
```

Check live state at `http://127.0.0.1:8000/api/state`. Stop the simulator and remove the `simulator` user from `gateway/mosquitto.passwd` before connecting real hardware.

#### Step 4 — Start the Local Web Dashboard

In a new terminal:

```bash
cd fe/fire-smoke-figma
npm install
npm run dev
```

Open `http://localhost:5173`. In **Settings**, confirm the API origin is `http://127.0.0.1:8000` (and enter **X-Gateway-Token** if you configured `GATEWAY_API_TOKEN` in `gateway/.env`). The dashboard polls every two seconds. **Ack** records acknowledgment; **Mute** requests that Node 2 silence the buzzer while the alarm stays active; **Dismiss** ends the alarm on the board, gateway and CoreIOT and re-arms detection. A fire that persists alarms again after three new readings. See the [gateway API](gateway/README.md#local-http-api) and [CoreIOT guide](CoreIOT/README.md) for the command and reset details.

---

### 3. Manual Hardware Setup & Pairing

If you prefer not to use `./deploy.sh`, configure each stage manually:

1. **Isolated 2.4 GHz Hotspot:** Create a private WPA2 2.4 GHz hotspot on a **fixed Wi-Fi channel (`1`–`13`)** and assign the laptop a stable IPv4 address (`<HOTSPOT_IP>`).
2. **Broker TLS & Accounts:**
   ```bash
   bash gateway/create-tls.sh <HOTSPOT_IP>
   mosquitto_passwd -c gateway/mosquitto.passwd gateway
   mosquitto_passwd gateway/mosquitto.passwd node1
   mosquitto_passwd gateway/mosquitto.passwd node2
   mosquitto_passwd gateway/mosquitto.passwd monitor
   chmod 600 gateway/mosquitto.passwd
   mosquitto -c gateway/mosquitto.conf -v
   ```
3. **Build & Flash Node 1 (Sensor):**
   ```bash
   # Optional: prefix with FIRE_ADC_GPIO=<1..10> if not using GPIO1
   ./hw/tasmota/build.sh
   python3 -m esptool --chip esp32s3 --port <NODE1_PORT> write_flash 0x0 hw/tasmota/dist/tasmota32s3.factory.bin
   ```
4. **Build & Flash Node 2 (Actuator):**
   Review `BUZZER_PIN`, `ALARM_LED_PIN`, `BUZZER_ACTIVE_HIGH`, and `LOCAL_SMOKE_THRESHOLD_MV` in [hw/firmware/include/config.h](hw/firmware/include/config.h), then flash:
   ```bash
   pio run -d hw/firmware -e yolo_uno -t upload --upload-port <NODE2_PORT>
   ```
5. **Provision Wi-Fi & MQTT (AP Setup):**
   Each unprovisioned board opens a setup Wi-Fi network (`FireAlarm-Node1-xxxxxx` and `FireAlarm-Node2-xxxxxx`).
   - **Assisted:** Run `python setup_boards.py` inside `gateway/` (with `.venv` active).
   - **Manual:** Join each board's AP, open `http://192.168.4.1`, enter the hotspot SSID/password, `<HOTSPOT_IP>`, and the board's MQTT login (`node1` or `node2`), click **Save & Test Wi-Fi**, then click **Switch to Production**.
   - To reconfigure later without reflashing, click **Reconfigure (AP mode)** on the board's web page or send `FireProvision` over USB serial.
6. **Pair Boards over ESP-NOW:**
   Ensure Mosquitto and `gateway/main.py` are running and both boards are in Production mode.
   - **Via Dashboard:** Set `GATEWAY_API_TOKEN` in `gateway/.env`, save the same token in **Settings → X-Gateway-Token** at `http://localhost:5173`, verify both station MAC addresses in **Settings → ESP-NOW pairing**, enter the hotspot Wi-Fi channel (`1`–`13`), approve, and confirm after observing live frames on Node 2.
   - **Via CLI** (from `gateway/` with `.venv` active):
     ```bash
     python pairing.py status
     python pairing.py approve --channel <CHANNEL>
     # Verify live encrypted frames arriving on Node 2, then confirm:
     python pairing.py confirm
     ```
     Use `python pairing.py rotate --channel <CHANNEL>` when rotating keys or replacing a board.

---

### 4. Connect CoreIOT Cloud

1. In CoreIOT, create a device with **Is gateway** enabled and copy its access token. Do **not** pre-create standalone devices named `Fire_Sensor_Test` or `Fire_Actuator_Test` — the gateway creates and binds them automatically on connect.
2. Add the token to `gateway/.env`:
   ```env
   COREIOT_GATEWAY_TOKEN=<your-gateway-token>
   ```
   Restart the gateway (`./deploy.sh gateway` or `python main.py`).
3. **Import Rule Chain:**
   - Import [CoreIOT/fire_alarm_detection.json](CoreIOT/fire_alarm_detection.json) under **Rule chains**.
   - In the existing **Root Rule Chain**, add a **Rule Chain** node pointing to `Fire Alarm Detection` and connect **Save Timeseries** (`Success`) → **Fire Alarm Detection**.
   - *(Optional notifications)* Create the platform notification template/target and Discord webhook, then patch the rule chain offline before importing:
     ```bash
     python3 CoreIOT/configure_notifications.py \
       --template-id <template-uuid> \
       --target-id <target-uuid> \
       --discord-webhook "<discord-webhook-url>"
     ```
4. **Import Dashboard:** Import [CoreIOT/lab_fire_alarm_system.json](CoreIOT/lab_fire_alarm_system.json) under **Dashboards**.

---

### 5. Optional Mobile App & Spring Boot Backend

The Spring Boot API (`be/`) and Expo mobile app (`fe/`) can run alongside the gateway to provide mobile alerts and timed device mutes.

#### Start the Spring Boot Backend & PostgreSQL

```bash
cd be
mvn clean package -DskipTests
docker compose up -d
docker compose ps
```

The API listens on `http://localhost:8080/api`.

#### Enable the Gateway Backend Bridge

In `gateway/.env`, set:

```env
ENABLE_BACKEND_BRIDGE=true
BACKEND_URL=http://127.0.0.1:8080
BACKEND_EMAIL=<registered-account-email>
BACKEND_PASSWORD=<account-password>
BACKEND_DEVICE_ID=<device-uuid>
```

Restart the gateway.

#### Start the Expo Mobile App

In a separate terminal:

```bash
cd fe
npm install --legacy-peer-deps
npx expo start --clear
```

Scan the QR code with **Expo Go (SDK 54)** on a phone connected to the same network. If the backend runs on another IP or behind a tunnel, specify it explicitly:

```bash
EXPO_PUBLIC_API_URL=http://<YOUR_LAPTOP_IP>:8080/api npx expo start --clear
```

---

## Operating the System

### Local Web Dashboard (`http://localhost:5173`)
- Displays live readings from Node 1 and separates Node 2's gateway link from cloud detection readiness. A connected gateway can request local fallback while CoreIOT is disconnected or keeps replaying a dismissed alarm. Older firmware reports detection as unknown.
- Readings are marked stale after 15 s without an update.
- **Acknowledge** records operator acknowledgment on the gateway without changing outputs.
- **Mute Buzzer** queues `setBuzzer(false)` to Node 2 and confirms the silenced state while keeping the red LED on.

### Gateway HTTP API (`http://127.0.0.1:8000`)
| Endpoint | Description |
|---|---|
| `GET /api/health` | Broker, CoreIOT, and node online summary |
| `GET /api/state` | Latest sensor readings, actuator outputs, and acknowledgment info |
| `GET /api/devices` | Child device online status and last-seen ages |
| `POST /api/ack` | Acknowledge active alarm (`Content-Type: application/json`, body `{}`) |
| `POST /api/mute` | Queue `setBuzzer(false)` on Node 2 (`Content-Type: application/json`, body `{}`) |
| `GET /api/pairing`, `POST /api/pairing/{approve,rotate,confirm}` | ESP-NOW pairing endpoints (require `GATEWAY_API_TOKEN` in `X-Gateway-Token`) |

### Node 2 On-Device Web UI (`http://<NODE2_IP>`)
- Self-contained page on port `80` with live status, **Mute Buzzer**, **2 s Self-Test**, and **Reconfigure (AP mode)**.
- JSON API endpoints: `GET /api/status`, `POST /api/mute`, `POST /api/test`, `POST /api/setup` (all POSTs require `Content-Type: application/json`).

---

## Sensor Calibration

1. Remove the SEN0570 protective film, power at **3.3 V**, and warm up for at least **5 minutes**.
2. Record the steady clean-air baseline `B` (mV) over 2+ minutes, then expose the sensor to a safe test source (e.g., 70° alcohol vapor or match smoke) and record peak `P` (mV).
3. Compute `SMOKE_THRESHOLD = round(B + 0.6 × (P − B))` (keeping at least 100 mV margin above baseline noise).
4. Update **both** `LOCAL_SMOKE_THRESHOLD_MV` in [hw/firmware/include/config.h](hw/firmware/include/config.h) (and reflash Node 2) and `SMOKE_THRESHOLD` in [CoreIOT/fire_alarm_detection.json](CoreIOT/fire_alarm_detection.json) (and re-import into CoreIOT).

---

## Running Tests

```bash
# Gateway unit & integration tests (in-memory transport, no broker needed)
cd gateway && source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q

# Node 2 firmware native unit tests (no hardware needed)
pio test -d hw/firmware -e native

# Local Web Dashboard unit tests
cd fe/fire-smoke-figma && npm test

# CoreIOT rule chain & dashboard offline verification
node CoreIOT/test_detection.js
node CoreIOT/test_dashboard.js
```

---

## Further Documentation

- [Node 1 (Tasmota Sensor Firmware) Reference](hw/tasmota/README.md) — custom Tasmota v16.0.0 build kit, wiring, provisioning, and telemetry contract
- [Node 2 (Actuator Firmware) Reference](hw/firmware/README.md) — RTOS tasks, MQTT/HTTP contracts, local fallback rules, and `FireProvision` protocol
- [Gateway Reference](gateway/README.md) — environment variables, Mosquitto TLS/ACL details, and ESP-NOW pairing runbook
- [CoreIOT Guide](CoreIOT/README.md) — rule chain logic, simulators, and notification setup
- [Local Dashboard Guide](fe/fire-smoke-figma/README.md) — UI behavior and verification
- [Mobile App Guide](fe/README.md) — Expo configuration, API endpoints, and troubleshooting
- [System Design & Acceptance Plan](firealarm-docs/HK261_IoT_System_Design_and_Plan.md)
