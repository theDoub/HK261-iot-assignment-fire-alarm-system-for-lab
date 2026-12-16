# Local IoT Gateway (`gateway/`)

Python 3.11+ service running on the lab laptop. It manages the local MQTT TLS broker integration, bridges **Node 1** (temperature, humidity, smoke) and **Node 2** (buzzer, red LED) to **CoreIOT** via `v1/gateway/*`, exposes the local HTTP API for the web dashboard, coordinates **ESP-NOW pairing**, and optionally bridges alerts/suppressions to the Spring Boot backend.

Entry point: `python main.py` (starts MQTT clients, reconciliation loop, and the FastAPI server in one process).

---

## Quick Start

### Automated (Recommended)

From the repository root, run:

```bash
./deploy.sh gateway     # Start Mosquitto (8883), Gateway API (8000), and Web Dashboard (5173)
./deploy.sh status      # Check process status, ports, node health, and CoreIOT connectivity
./deploy.sh stop        # Stop services started by deploy.sh
```

Background logs and PID records are stored in `gateway/.run/`. Note that running `./deploy.sh gateway` (or `fresh`) rotates the `gateway` broker password in `gateway/mosquitto.passwd` and `gateway/.env`.

### Manual Setup

1. **Create broker TLS certificate and accounts** (from the repository root):
   ```bash
   # Pass <HOTSPOT_IP> for real boards, or omit for loopback-only simulation
   bash gateway/create-tls.sh <HOTSPOT_IP>
   mosquitto_passwd -c gateway/mosquitto.passwd gateway
   mosquitto_passwd gateway/mosquitto.passwd node1
   mosquitto_passwd gateway/mosquitto.passwd node2
   mosquitto_passwd gateway/mosquitto.passwd monitor
   chmod 600 gateway/mosquitto.passwd
   ```
   > Omit `-c` when adding users to an existing `gateway/mosquitto.passwd`, because `-c` overwrites the file.

2. **Start Mosquitto** from the repository root (required so relative paths in [mosquitto.conf](mosquitto.conf) resolve):
   ```bash
   mosquitto -c gateway/mosquitto.conf -v
   ```

3. **Install dependencies and configure `.env`:**
   ```bash
   cd gateway
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   cp -n .env.example .env
   ```
   Set `LOCAL_MQTT_USERNAME=gateway` and `LOCAL_MQTT_PASSWORD` in `gateway/.env`. Optionally add `COREIOT_GATEWAY_TOKEN` (from a CoreIOT device with **Is gateway** enabled) and `GATEWAY_API_TOKEN`.

4. **Start the gateway:**
   ```bash
   python main.py
   ```
   Verify at `http://127.0.0.1:8000/api/health`.

---

## Environment Configuration

All variables are defined in [.env.example](.env.example):

