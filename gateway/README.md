# Local IoT Gateway (`gateway/`) — Tasks T08, T15 and the N05 bridge

Python 3.11+ service for the lab laptop. The Phase 3 software bridges Node 1 (AM2301B and SEN0570) and Node 2 (buzzer and LED) to CoreIOT through `v1/gateway/*`, and exposes the local HTTP API used by T10 and the optional N05 bridge. Do not pair this version with the legacy Node 2 smoke publisher.

Entry point: `python main.py` in `gateway/` starts the FastAPI app in the same process.

## Setup and run

1. Prepare the [broker certificate and logins](#broker-authentication-and-listener) first. Start `mosquitto -c gateway/mosquitto.conf -v` from the repository root as the account that owns the files.
2. In `gateway/`, install `python -m pip install -r requirements.txt`. Copy `.env.example` to `.env` and set `COREIOT_GATEWAY_TOKEN` from a CoreIOT device with **Is gateway** enabled, plus the local broker `LOCAL_MQTT_USERNAME=gateway` and `LOCAL_MQTT_PASSWORD`. Start with `python main.py`.
3. Without physical boards, run `python simulator.py --temp 47 --smoke 500` in another terminal with the `simulator` login (see [Simulator](#simulator-without-hardware)).

Env settings, defaults and the bridge switches are all listed in `.env.example`; the table below explains what each one controls.

| Setting | Default | Purpose |
|---|---|---|
| `LOCAL_MQTT_HOST`, `LOCAL_MQTT_PORT` | `127.0.0.1`, `8883` | TLS only; the host must match a certificate SAN |
| `LOCAL_MQTT_CA_FILE` | `tls/ca.crt` beside `config.py` | Lab CA certificate; use an absolute path for an override |
| `LOCAL_MQTT_USERNAME`, `LOCAL_MQTT_PASSWORD` | empty | Local broker login; the authenticated broker requires `gateway` |
| `COREIOT_HOST`, `COREIOT_PORT` | `app.coreiot.io`, `8883` | TLS only, verified against system trust roots, not the lab CA |
| `COREIOT_GATEWAY_TOKEN` | empty | Cloud gateway credential; empty disables cloud sync and heartbeat |
| `COREIOT_KEEPALIVE_SEC`, `CLOUD_ALIVE_WINDOW_SEC` | `10`, `12` | MQTT keepalive and maximum age of the last CONNACK, PUBACK or inbound cloud message for heartbeat eligibility |
| `COREIOT_SENSOR_DEVICE`, `COREIOT_ACTUATOR_DEVICE` | `Fire_Sensor_Test`, `Fire_Actuator_Test` | Child device names |
| `HEARTBEAT_INTERVAL_SEC` | `5.0` | Published on `lab/gateway/heartbeat` while CoreIOT is live |
| `TELEMETRY_INTERVAL_SEC` | `5.0` | Sensor record cadence |
| `TEMP_FAULT_TIMEOUT_SEC` | `30.0` | Time since startup or the last valid temperature before `tempSensorFault` |
| `NODE2_STATE_STALE_SEC` | `15` | Maximum age of a Node 2 report used for actuator reconciliation |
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

**Migrating from plaintext:** stop the old listener. Set both `LOCAL_MQTT_PORT` and `COREIOT_PORT` to `8883` in existing environments, remove `COREIOT_USE_TLS`, and rotate credentials previously sent without TLS. Rebuild both boards with the new broker trust before restarting the demo. `COREIOT_PORT=1883` logs a legacy-port warning but still requires verified TLS; a custom port never selects plaintext. Verify the CoreIOT service offers MQTT TLS and its certificate matches `COREIOT_HOST`; if unavailable, leave the token empty for local-only use (no cloud heartbeat). Never disable verification.

From the repository root, use Mosquitto 2.x, Python 3, Bash and OpenSSL 3 or newer:

1. Give the laptop a static or DHCP-reserved IPv4 address on the isolated hotspot; use the same address for the listener, certificate SAN and board broker settings. Run `bash gateway/create-tls.sh <HOTSPOT_IP>` with that address, or omit the argument for loopback-only simulation. This creates `gateway/tls/` once with a private `broker.key`, a one-year `broker.crt` and a public `ca.crt`. The certificate covers `localhost`, `127.0.0.1` and the supplied address. The temporary CA signing key is discarded. Keep the directory owner-only and give only public trust material to clients. Never share the broker key.
2. Create per-client logins using the commands in [mosquitto.conf](mosquitto.conf). Use `-c` only on first creation; it overwrites the password file. Keep `gateway/mosquitto.passwd` private. Global login requirements and [topic ACLs](mosquitto.acl) apply to both listeners; `monitor` is read-only, `simulator` is bench-only.
3. The default listener is `127.0.0.1:8883`. Supplying an IPv4 address to the script also creates `gateway/tls/hotspot.conf` with a TLS listener bound to that address. No manual listener edits are needed. Mosquitto includes every `.conf` file in `gateway/tls/`; keep unrelated files out. Do not bind a wildcard address.
4. Set up [Tasmota](../docs/t01-tasmota-sensor-node.md) and [Arduino](../hw/firmware/README.md) with their own logins and trusted broker identity. Before an offline demo provide trusted local NTP on UDP 123. On Tasmota set `NtpServer1`, `NtpServer2` and `NtpServer3` to reachable numeric local NTP addresses (repeat the same IP if there is only one); configure both Arduino/receiver NTP slots likewise. Never paste keys or passwords into a shared console.
5. Check `lsof -nP -iTCP:8883 -sTCP:LISTEN` and confirm no listener on `1883`. For each address, run `openssl s_client -connect <IP>:8883 -CAfile gateway/tls/ca.crt -verify_ip <IP> -verify_return_error` and require successful verification. Verify anonymous MQTT fails and an authorized monitor receives messages with `mosquitto_sub -h <IP> -p 8883 --cafile gateway/tls/ca.crt -t tele/lab_node1/SENSOR -v` using private client credentials.

**Rotation:** before expiry, a hotspot IP change, or suspected compromise, stop the broker and securely move the old directory outside the repository. Issue a new identity, update all client trust and the listener address together, and repeat the checks. Do not restore a compromised identity. ESP-NOW peer enrollment is a separate step; TLS alone does not provision the radio keys.

## ESP-NOW bench pairing (Phase 1.5)

Use `node1` for Tasmota and a separate `bench_node2` password for the receiver, not the production actuator login. Create that login before starting Mosquitto. Both boards need the private broker's public CA, Wi-Fi and their own login. On an isolated AP provide local NTP before enrollment. The gateway needs no cloud token. The broker and gateway can see the keys; trust both machines and keep debug payload capture off.

From `gateway/` with `python main.py` running under the same macOS/Linux account:

1. Run `python pairing.py status`. Verify the two reported station MACs against the physical boards. A hello alone cannot grant access. Do not use the simulator for enrollment.
2. Run `python pairing.py approve --channel 6` with the actual fixed AP channel (1-13). Review the addresses and type `yes`. Both boards must have reported within 90 seconds. The next hellos receive the same generation and keys, with opposite peers. Delivery is non-retained, with no persistent sessions.
3. Check `status` for two staged then two active ACKs. If interrupted, restart the same gateway and let the boards refresh. Do not rotate to retry a dropped message. Check fresh encrypted frames on the receiver, wait for both hellos to report the new generation, then run `python pairing.py confirm`. Confirmation records operator evidence, not ongoing link health. A split pair is not accepted.
4. For a replacement, stop the broker, change the affected login password and provision only the replacement. Restart the broker to disconnect the retired client. Verify both addresses again and run `python pairing.py rotate --channel 6`. This also handles a reset device. Repeat delivery checks and confirmation. Revoke `bench_node2` at production cutover. Do not restore a revoked key.

`~/.firealarm-pairing/` is owner-only and contains unencrypted key material. Protect the laptop and backups. Keep the journal across restarts. Same-peer rotation retains one prior record; replacement drops it. Neither board automatically restores it. For supervised recovery, verify the trusted hardware and approve a **fresh generation with new keys**, never reinstall an old record or reuse a revoked key. A board that logs a storage fault is not an unpaired board; isolate it, reboot to resolve uncertain writes and, only if it still cannot read storage, have the operator re-provision it from clean flash and rotate.

**Lost gateway journal:** restore a current, trusted backup if it contains the same non-revoked generation. Otherwise verify both recent hellos and use `approve --channel N` with the new empty journal. The hellos report only active generations, so a board may already have staged that generation with different keys (`conflict` on the receiver) or have a higher stage (`older`). Wait for fresh hellos and approve `rotate --channel N` to advance beyond the stranded stage; do not resend different keys at the conflicting generation, edit generations downward, or silently clear NVS. If the last issued generation is unknown and an approved rotation does not resolve the conflict, stop for supervised re-provisioning. Do not confirm until both boards report the new generation and the receiver proves delivery.

The gateway does not expose pairing through HTTP, CoreIOT, monitor or simulator topics. If time or MQTT fails, continue on the last valid radio record and stop the cutover until verified. Cold boot with the hotspot up but Internet off, first with local time and then without it; restore time and measure TLS and radio recovery. On hardware, record radio delivery while the broker is stopped, the AP is off and at cold boot without the AP, per the [Phase 1 timing gate](../plans/261214-0351-t01-tasmota-espnow-mqtt/phase-01-start.md#exit-gate). Leave the SEN0570 wiring on Board #2 until the radio gate passes. Until then this gateway reports no smoke, because it reads smoke only from Node 1's `Fire.smoke`.

## Shared wire contract

| Link | Topic / endpoint | Shape |
|---|---|---|
| Node 1 → gateway | `tele/lab_node1/SENSOR`, `tele/lab_node1/LWT` | Tasmota `SENSOR` JSON with `Temperature`/`Humidity` and `TempUnit` `C`; LWT `Online`/`Offline`. Subscribe to these exact topics, never a wildcard |
| Node 2 → gateway | `lab/node2/state` | Actuator state, `linkFault` and `sensorFault`; no smoke reading or ADC sample ID |
| Node 2 → gateway | `lab/node2/ack`, `lab/node2/status` | ACK for a command id; retained `online`/`offline` |
| Gateway → Node 2 | `lab/actuator/cmd` | Non-retained QoS 0 `{"id","method","params"}` using any `id` of 1–32 printable ASCII characters or a 64-bit integer, under 512 bytes. `setAlarm` takes `{buzzerStatus,ledStatus}` and may carry `muted` in the same command |
| Gateway → Node 2 | `lab/gateway/heartbeat` | Any payload, every 5 s while CoreIOT is alive |

Node 1 supplies `Fire.smoke` in mV or `Fire.smokeFault` independently of temperature. Identify snapshots by `(boot, seq)` and AHT conversions by `(boot, ahtMs)`. `lab/actuator/cmd` `setAlarm` may include an optional `muted` boolean, applied atomically with the outputs.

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

`python simulator.py --temp 47 --smoke 500 --username simulator` plays both boards on the broker. Set `LOCAL_MQTT_PASSWORD` privately in that terminal; never reuse the gateway login. `--host`, `--port` and `--cafile` default to the corresponding `LOCAL_MQTT_*` environment settings, not a `.env` file. Remove `simulator` from the password file once the real boards are in use.

## Known limitation

If CoreIOT clears the alarm while the gateway is down, the restored alarm remains until the next cloud command or a local mute. A local mute does not clear the LED. Authoritative resync needs T12 to expose the alarm state, for example as a shared attribute.

## Calibration and hardware acceptance

Thresholds in use today are provisional: Node 2's local alarm threshold (`LOCAL_SMOKE_THRESHOLD_MV`, now applied to the smoke value received from Node 1) and T12's cloud `SMOKE_THRESHOLD` must adopt the value measured on the SEN0570 after a five-minute warm-up, and the temperature threshold likewise. Only the measured values count as calibrated.

No check here is hardware evidence. Before demo, on the real boards and hotspot, confirm: queue numbers, pin map and measured thresholds (`docs/t01-tasmota-sensor-node.md`); the breezeless baseline and alcohol-vapor trigger (`plans/261210-1834-t01-t07-sensor-and-actuator-nodes/phase-05-calibration-and-acceptance.md`); the broker check in Node 1's section 9 that refuses an anonymous client; Node 2 state/ack/heartbeat pairing; and the full cloud path (alert, mute, clear) on CoreIOT. The measured value has to replace Node 2's `LOCAL_SMOKE_THRESHOLD_MV` and T12's `SMOKE_THRESHOLD` together; until then both are provisional demo values.

## Tests

From `gateway/`: `python -m pip install -r requirements-dev.txt`, then `python -m pytest -q`. The tests use an in-memory transport and no broker, cloud tenant or hardware.
