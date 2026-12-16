# HK261 IoT — Lab Fire Alarm System

Two YoloUNO ESP32-S3 boards monitor a lab. **Node 1 measures smoke, temperature and humidity. Node 2 controls the buzzer and red LED.** A Python gateway on the laptop connects the boards to a local dashboard and CoreIOT.

`main` implements this design. Hardware acceptance, sensor calibration and live CoreIOT verification are still open. **Do not flash this version onto the old wiring with the SEN0570 on Node 2.** Both boards enroll directly with their production firmware.

## How it works

| Path | What travels over it |
|---|---|
| Node 1 → Node 2 · encrypted ESP-NOW | A snapshot every second. Node 2 uses fresh smoke readings for local decisions even when the laptop is offline. |
| Node 1 → Mosquitto · MQTT TLS | `tele/lab_node1/SENSOR` about every five seconds, plus retained availability on `tele/lab_node1/LWT`. Smoke comes from `Fire.smoke` in mV or is unavailable with `Fire.smokeFault`. |
| Node 2 ↔ Mosquitto · MQTT TLS | `lab/node2/state` reports outputs, mute, alarm state, `linkFault` and `sensorFault`, not smoke. Node 2 receives commands and gateway heartbeats and acknowledges commands. |
| Gateway ↔ CoreIOT · MQTT TLS | `Fire_Sensor_Test` receives fresh readings and channel validity. `Fire_Actuator_Test` reports actuator state. CoreIOT evaluates alarm rules and sends control requests. |

Node 2 has no independent smoke sensor. A lost radio link and a failed sensor are different faults; neither means the room is safe. This is a course prototype, not a certified fire alarm.

See the [system design and acceptance checklist](firealarm-docs/HK261_IoT_System_Design_and_Plan.md) for the architecture, alarm behavior and course criteria.

## Quick start without boards

Use the simulator to exercise the broker, gateway and local dashboard. You do not need a CoreIOT account, Docker or the mobile app for this path. Use separate terminals, each starting at the repository root.

**Prerequisites:** Python 3.11+, Mosquitto 2.x with `mosquitto_passwd`, Bash, OpenSSL 3+, Node.js and npm.

### 1. Start the local broker

On a **new, simulation-only installation**, create the self-signed broker certificate and separate logins:

```bash
bash gateway/create-tls.sh
mosquitto_passwd -c gateway/mosquitto.passwd gateway
mosquitto_passwd gateway/mosquitto.passwd simulator
chmod 600 gateway/mosquitto.passwd
```