| Setting | Default | Purpose |
|---|---|---|
| `LOCAL_MQTT_HOST`, `LOCAL_MQTT_PORT` | `127.0.0.1`, `8883` | Local Mosquitto TLS endpoint (certificate unverified) |
| `LOCAL_MQTT_USERNAME`, `LOCAL_MQTT_PASSWORD` | *(empty)* | Local broker login (`gateway`) |
| `COREIOT_HOST`, `COREIOT_PORT` | `app.coreiot.io`, `8883` | CoreIOT MQTT TLS endpoint (verified against system trust roots) |
| `COREIOT_GATEWAY_TOKEN` | *(empty)* | CoreIOT Gateway device token; leave empty for local-only mode |
| `COREIOT_KEEPALIVE_SEC`, `CLOUD_ALIVE_WINDOW_SEC` | `10`, `12` | CoreIOT keepalive and freshness window required for the healthy-cloud heartbeat on `lab/gateway/heartbeat`; otherwise the same beat goes to `lab/gateway/local` |
| `COREIOT_SENSOR_DEVICE`, `COREIOT_ACTUATOR_DEVICE` | `Fire_Sensor_Test`, `Fire_Actuator_Test` | CoreIOT child device names |
| `HEARTBEAT_INTERVAL_SEC` | `5.0` | Publish interval for the `lab/gateway/heartbeat` / `lab/gateway/local` heartbeat |
| `TELEMETRY_INTERVAL_SEC` | `5.0` | Sensor telemetry upload interval to CoreIOT |
| `TEMP_FAULT_TIMEOUT_SEC` | `30.0` | Stale temperature threshold before flagging `tempSensorFault` |
| `NODE2_STATE_STALE_SEC` | `15` | Max age of Node 2 state used during reconciliation |
| `RECONCILE_INTERVAL_SEC` | `3` | Desired-state check interval (also triggers when Node 2 comes online) |
| `RPC_REPLY_TIMEOUT_SEC` | `4.0` | Board ACK timeout for relayed commands |
| `GATEWAY_STATE_FILE` | `gateway/.gateway_state.json` | Persisted desired alarm revision, mute latch, and last dismissed revision |
| `GATEWAY_API_HOST`, `GATEWAY_API_PORT` | `127.0.0.1`, `8000` | FastAPI HTTP bind address and port |
| `GATEWAY_API_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed browser origins (`*` is rejected) |
| `GATEWAY_API_TOKEN` | *(empty)* | Required for HTTP pairing endpoints; when set, also protects `/api/ack`, `/api/mute`, `/api/unmute`, and `/api/dismiss` |
| `ENABLE_BACKEND_BRIDGE` | `false` | Enables optional alert/suppression sync with the Spring Boot backend (`be/`) |
| `BACKEND_URL`, `BACKEND_EMAIL`, `BACKEND_PASSWORD`, `BACKEND_DEVICE_ID` | *(empty)* | Spring Boot backend base URL, login credentials, and target device UUID |
| `BACKEND_TIMEOUT_SEC`, `BACKEND_POLL_SEC`, `BACKEND_MUTE_WINDOW_SEC` | `2.0`, `3.0`, `3600` | Per-request timeout, suppression poll cadence, and max age of an active suppression |

---

## Broker Authentication & Listener Details

- **TLS only on port `8883`:** `gateway/create-tls.sh` creates an owner-only `gateway/tls/` directory containing `broker.key` and a self-signed `broker.crt`. Existing keys/certificates are preserved on reruns.
- **Hotspot binding:** Passing `<HOTSPOT_IP>` writes `gateway/tls/hotspot.conf` to bind a second TLS listener on that IPv4 address (in addition to `127.0.0.1:8883`). Never bind a wildcard address (`0.0.0.0`).
- **Access control:** Anonymous connections are disabled (`allow_anonymous false`). Topic permissions for `gateway`, `node1`, `node2`, `simulator`, and read-only `monitor` are enforced by [mosquitto.acl](mosquitto.acl).
- **Changing hotspot IP:** Put both boards into AP setup mode before switching networks, stop Mosquitto, re-run `bash gateway/create-tls.sh <NEW_HOTSPOT_IP>`, restart Mosquitto, and update the broker host on both boards.
- **Security note:** Local clients skip broker certificate verification so hotspot IPs can change without regenerating certificates. Keep the 2.4 GHz hotspot isolated with a strong WPA2 password, and keep `gateway/mosquitto.passwd` and `gateway/tls/broker.key` private.

Verify listener and read-only `monitor` subscription (with `LOCAL_MQTT_PASSWORD` exported for `monitor`):

```bash
lsof -nP -iTCP:8883 -sTCP:LISTEN
python -c 'import os, ssl, paho.mqtt.client as m; c=m.Client(m.CallbackAPIVersion.VERSION2); c.tls_set(cert_reqs=ssl.CERT_NONE); c.tls_insecure_set(True); c.username_pw_set("monitor", os.environ["LOCAL_MQTT_PASSWORD"]); c.on_connect=lambda c,u,f,r,p: c.subscribe("tele/lab_node1/SENSOR") if not r.is_failure else print(r); c.on_message=lambda c,u,msg: print(msg.topic, msg.payload.decode(), flush=True); c.connect(os.getenv("LOCAL_MQTT_HOST", "127.0.0.1"), int(os.getenv("LOCAL_MQTT_PORT", "8883"))); c.loop_forever()'
```

---

## Local HTTP API

Default base URL: `http://127.0.0.1:8000`

