# Local IoT Gateway (`gateway/`) — Tasks T08 & T15

Python 3.11+ gateway for the lab laptop. Bridges Node 1 (Tasmota AM2301B) and Node 2 (YoloUNO SEN0570, buzzer and LED) to CoreIOT via `v1/gateway/*` and exposes a local HTTP API for T10.

## Setup and run

1. From the repo root, start Mosquitto: `mosquitto -c gateway/mosquitto.conf -v`.
2. In `gateway/`, install `python -m pip install -r requirements.txt`. Copy `.env.example` to `.env` and set `COREIOT_GATEWAY_TOKEN` using a CoreIOT device with **Is gateway** enabled. Start with `python main.py`.
3. Without physical boards, run `python simulator.py --temp 47 --smoke 500` in another terminal. Use `--host` if the broker is not on loopback.

When Mosquitto binds to the laptop's hotspot address, set `LOCAL_MQTT_HOST` to **that address**, not `127.0.0.1`. Use the anonymous configuration only on an isolated demo hotspot. With broker authentication enabled, set the gateway's `LOCAL_MQTT_USERNAME` to `gateway`. Run `python simulator.py --username simulator` with the simulator's password in that terminal's `LOCAL_MQTT_PASSWORD` (or pass `--password`). Do not reuse the gateway login. The demo-only `simulator` user in the companion `gateway/mosquitto.acl` plays both boards: it needs write access to `tele/lab_node1/#` and `lab/node2/#` and read access to `lab/actuator/cmd` and `lab/gateway/heartbeat`.

## Settings

| Setting | Default | Purpose |
|---|---|---|
| `LOCAL_MQTT_HOST`, `LOCAL_MQTT_PORT` | `127.0.0.1`, `1883` | Local Mosquitto address |
| `LOCAL_MQTT_USERNAME`, `LOCAL_MQTT_PASSWORD` | empty | Optional local broker login; no username means anonymous |
| `COREIOT_HOST`, `COREIOT_PORT`, `COREIOT_USE_TLS` | `app.coreiot.io`, `1883` (or `8883` with TLS), `false` | CoreIOT broker and transport; set the port explicitly if overriding the example |
| `COREIOT_GATEWAY_TOKEN` | empty | Cloud gateway credential; empty disables cloud sync and heartbeat |
| `COREIOT_SENSOR_DEVICE`, `COREIOT_ACTUATOR_DEVICE` | `Fire_Sensor_Test`, `Fire_Actuator_Test` | Child device names |
| `COREIOT_KEEPALIVE_SEC`, `CLOUD_ALIVE_WINDOW_SEC` | `10`, `12` | MQTT keepalive and maximum age of the last CONNACK, PUBACK, or inbound cloud message for heartbeat eligibility |
| `HEARTBEAT_INTERVAL_SEC` | `5.0` | Local heartbeat interval while CoreIOT is live |
| `TELEMETRY_INTERVAL_SEC` | `5.0` | Minimum interval between sensor records |
| `TEMP_FAULT_TIMEOUT_SEC` | `30.0` | Time since startup or last valid temperature before declaring a fault |
| `NODE2_STATE_STALE_SEC` | `15` | Maximum age for forwarding smoke or reconciling Node 2 |
| `RECONCILE_INTERVAL_SEC` | `3` | Interval for comparing Node 2 with the desired state; also checked when Node 2 comes online |
| `RPC_REPLY_TIMEOUT_SEC` | `4.0` | Board ACK deadline, below the dashboard's 4,999 ms limit |
| `GATEWAY_STATE_FILE` | `gateway/.gateway_state.json` | Desired alarm and mute latch; parent directory must be writable |
| `GATEWAY_API_HOST`, `GATEWAY_API_PORT` | `127.0.0.1`, `8000` | Local HTTP bind address |
| `GATEWAY_API_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated browser origins; no wildcard or credentials |
| `GATEWAY_API_TOKEN` | empty | Require `X-Gateway-Token` on POST when set; configure before exposing the API beyond loopback |

Sensor records contain only new, fresh values. A temperature-only or smoke-only record is sent as-is: **main's rule chain ignores partial records; the T12 draft accepts them**. With no CoreIOT token there is no heartbeat, so Node 2 stays in local fallback (yellow idle ring; an active alarm takes precedence).

**Known limitation:** If CoreIOT clears the alarm while the gateway is down, the restored alarm remains until the next cloud command or a local mute silences its buzzer. A local mute does not clear the LED. Authoritative resync needs T12 to expose the alarm state, for example as a shared attribute.

## Local HTTP API

- `GET /api/health` — CoreIOT and node online summary.
- `GET /api/state` — Latest board readings and outputs, plus `acknowledged` and `ackAgoSec` for the current alarm episode.
- `GET /api/devices` — Child devices with `name`, `role`, `online` and `lastSeenAgoSec` (time since the last valid reading or state report, or `null`).
- `POST /api/ack` — Acknowledge the current alarm episode without changing outputs. The acknowledgement clears when both the desired alarm and Node 2's reported alarm are inactive.
- `POST /api/mute` — Send `setBuzzer(false)` to Node 2 and remember the mute when the desired alarm is active. `queued: false` means the command was not sent, not that it was queued for later transport.

Send `{}` with `Content-Type: application/json` for both POSTs. Include `X-Gateway-Token` if configured. A browser origin allowlist is not authentication for LAN clients.

## Tests

From `gateway/`: `python -m pip install -r requirements-dev.txt`, then `python -m pytest -q`. The tests do not contact a broker or CoreIOT.
