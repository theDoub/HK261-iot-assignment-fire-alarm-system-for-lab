# Local IoT Gateway (`gateway/`) — Tasks T08, T15 and the N05 bridge

Python 3.11+ service for the lab laptop. It bridges Node 1 (Tasmota AM2301B) and Node 2 (YoloUNO SEN0570, buzzer and LED) to CoreIOT through `v1/gateway/*`, and exposes the local HTTP API used by T10 (and, optionally, the N05 bridge to `be/`).

Entry point: `python main.py` in `gateway/` starts the FastAPI app in the same process. The design document calls this file `gateway/gateway.py`; that is a naming slip, use `main.py`.

## Setup and run

1. From the repo root, start the broker: `mosquitto -c gateway/mosquitto.conf -v`. The shipped config listens on loopback only and authenticates every client; see [Broker](#broker-authentication-and-listener) before any board joins.
2. In `gateway/`, install `python -m pip install -r requirements.txt`. Copy `.env.example` to `.env` and set `COREIOT_GATEWAY_TOKEN` from a CoreIOT device with **Is gateway** enabled, plus the local broker `LOCAL_MQTT_USERNAME=gateway` and `LOCAL_MQTT_PASSWORD`. Start with `python main.py`.
3. Without physical boards, run `python simulator.py --temp 47 --smoke 500` in another terminal with the `simulator` login (see [Simulator](#simulator-without-hardware)).

Env settings, defaults and the bridge switches are all listed in `.env.example`; the table below explains what each one controls.

| Setting | Default | Purpose |
|---|---|---|
| `LOCAL_MQTT_HOST`, `LOCAL_MQTT_PORT` | `127.0.0.1`, `1883` | Broker address; keep loopback unless the broker is elsewhere |
| `LOCAL_MQTT_USERNAME`, `LOCAL_MQTT_PASSWORD` | empty | Local broker login; the authenticated broker requires `gateway` |
| `COREIOT_HOST`, `COREIOT_PORT`, `COREIOT_USE_TLS` | `app.coreiot.io`, `1883` (`8883` with TLS), `false` | CoreIOT broker and transport |
| `COREIOT_GATEWAY_TOKEN` | empty | Cloud gateway credential; empty disables cloud sync and heartbeat |
| `COREIOT_KEEPALIVE_SEC`, `CLOUD_ALIVE_WINDOW_SEC` | `10`, `12` | MQTT keepalive and maximum age of the last CONNACK, PUBACK or inbound cloud message for heartbeat eligibility |
| `COREIOT_SENSOR_DEVICE`, `COREIOT_ACTUATOR_DEVICE` | `Fire_Sensor_Test`, `Fire_Actuator_Test` | Child device names |
| `HEARTBEAT_INTERVAL_SEC` | `5.0` | Published on `lab/gateway/heartbeat` while CoreIOT is live |
| `TELEMETRY_INTERVAL_SEC` | `5.0` | Sensor record cadence |
| `TEMP_FAULT_TIMEOUT_SEC` | `30.0` | Time since startup or the last valid temperature before `tempSensorFault` |
| `NODE2_STATE_STALE_SEC` | `15` | Maximum age of a Node 2 report used for smoke and reconciliation |
| `RECONCILE_INTERVAL_SEC` | `3` | Desired-state check interval; also runs when Node 2 comes online |
| `RPC_REPLY_TIMEOUT_SEC` | `4.0` | Board ACK deadline, below the dashboard's 4,999 ms limit |
| `GATEWAY_STATE_FILE` | `gateway/.gateway_state.json` | Desired alarm and mute latch; its directory must be writable |
| `GATEWAY_API_HOST`, `GATEWAY_API_PORT` | `127.0.0.1`, `8000` | HTTP bind address |
| `GATEWAY_API_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated browser origins; `*` and credentials are not accepted |
| `GATEWAY_API_TOKEN` | empty | When set, every POST must carry `X-Gateway-Token`; set it before serving anything but the T10 dev UI |
| `ENABLE_BACKEND_BRIDGE` | `false` | Start the N05 `be/` bridge |
| `BACKEND_URL`, `BACKEND_EMAIL`, `BACKEND_PASSWORD` | empty | Spring Boot base URL and the account it logs in with |
| `BACKEND_DEVICE_ID`, `BACKEND_DEVICE_LABEL` | empty | Device the bridge files alerts and suppressions against |
| `BACKEND_TIMEOUT_SEC`, `BACKEND_POLL_SEC`, `BACKEND_MUTE_WINDOW_SEC` | `2.0`, `3.0`, `3600` | Per-request timeout, suppression poll interval, how old a suppression may be |

## Broker authentication and listener

`gateway/mosquitto.conf` has two layers:

- the default listener is `127.0.0.1:1883` and refuses anonymous clients;
- a commented `listener 1883 <HOTSPOT_IP>` is the only way a board reaches the broker. Uncomment it with the laptop's IPv4 address on the demo hotspot, start the broker, and confirm with `lsof -nP -iTCP:1883 -sTCP:LISTEN` that both `127.0.0.1:1883` and `<HOTSPOT_IP>:1883` are listening.

`allow_anonymous false`, `password_file` and `acl_file` are global, so the loopback and hotspot listeners share one set of logins and ACLs. That holds while `per_listener_settings` keeps its default `false`; if it is ever set to `true`, those three options must follow every listener instead. Verify from a second device that a client without credentials is refused. If it is not, stop the broker.

There is no TLS: credentials and messages cross the hotspot in cleartext, so use an isolated hotspot only. `gateway/mosquitto.acl` grants topics per login (`gateway`, `node1`, `node2`, optional `monitor` and `simulator`); `gateway/mosquitto.passwd` is created with `mosquitto_passwd` and never committed.

Node credentials are provisioned once, over the boards' own USB/flash configuration (`docs/t01-tasmota-sensor-node.md` section 7 for Node 1, `hw/firmware/include/secrets.h` for Node 2). Nothing in this repository changes a board's host or credentials at run time.

## Shared wire contract

| Link | Topic / endpoint | Shape |
|---|---|---|
| Node 1 → gateway | `tele/lab_node1/SENSOR`, `tele/lab_node1/LWT` | Tasmota `SENSOR` JSON with `Temperature`/`Humidity` and `TempUnit` `C`; LWT `Online`/`Offline`. Subscribe to these exact topics, never a wildcard |
| Node 2 → gateway | `lab/node2/state` | `{"sampleId","smoke","buzzerStatus","ledStatus","fireStatus","muted","gatewayOnline"}` |
| Node 2 → gateway | `lab/node2/ack`, `lab/node2/status` | ACK for a command id; retained `online`/`offline` |
| Gateway → Node 2 | `lab/actuator/cmd` | Non-retained QoS 0 `{"id","method","params"}` using any `id` of 1–32 printable ASCII characters or a 64-bit integer, under 512 bytes. `setAlarm` takes `{buzzerStatus,ledStatus}` and may carry `muted` in the same command |
| Gateway → Node 2 | `lab/gateway/heartbeat` | Any payload, every 5 s while CoreIOT is alive |

`sampleId` is a string, unique per boot and per ADC cycle, and stays constant across state publishes that only change outputs. It lets the cloud and the bridge tell one smoke sample from a re-reported one. `lab/actuator/cmd` `setAlarm` may include an optional `muted` boolean, applied atomically with the outputs.

Cloud (T15), over `v1/gateway/*`:

- **Sensor telemetry** — a record on every nonempty `TELEMETRY_INTERVAL_SEC` tick, with fresh channels only (`temperature`, optional `humidity`, `smoke`; stale, offline or `smoke: -1` channels are omitted, and no record is sent when all are omitted). Every nonempty record identifies its sample by `sampleTs`, the epoch milliseconds of the reading. Each tick also publishes `smokeValid`/`tempValid` attributes on the sensor device so the dashboard can tell a stale channel from a genuine zero. Sending only fresh channels keeps one dead sensor from blinding the other; T12's chain accepts a record with either channel.
- **Actuator telemetry and attributes** — `buzzerStatus`, `ledStatus` after each report; `fireStatus` plus `node2Online` as attributes, and `tempSensorFault`, `node1Online` on the sensor device. After a revisioned `setAlarm` the gateway also publishes its own `setAlarmRevision`/`setAlarmMuted` (gateway-level attributes) so a client can build the next command.
- **Revisioned `setAlarm`.** A cloud `setAlarm` may carry `{"buzzerStatus","ledStatus","revision","muted"?}`. `revision` is a positive epoch millisecond that changes only on enter or clear, and repeats keep the same value. The gateway persists it, ignores an older revision (answering the RPC as successful and stale), applies an equal revision — honoring its optional `muted` — and keeps reconciling delivery. T12 is expected to repeat the command after the first incident on each accepted telemetry record; the gateway's own reconcile loop covers a missed delivery meanwhile.

## Local HTTP API

Five endpoints, for the T10 dev UI only:

- `GET /api/health` — CoreIOT and node online summary.
- `GET /api/state` — latest readings and outputs, plus `acknowledged`/`ackAgoSec`.
- `GET /api/devices` — child devices with `name`, `role`, `online`, `lastSeenAgoSec`.
- `POST /api/ack` — acknowledge the current alarm episode without changing outputs.
- `POST /api/mute` — `setBuzzer(false)` to Node 2 and remember the mute while the alarm is active. `queued: false` means nothing was sent.

POSTs must be `Content-Type: application/json`; anything else is `415`. `{}` is enough a body. The T10 UI polls `GET /api/state` and `/api/devices` no faster than its own 2 s refresh, sends POSTs with the same `X-Gateway-Token` it keeps in browser storage, and there is no WebSocket endpoint. With `GATEWAY_API_TOKEN` set, a mismatched or missing `X-Gateway-Token` is `401`. CORS only allows the configured origins; it is not authentication, so set the token before serving LAN clients, keep `GATEWAY_API_HOST` on loopback unless T10 needs LAN access, and never expose the API on another network.

## Simulator without hardware

`python simulator.py --temp 47 --smoke 500 --username simulator` plays both boards on the broker. Put its password in that terminal's `LOCAL_MQTT_PASSWORD` or pass `--password`; never reuse the gateway login. `--host` follows `LOCAL_MQTT_HOST`, so keep `127.0.0.1` unless the broker is elsewhere. Remove `simulator` from the password file once the real boards are in use.

## Known limitation

If CoreIOT clears the alarm while the gateway is down, the restored alarm remains until the next cloud command or a local mute. A local mute does not clear the LED. Authoritative resync needs T12 to expose the alarm state, for example as a shared attribute.

## Calibration and hardware acceptance

Thresholds in use today are provisional: Node 2's local smoke threshold and T12's cloud `SMOKE_THRESHOLD` must adopt the value measured on the SEN0570 after a five-minute warm-up, and the temperature threshold likewise. Only the measured values count as calibrated.

No check here is hardware evidence. Before demo, on the real boards and hotspot, confirm: queue numbers, pin map and measured thresholds (`docs/t01-tasmota-sensor-node.md`); the breezeless baseline and alcohol-vapor trigger (`plans/261210-1834-t01-t07-sensor-and-actuator-nodes/phase-05-calibration-and-acceptance.md`); the broker check in Node 1's section 9 that refuses an anonymous client; Node 2 state/ack/heartbeat pairing; and the full cloud path (alert, mute, clear) on CoreIOT. The measured value has to replace Node 2's `LOCAL_SMOKE_THRESHOLD_MV` and T12's `SMOKE_THRESHOLD` together; until then both are provisional demo values.

## Tests

From `gateway/`: `python -m pip install -r requirements-dev.txt`, then `python -m pytest -q`. The tests use an in-memory transport and no broker, cloud tenant or hardware.