| Method & Path | Description |
|---|---|
| `GET /api/health` | Local MQTT, CoreIOT, Node 1, and Node 2 online summary |
| `GET /api/state` | Latest sensor values, actuator outputs (including `gatewayOnline` and `cloudDetectionReady`, the latter `null` on legacy boards), `acknowledged`, and `ackAgoSec` |
| `GET /api/devices` | Child devices with `name`, `role`, `online`, and `lastSeenAgoSec` |
| `POST /api/ack` | Records operator acknowledgment for the active alarm without altering outputs |
| `POST /api/mute` | Queues `setBuzzer(false)` to Node 2 and latches mute for the active alarm (`queued: false` if local MQTT is down) |
| `POST /api/unmute` | Restores sound without dismissing the alarm. Requires a fresh, online muted alarm report or returns `409`. |
| `POST /api/dismiss` | Clears the alarm and re-arms detection on Node 2 and in the cloud (`queued: false` if local MQTT is down); a persisting fire alarms again after three new readings |
| `GET /api/pairing` | Current ESP-NOW hello state, generation, and ACK progress (requires `GATEWAY_API_TOKEN`) |
| `POST /api/pairing/{approve,rotate,confirm}` | Execute ESP-NOW pairing workflow over HTTP (requires `GATEWAY_API_TOKEN`) |

- All `POST` requests must send `Content-Type: application/json` (otherwise `415`). An empty object `{}` is valid for `/api/ack`, `/api/mute`, and `/api/dismiss`.
- Pairing endpoints return `403` when `GATEWAY_API_TOKEN` is unset, and `401` when `X-Gateway-Token` is missing or invalid.
- Keep `GATEWAY_API_HOST=127.0.0.1` unless LAN access is required; if exposing on an isolated hotspot, set a strong `GATEWAY_API_TOKEN` and restrict `GATEWAY_API_CORS_ORIGINS`.

---

## Wire Contracts (Local MQTT & CoreIOT)

### Local MQTT Topics

| Direction | Topic | Payload / Behavior |
|---|---|---|
| Node 1 → Gateway | `tele/lab_node1/SENSOR`, `tele/lab_node1/STATE`, `tele/lab_node1/LWT` | Tasmota `SENSOR` JSON (`Temperature`, `Humidity`, `Fire.smoke` mV or `Fire.smokeFault`); `STATE.IPAddress`; retained `Online`/`Offline` |
| Node 2 → Gateway | `lab/node2/state`, `lab/node2/ack`, `lab/node2/status` | Outputs, `ip`, `fireStatus`, `muted`, `dismissed`, `gatewayOnline`, `cloudDetectionReady` (optional), `linkFault`, `sensorFault`; command ACKs; retained `online`/`offline` |
| Gateway → Node 2 | `lab/actuator/cmd` | Non-retained QoS 0 `{"id","method","params"}` (`setAlarm` with optional `muted`, `setBuzzer`, or `dismissAlarm` with `{}`), `< 512` bytes |
| Gateway → Node 2 | `lab/gateway/heartbeat` | Non-retained QoS 0 payload `1`, published every 5 s only while CoreIOT is live and no versioned dismissal is awaiting a newer alarm revision: the cloud is the detection source. |
| Gateway → Node 2 | `lab/gateway/local` | Non-retained QoS 0 payload `1`, published every 5 s on the same schedule whenever the cloud is down or a dismissed revision is still awaiting a newer one: the gateway link is healthy but cloud detection is not authoritative. `simulator.py` emulates a board that consumes both topics. |

Node 2 sets `gatewayOnline` on either heartbeat and `cloudDetectionReady` only on `lab/gateway/heartbeat`; both reset after 15 s without a heartbeat. Boards that only know `lab/gateway/heartbeat` keep the previous behavior: they lose `gatewayOnline` after 15 s without one and then use their local smoke threshold, so the healthy-cloud contract above is unchanged for them. Node 2 reports the resulting flags in `lab/node2/state` as `gatewayOnline` and `cloudDetectionReady`; older boards omit the latter, and the gateway then exposes `cloudDetectionReady` as `null` in `/api/state` and publishes no such CoreIOT attribute.