Skip certificate creation if already provisioned. **`mosquitto_passwd -c` overwrites the password file.** Omit `-c` when adding a user to an existing file. If you plan to connect boards, follow the [hotspot setup](gateway/README.md#broker-authentication-and-listener) before creating the certificate.

Start Mosquitto from the repository root so it can resolve the password and ACL files:

```bash
mosquitto -c gateway/mosquitto.conf -v
```

### 2. Start the Python gateway

```bash
cd gateway
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

In `gateway/.env`, set `LOCAL_MQTT_USERNAME=gateway` and `LOCAL_MQTT_PASSWORD` to the gateway login's password. Leave `COREIOT_GATEWAY_TOKEN` empty for local-only use. Keep `ENABLE_BACKEND_BRIDGE=false` unless running the mobile integration.

```bash
python main.py
```

Open [gateway health](http://127.0.0.1:8000/api/health). With no cloud token, CoreIOT stays offline and the gateway does not send cloud heartbeats.

### 3. Simulate both boards

In a separate Bash terminal, enter the **simulator** password at the prompt. The simulator reads its environment, not `gateway/.env`.

```bash
cd gateway
source .venv/bin/activate
read -rsp 'Simulator MQTT password: ' LOCAL_MQTT_PASSWORD; echo
export LOCAL_MQTT_PASSWORD
python simulator.py --username simulator
```

Check [gateway state](http://127.0.0.1:8000/api/state) for fresh readings. Simulation does not test ESP-NOW, physical outputs or local alarm timing. Stop the simulator and revoke its login before using real boards.

### 4. Open the local dashboard

```bash
cd fe/fire-smoke-figma
npm install
npm run dev
```

Open [localhost:5173](http://localhost:5173). In **Settings**, use `http://127.0.0.1:8000` as the API origin. If `GATEWAY_API_TOKEN` is configured, enter it in **X-Gateway-Token**. The dashboard polls every two seconds. **Ack** records acknowledgment; **Mute** requests that Node 2 silence the buzzer.

Keep the HTTP API on loopback unless another device needs access. For LAN access, use an isolated hotspot, set an API token and restrict the bind address and allowed origins. CORS is not authentication. See the [dashboard guide](fe/fire-smoke-figma/README.md) and [gateway API](gateway/README.md#local-http-api).

## Using real boards

Run `./deploy.sh` at the repository root and pick option 1 (fresh all-in-one) to rebuild both firmwares, issue a new broker certificate, erase, flash and set up both boards over USB, deploy the local gateway and optionally pair the boards. Single steps, `status` and `stop` are in the [Automated setup](docs/03-setup-guide.md#2a-automated-setup) section. Wiring, calibration, the CoreIOT rule chain and dashboard import, and the acceptance checklist stay manual.

The manual path is the [end-to-end setup guide](docs/03-setup-guide.md):

1. **Prepare the network.** Use a fixed 2.4 GHz channel and a stable laptop IPv4 address. Follow the [broker guide](gateway/README.md#broker-authentication-and-listener) to create the self-signed broker certificate and provision separate device logins. Use TLS on `8883` without certificate verification; never enable plaintext. Neither board needs a clock or a time source for MQTT.
2. **Verify the hardware.** Check the [pin map](hw/hardware_docs/pin_mapping/README.txt) and [wiring](hw/hardware_docs/wiring_diagram/README.txt). The [custom Tasmota build](hw/tasmota/build.sh) samples smoke on GPIO1 (header A0) unless `FIRE_ADC_GPIO` names another free ADC1 pin. Follow the [Node 1 guide](docs/t01-tasmota-sensor-node.md) for the AM2301B, SEN0570 and provisioning.
3. **Provision and pair.** Flash the custom Tasmota image on Node 1 and the [actuator](hw/firmware/README.md) on Node 2. Complete [AP setup](docs/03-setup-guide.md#10a-ap-setup-no-serial) on each, switch to Production, then [pair directly](gateway/README.md#esp-now-pairing) using `node1` and `node2`. The buzzer and LED are live during testing.
4. **Calibrate and compare.** Power down before rewiring. Supply the SEN0570 with 3.3 V, allow at least five minutes of warm-up and record [measurements](hw/hardware_docs/calibration/README.txt). The 400 mV smoke threshold is provisional. Update [Node 2](hw/firmware/include/config.h) and the [cloud rule chain](CoreIOT/fire_alarm_detection.json) together. Validate the temperature threshold separately.
5. **Verify before use.** Follow the [deployment checklist](firealarm-docs/HK261_IoT_System_Design_and_Plan.md#4-deployment-and-acceptance-checklist) to test radio delivery during broker loss, AP loss and cold boot, local alarms, recovery and rollback.

Record results in the [bench acceptance record](docs/t01-tasmota-sensor-node.md#10-bench-acceptance). Keep credentials, private keys, pairing payloads and board backups out of version control.

## Connect CoreIOT

Create a CoreIOT device with **Is gateway** enabled. Set `COREIOT_GATEWAY_TOKEN` privately in `gateway/.env` and restart the gateway. Follow the [CoreIOT guide](CoreIOT/README.md) to configure the dashboard, rule chain and notification target. Verify both child devices, one notification per incident, remote mute and recovery on the team's tenant. Keep simulated traffic off a live alarm tenant.

## Optional mobile integration

The Spring Boot backend and Expo app are separate from the local dashboard. To run the backend with Maven and Docker Compose:

```bash
cd be
mvn clean package -DskipTests
docker compose up -d
docker compose ps
```

Set `ENABLE_BACKEND_BRIDGE=true` and configure `BACKEND_URL`, `BACKEND_EMAIL`, `BACKEND_PASSWORD` and `BACKEND_DEVICE_ID` in `gateway/.env` using your own test account. Restart the gateway.

From a separate terminal at the repository root:

```bash
cd fe
npm install --legacy-peer-deps
npx expo start --clear
```

Follow the [mobile app configuration](fe/README.md#backend-api-url) to set `EXPO_PUBLIC_API_URL` if needed. A physical phone must use an address it can reach, not the laptop's `localhost`.