### CoreIOT Cloud Sync (`v1/gateway/*`)

If CoreIOT clears the alarm while the gateway is down, the restored alarm remains until the next cloud command or a local mute. A local mute does not clear the LED; use Dismiss to clear the alarm and re-arm detection. Authoritative resync needs T12 to expose the alarm state, for example as a shared attribute.

- **Sensor telemetry:** Sent every `TELEMETRY_INTERVAL_SEC` with fresh channels only (`temperature`, optional `humidity`, `smoke`, plus `sampleTs`). ADC clipping sends `smokeFault: "saturated"` instead of a voltage, with `smokeValid: false`. Other faulted or stale channels are omitted. Attributes `smokeValid`, `tempValid`, `tempSensorFault`, and `node1Online` are published on `Fire_Sensor_Test`.
- **Actuator state:** `buzzerStatus` and `ledStatus` telemetry plus `fireStatus`, `muted`, `gatewayOnline`, and `node2Online` attributes are published on `Fire_Actuator_Test`; `cloudDetectionReady` is added whenever the board reports it.
- **Dismissal telemetry:** `{"dismissedRevision": N}` alone on `Fire_Sensor_Test` when dismissing a revisioned alarm, and again on reconnect until the cloud sends a newer revision. It carries no readings or `sampleTs`. `dismissAlarm` (params `{}`) is relayed to Node 2 and answered from the board acknowledgment.
- **Revisioned `setAlarm` & reconciliation:** Incoming cloud `setAlarm` commands carry an epoch-ms `revision`. Older revisions are rejected as stale (`stale: true`); an ON command at or below the last dismissed revision is answered `success: false, dismissed: true` and republishes the dismissal telemetry; repeated current revisions preserve any local mute latch; new revisions persist desired state to `GATEWAY_STATE_FILE`. When Node 2 reconnects or misses a command, the reconcile loop replays a single `setAlarm` including `muted: true` if muted.

---

## ESP-NOW Pairing

Both boards must be provisioned in Production mode and connected to the local broker (CoreIOT is not required).

- **Board AP setup helper:** `python setup_boards.py` (from `gateway/` with `.venv` active) guides interactive Wi-Fi/MQTT setup over each board's setup AP.
- **Automated pairing:** Run `./deploy.sh pair` from the repository root, or use **Settings → ESP-NOW pairing** in the web dashboard (requires `GATEWAY_API_TOKEN`).
- **CLI pairing** (from `gateway/` with `main.py` running):
  ```bash
  # 1. Inspect fresh hellos (must be < 90 s old) and verify station MACs against physical boards
  python pairing.py status

  # 2. Approve initial pair using the fixed hotspot Wi-Fi channel (1-13)
  python pairing.py approve --channel 6

  # 3. Wait for staged & active ACKs and verify live encrypted frames on Node 2, then confirm
  python pairing.py confirm

  # Rotate keys or pair a replacement board (revoke old broker password first when replacing)
  python pairing.py rotate --channel 6
  ```

Pairing keys and generation history are stored in the owner-only directory `~/.firealarm-pairing/`. Protect this directory and keep it across restarts.

---

## Simulator Without Hardware

Emulates both Node 1 and Node 2 on the local broker using the `simulator` broker login (reads `LOCAL_MQTT_HOST`, `LOCAL_MQTT_PORT`, and `LOCAL_MQTT_PASSWORD` from the shell environment, not `.env`):

```bash
cd gateway
source .venv/bin/activate
read -rsp 'Simulator MQTT password: ' LOCAL_MQTT_PASSWORD; echo
export LOCAL_MQTT_PASSWORD
python simulator.py --username simulator --temp 47 --smoke 500
```

Stop the simulator and delete the `simulator` user (`mosquitto_passwd -D gateway/mosquitto.passwd simulator`) before connecting physical boards.

---

## Running Tests

Tests use an in-memory transport and require no Mosquitto broker, CoreIOT tenant, or hardware:

```bash
cd gateway
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
