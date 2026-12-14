# Fire alarm sensor node (YoloUNO / ESP32-S3)

> **Phase 3 integration:** The ADC wiring, sampling and smoke payload examples below describe the legacy firmware. This build takes smoke from [encrypted peer frames](src/peer_transport.cpp) and publishes `linkFault` and `sensorFault` instead of `smoke` and `sampleId`. Keep the legacy firmware on the legacy wiring until bench acceptance. The shipped broker ACL reserves receiver enrollment for `bench_node2`, not production `node2`.

Firmware for node 2 of the lab fire alarm system. The board reads the SEN0570 smoke sensor, drives a
buzzer and a WS2812 ring, and exposes a status page and an MQTT contract. The alarm works without the
network: a cloud command and a local smoke rule both raise it, and a lost gateway falls back to the
local rule.

## What the node does

- Samples the smoke sensor every second, decides on a 5 s cycle, and drives the buzzer from a safety
  task that outranks everything network-related. A stalled HTTP request, MQTT socket or ring write can
  delay messages, never the alarm or the buzzer.
- Publishes its state to `lab/node2/state`, accepts commands on `lab/actuator/cmd`, and answers each
  applied or rejected command on `lab/node2/ack`.
- Treats the gateway as alive only while heartbeats keep arriving on `lab/gateway/heartbeat`. Without
  them it raises its own alarm from the smoke rule, and with no alarm it shows the ring dim yellow.
- Serves a self-contained page on port 80 (status, mute, 2 s self-test). No external assets, because
  the hotspot may have no internet. The page cannot change the broker host or the credentials: both
  are fixed in `secrets.h`, so a hotspot user can never redirect the node's login to another host.

### Tasks

All values are in `include/config.h`. The safety and ring tasks share core 1 with the Arduino loop.

| Task | Priority | Stack | Core | Runs |
|---|---|---|---|---|
| `safety` | 2 | 4096 B | 1 | Smoke sampling (1 s), alarm cycle (5 s), gateway refresh on every wake, self-test timeout (2 s), buzzer |
| `ring` | 1 | 2048 B | 1 | Waits on a one-slot colour queue and writes the ring |
| `web` | 1 | 8192 B | 1 | `server.handleClient()` on its own socket, polled every 10 ms |
| `mqtt` | 1 | 8192 B | 0 | MQTT connect, `loop()`, publishes and acks |
| Arduino `loop` (priority 1) | 1 | — | 1 | Idles |

The safety task sleeps until the next sample, the next cycle or the end of a self-test, whichever is
first, and is also woken by a notification from a network task after a command, a mute or a heartbeat.
It reads the ADC outside the state mutex and takes every decision time under it. The safety task hands
the ring its colour through `xQueueOverwrite` and never waits for the ring. If the safety or ring task
cannot be created the board restarts rather than lose the local alarm.

The web and MQTT tasks own one socket each, on the core the safety task does not use: a connect or a
packet write blocked on a dead broker stalls the MQTT task only, and the page keeps answering. The web
task never reads or writes the MQTT socket; the MQTT task publishes the connectivity flag it stores
under the state mutex. A mute taken from the page wakes the MQTT task, which publishes the new state
within one poll interval.

## Wiring

| Signal | GPIO | `config.h` constant | Notes |
|---|---|---|---|
| Smoke analogue (SEN0570 OUT) | 1 | `SMOKE_PIN` | ADC1, 11 dB attenuation (about 3100 mV full scale) |
| Buzzer (MKE-M03 SIG) | 5 | `BUZZER_PIN` | `BUZZER_ACTIVE_HIGH = 1` |
| WS2812 ring data | 7 | `LED_RING_PIN` | 12 pixels, GRB, 800 kHz, brightness 40 |
| 5 V | — | — | Buzzer module and ring |
| 3V3 | — | — | SEN0570 VCC (never 5 V) |

Every value above — pin numbers, `NUM_LEDS = 12`, `BUZZER_ACTIVE_HIGH`, `LOCAL_SMOKE_THRESHOLD_MV =
400` mV and `LED_BRIGHTNESS` — is **provisional** until the bench checks are done. The candidates,
the "TO VERIFY" lines and the wiring order live in [`../hardware_docs/`](../hardware_docs/):
[`pin_mapping/`](../hardware_docs/pin_mapping/README.txt),
[`wiring_diagram/`](../hardware_docs/wiring_diagram/README.txt),
[`calibration/`](../hardware_docs/calibration/README.txt),
[`bill_of_materials/`](../hardware_docs/bill_of_materials/README.txt).

## Setup

1. `cp include/secrets.example.h include/secrets.h`, then set `WIFI_SSID`, `WIFI_PASSWORD`,
   `MQTT_HOST_DEFAULT` (the numeric hotspot IPv4 address of the laptop), keep
   `MQTT_PORT` at `8883`, and set `MQTT_USERNAME` (`node2`) and `MQTT_PASSWORD` (the matching broker
   password). Create that login using [`gateway/mosquitto.conf`](../../gateway/mosquitto.conf) and
   flash the board before switching the broker to authenticated mode. The gitignored `secrets.h`
   and both MQTT credential settings are required at build time. An empty username connects
   anonymously, which this broker rejects. The broker host is fixed at build time, so the board never
   sends its login to a host chosen at runtime.
   The build also needs the gitignored `include/mqtt_ca.h`, generated from the public lab CA PEM in
   `gateway/tls/ca.crt`; see [TLS and trusted time](#tls-and-trusted-time).
2. Adjust `include/config.h` for the hardware: pins, `NUM_LEDS`, `BUZZER_ACTIVE_HIGH`,
   `LOCAL_SMOKE_THRESHOLD_MV`, `LED_BRIGHTNESS`. TCP connect and socket timeouts and the MQTT buffer
   size are there too.
3. Changing Wi-Fi, the broker host, the MQTT credentials or the CA needs a reflash.

## TLS and trusted time

The node speaks MQTT over TLS 1.2 or newer on port 8883 only. The TLS client installs the lab root
CA, so the broker chain and the host in `MQTT_HOST_DEFAULT` are both verified; insecure mode is never
selected and there is no plaintext fallback. A failed handshake leaves MQTT down and the local alarm
running, exactly like a dead broker.

Create the lab identity once per laptop and hotspot address, from the repository root:

```sh
bash gateway/create-tls.sh <HOTSPOT_IP>
```

The script writes `gateway/tls/ca.crt`, the broker certificate and key, and (with an address)
`gateway/tls/hotspot.conf` with the TLS listener; see [`gateway/README.md`](../../gateway/README.md).
No manual edit of `gateway/mosquitto.conf` is needed. The script never overwrites an existing
`gateway/tls` directory. The private CA key is discarded, and only the public `gateway/tls/ca.crt`
leaves the laptop. The leaf carries an IP SAN and a matching DNS SAN for the numeric hotspot address
plus `localhost`/loopback.

Then generate the CA header from that public PEM, from `hw/firmware/`:

```sh
{ printf '#pragma once\nstatic const char MQTT_CA_CERT[] = R"PEM(\n'; \
  cat ../../gateway/tls/ca.crt; printf ')PEM";\n'; } > include/mqtt_ca.h
```

`include/mqtt_ca.h` is gitignored; regenerate it whenever `gateway/tls` is recreated (a new laptop or
hotspot address), then reflash. Rotation is one identity at a time: stop the broker, move the old
`gateway/tls` directory away rather than reusing it, rerun the script and its checks, regenerate
`mqtt_ca.h`, reflash every client, and only then restart the demo (`gateway/README.md` has the full
sequence). The CA signing key is discarded after the single leaf is issued, so the lab trusts exactly
that CA and leaf pair.

The server certificate must be valid for the value the board connects to: the numeric hotspot IPv4
address (IP SAN). A DNS name works only if it is a SAN and resolves from the board; `localhost` is the
board itself, so the `localhost`/loopback SAN is for the laptop-side `mosquitto_sub`/`pub` commands
only. A name is resolved on every attempt, and the verified name is the one passed to the TLS
handshake.

Trusted time: TLS waits for a plausible wall clock before its first attempt, because a 1970 clock
makes every certificate look not-yet-valid. `setup()` starts SNTP (`MQTT_NTP_SERVER_1`/`_2`, defaults
in `config.h`, overridable in `secrets.h`) in the background; the MQTT task alone waits, retries
every `RECONNECT_INTERVAL_MS` and logs `mqtt: waiting for SNTP before TLS` until `time()` reaches
2024-01-01 UTC. The safety task, the page and the local alarm never wait for it. **Hard prerequisite:
the hotspot must reach those NTP servers.** For an offline hotspot, give the laptop a static or
reserved hotspot IPv4, use it for the broker listener and certificate SAN, and set both
`MQTT_NTP_SERVER_1` and `_2` in `secrets.h` to a reachable numeric local NTP address. With no valid
time MQTT stays down (fail-closed) while the local alarm still works. The serial log makes that
state visible. See [gateway setup](../../gateway/README.md#broker-authentication-and-listener) for
the corresponding numeric Tasmota NTP settings and cold-boot check.

Certificate validity: this core (espressif32 9.0.0) builds mbedTLS without
`CONFIG_MBEDTLS_HAVE_TIME_DATE`, so the handshake verifies the chain and host but not `notBefore`/
`notAfter`. `MqttNetworkClient` therefore checks the verified peer certificate retained by the TLS
session on the first application write of every connection, before PubSubClient's CONNECT packet
carries the broker username and password. Both ends are inclusive; a missing peer certificate, an
unrepresentable date, a pre-2024 clock or a time outside the window makes that write return zero, so
no MQTT byte is sent. The attempt then times out, is logged as `peer certificate outside its validity
window`, and is retried on the normal schedule. Chain and host verification are unchanged.
`test/test_cert_time` covers before, at and after both boundaries.

Clock trust: SNTP is not authenticated. A hostile NTP server can shift the clock, which could make a
CA-signed but expired leaf look current; it cannot substitute a certificate that fails the lab CA or
host check. The isolated lab hotspot is the accepted trust boundary — use a local NTP server under
operator control (set in `secrets.h`) when that matters. Clock skew can also reject a genuinely
current certificate, which fails closed.

Time and stall limits: Wi-Fi association is asynchronous; a TCP connect or a later socket read/write
uses `MQTT_CONNECT_TIMEOUT_MS` (1 s), and the TLS handshake uses `MQTT_TLS_HANDSHAKE_TIMEOUT_S`
(10 s). These are per-operation settings, not a measured end-to-end reconnect bound. The waits run
in the MQTT task on core 0, not in the safety and ring tasks on core 1. On hardware, time the
attempts and check sampling, the page and local fallback while the broker is unreachable and while
TLS is refused. Record the cold-boot-to-MQTT and restore-to-MQTT times before tuning either timeout.

## Commands

PlatformIO is at `~/.platformio/penv/bin/pio` (not on `PATH`).

| Task | Command |
|---|---|
| Build | `~/.platformio/penv/bin/pio run -e yolo_uno` |
| Unit tests on the host (no board) | `~/.platformio/penv/bin/pio test -e native` |
| Flash | `~/.platformio/penv/bin/pio run -e yolo_uno -t upload` |
| Monitor (115200 baud) | `~/.platformio/penv/bin/pio device monitor -b 115200` |

The `native` environment runs `test/test_alarm_logic` and `test/test_cert_time` with Unity and the
same ArduinoJson version as the device. The boot log prints the reset reason, pins, broker host and
build time, and the IP once Wi-Fi is up (`wifi: connected ip=... broker_host=...`). USB CDC is on at
boot, so the monitor follows the native USB port.

## Ring colours

| Colour | Meaning |
|---|---|
| Red, full `LED_BRIGHTNESS` | Alarm LED on (`ledStatus`), a local alarm, or the self-test |
| Dim green | Gateway online, no alarm |
| Dim yellow | Gateway offline (local mode), no alarm |
| Off | Boot, while the ring task has not drawn yet |

Green and yellow use one eighth of a channel; red uses the full channel, then the strip brightness
caps current draw. The ring goes straight to red when an alarm starts and may draw a moment after the
buzzer, because the ring task runs below the safety task.

## MQTT contract

Client id `node2-<station MAC in hex>`. TLS 1.2+ only, broker port `MQTT_PORT` (fixed at 8883), server
chain and host verified against the lab CA in `include/mqtt_ca.h`. Keep-alive 5 s, socket timeout 1 s,
TCP connect timeout 1 s, TLS handshake limit 10 s, clean session. SNTP must have set a plausible clock
before the first attempt; see [TLS and trusted time](#tls-and-trusted-time).

| Direction | Topic | QoS / retain | Payload |
|---|---|---|---|
| Publish | `lab/node2/state` | QoS 0, not retained | `{"sampleId":"a1f3c9-15000","smoke":420,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}` |
| Subscribe | `lab/actuator/cmd` | QoS 1 | `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` or `{"id":18,"method":"setBuzzer","params":false}` |
| Publish | `lab/node2/ack` | QoS 0, not retained | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` or `{"id":null,"success":false,"error":"Invalid RPC command"}` |
| Subscribe | `lab/gateway/heartbeat` | QoS 0 | Any payload; only its arrival matters |
| Publish (LWT and connect) | `lab/node2/status` | QoS 0, **retained** | `offline` (will message), `online` (on every successful connect) |

State fields:

| Field | Value |
|---|---|
| `sampleId` | Boot id plus the ADC cycle the `smoke` value belongs to, e.g. `a1f3c9-15000`. Unique per boot and cycle; repeated unchanged by every publish until the next cycle, so the gateway records a reading once even when actuator changes publish more often |
| `smoke` | Last averaged smoke reading in mV, or `-1` before the first sample and when no sample in the batch was valid |
| `buzzerStatus` / `ledStatus` | Outputs after the mute latch and the local alarm |
| `fireStatus` | `NORMAL`, `FIRE_ALARM` (cloud outputs on) or `LOCAL_ALARM` (local smoke rule) |
| `muted` | The mute latch |
| `gatewayOnline` | Heartbeat fresh as of the last check, at least once per second |

The state goes out after every successful connect, whenever the alarm state changes (outputs,
`fireStatus`, `muted`, `gatewayOnline`), and at least every 5 s — that periodic publish is also what
carries a new `smoke` value. A publish that fails is repeated on the next loop
pass, because its revision was not recorded.

### Command rules

- Commands must be published **non-retained**. PubSubClient cannot see the retain flag, so a retained
  command would replay on every reconnect.
- `id`: an integer in the signed or unsigned 64-bit range, or a string of 1 to 32 printable ASCII
  characters (`0x20`–`0x7E`), counted on the decoded value. Anything else — including an explicit
  `null`, a float, an object or an over-long or non-printable string — fails with `"id":null` and
  `success:false`. A missing `id` is accepted and echoed as `null`, for manual tests.
- Payloads must be **under 512 bytes**. A payload of 512 bytes or more is dropped before parsing, with
  a log line and no ack. The MQTT packet buffer is 534 bytes (`MQTT_BUFFER_SIZE`), which carries the
  16-character topic and QoS 1 framing on top of a 511-byte payload.
- `setAlarm` needs a `params` object with boolean `buzzerStatus` and `ledStatus`, plus an optional
  boolean `muted`. `muted` latches or clears the mute in the same step, so a restore command can set
  the alarm and its mute atomically and the buzzer never sounds in between. Without `muted`, a
  `setAlarm` that keeps an alarm active leaves the mute as it is (a repeated telemetry restore must not
  undo it); one that turns both outputs off clears it. `setBuzzer` needs a boolean `params`. A JSON
  root that is not an object, unparsable JSON, or text after the value answers `"Invalid JSON
  request"`; a wrong `id`, method or params shape answers `"Invalid RPC command"`.
- On success the state is published first, then the ack, on every applied command even when nothing
  changed. **The ack follows a successful state publish only**; when the publish fails the ack is
  withheld (log line) and the gateway's retry or replay covers the command.
- The ack's `buzzerStatus` and `ledStatus` describe the outputs **after** the safety task serviced the
  command, so an alarm raised by that pass already shows in them.
- A notification wakes the safety task before the ack snapshot is taken; the one exception is a
  safety task inside a short ADC driver lock.

### What the gateway must do

- Publish `lab/gateway/heartbeat` every 5 s, and only while its cloud session is up. Any payload works;
  the node timestamps the heartbeat when its MQTT task reads it.
- Publish commands non-retained, each with a valid `id`, and treat a missing ack as retryable.
- When `lab/node2/status` becomes `online`, replay the last `setAlarm` it forwarded with
  `"muted":true` in the same params when that alarm was muted. This restores the outputs after a board
  reset or a command lost while the board was offline, without an audible step.
- Treat `"smoke": -1` as an invalid reading, not as clean air, and record a sample once per
  `sampleId`: a state publish that only changes the outputs repeats the previous id.

### Alarm state

`gatewayOnline` is true while the newest heartbeat is no older than `GATEWAY_STALE_MS` (15 s); once
stale it stays offline until the next heartbeat, which also makes the check immune to the millisecond
counter wrapping.

| Event | Effect |
|---|---|
| `setAlarm(b, l)` | `cloudBuzzer = b`, `cloudLed = l`; mute cleared only when both are false |
| `setAlarm(b, l, muted:true)` | as above, and the mute latched in the same step |
| `setAlarm(b, l, muted:false)` | as above, and the mute cleared in the same step |
| `setBuzzer(true)` | `cloudBuzzer = true`, mute cleared |
| `setBuzzer(false)`, or the page's mute, while an alarm is active | `cloudBuzzer = false`, mute latched |
| `setBuzzer(false)` or mute with `fireStatus` `NORMAL` | `cloudBuzzer = false`, no latch; `cloudLed` is untouched, so the LED stays on |
| Heartbeat | Heartbeat timer restarted, gateway online |
| 5 s cycle, `smoke >= LOCAL_SMOKE_THRESHOLD_MV` (400 mV) | `highCount++`, `normalCount = 0`; counted whether or not the gateway is online |
| 5 s cycle, below the threshold | `normalCount++`, `highCount = 0` |
| Gateway turns stale with 3 highs counted and no local alarm | Local alarm at once, mute cleared: a new episode sounds even over a muted cloud alarm |
| Cycle with 3 highs counted while the gateway is offline | Same local alarm |
| Cycle with the local alarm and 3 normal counts | Local alarm cleared; the mute latch is left to the cloud layer, so a still-active cloud alarm stays muted |
| Invalid reading (`smokeMv < 0`) in a cycle | Counts unchanged, and it never raises or clears the local alarm; the gateway state is still updated |

Outputs: buzzer = `(cloudBuzzer || localAlarm) && !muted`; LED = `cloudLed || localAlarm`;
`fireStatus` is `LOCAL_ALARM` if a local alarm is on, else `FIRE_ALARM` if any cloud output is on, else
`NORMAL`.

**Fallback timing.** The gateway is re-checked on every safety-task wake (at least once per second), so
with three highs already counted the local buzzer sounds about **15–16 s** after the last heartbeat —
when the gateway turns stale, not at the next 5 s cycle. The ring turns yellow exactly when the gateway
goes stale with no alarm, and red when an alarm starts. The node boots with the gateway considered
online and no heartbeat, so with no gateway at all it goes offline 15 s after boot.

## HTTP API

The page and the API share port 80. Every response is `Content-Type: application/json`
(`text/html` for `/`), including errors, and every reply body is a small JSON object.

| Method and path | Request | Response |
|---|---|---|
| `GET /` | — | 200 `text/html`: the status page, polled every 2 s |
| `GET /api/status` | — | 200: `{"sampleId","smoke","buzzerStatus","ledStatus","fireStatus","muted","gatewayOnline","mqttConnected","mqttHost","ip","rssi","uptimeS"}` |
| `POST /api/mute` | `Content-Type: application/json`, any JSON body | 200 status JSON after the safety pass; cancels a running self-test; the MQTT task publishes `lab/node2/state` as soon as it is connected |
| `POST /api/test` | `Content-Type: application/json`, any JSON body | 200 status JSON, or 409 `{"error":"alarm active"}` unless `fireStatus` is `NORMAL`. Buzzer on and ring red for 2 s; not published as state |
| Wrong method on a known path | — | 405 with an `Allow` header and `{"error":"method not allowed"}` |
| Missing `Content-Type: application/json` on a POST | — | 415 `{"error":"unsupported media type"}` |
| Unknown path | — | 404 `{"error":"not found"}` |

The self-test ends after 2 s, earlier when an alarm starts, and at once when an accepted command or a
mute arrives. A rejected command changes nothing, so it cannot cancel the self-test.

## Test recipes

Run these from the repository root. The broker is TLS-only on 8883, so every `mosquitto_sub`/`pub`
takes `-p 8883 --cafile gateway/tls/ca.crt`. Replace `localhost` with the broker host and set
`BOARD_IP` to the address the board prints at boot. Run the MQTT recipes against a test broker with a
disposable `gateway` login and set `GATEWAY_MQTT_PASSWORD` locally. `-P` passes it in process
arguments; use a private Mosquitto client config instead for a real password. `smoke` needs a real
reading to exercise the fallback, so those tests need the sensor or a bench substitute — the firmware
never fakes one.

Subscribe to everything the node says:

```sh
mosquitto_sub -h localhost -p 8883 --cafile gateway/tls/ca.crt \
  -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t 'lab/node2/#' -v
```

Heartbeat simulator (5 s, the real gateway cadence):

```sh
while true; do
  mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/ca.crt \
    -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/gateway/heartbeat -m 1
  sleep 5
done
```

Set the board address once (the one the boot log prints), so no recipe below needs editing:

```sh
BOARD_IP=192.0.2.50   # the address the board prints as "wifi: connected ip=..."
```

Page timing (20 requests, all `200`, each well under 0.3 s with Wi-Fi sleep off):

```sh
for i in $(seq 20); do curl -s -o /dev/null -w '%{http_code} %{time_total}\n' "http://$BOARD_IP/api/status"; done
```

POST with the JSON content type (the page's mute button; omit `-H` to see the 415):

```sh
curl -s -X POST -H 'Content-Type: application/json' -d '{}' "http://$BOARD_IP/api/mute"
```

Commands (non-retained, so no `-r`):

```sh
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/ca.crt -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":1,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}'
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/ca.crt -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":2,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true,"muted":true}}'
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/ca.crt -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '[]'
mosquitto_pub -h localhost -p 8883 --cafile gateway/tls/ca.crt -u gateway -P "$GATEWAY_MQTT_PASSWORD" -t lab/actuator/cmd -q 1 -m '{"id":3,"method":"explode","params":{}}'
```

Expected: acks `{"id":1,"success":true,...}`, `{"id":2,"success":true,...}` (with the mute latched),
`{"id":null,"success":false,"error":"Invalid JSON request"}` and
`{"id":3,"success":false,"error":"Invalid RPC command"}`; a state message before each ack. A payload
of 512 bytes or more produces no ack at all.

TLS refusal checks (Mosquitto 2.x and OpenSSL 3, from the repository root). Use a **disposable**
loopback listener, not the running lab broker. No login or password is used in any probe, and the
scratch client config prevents a saved login, CA or client key from being loaded.

```sh
(
  set -eu
  umask 077
  scratch=$(mktemp -d)
  broker=
  trap 'if [ -n "$broker" ]; then kill "$broker" 2>/dev/null || :; wait "$broker" 2>/dev/null || :; fi; rm -rf "$scratch"' EXIT
  cp gateway/create-tls.sh "$scratch/"
  bash "$scratch/create-tls.sh"
  openssl req -x509 -newkey rsa:2048 -noenc -days 1 -subj '/CN=Unrelated Test CA' \
    -keyout "$scratch/wrong-ca.key" -out "$scratch/wrong-ca.crt"

  # A non-8883 port keeps Mosquitto 2.x from automatically enabling client TLS.
  port=18883
  printf '%s\n' "listener $port 127.0.0.1" 'allow_anonymous false' \
    "certfile $scratch/tls/broker.crt" "keyfile $scratch/tls/broker.key" \
    > "$scratch/broker.conf"
  mosquitto -c "$scratch/broker.conf" -v > "$scratch/broker.log" 2>&1 &
  broker=$!

  # Establish that the intended broker is up and the right CA and host verify.
  # Retry only startup; neither negative probe runs without this positive control.
  tries=0
  until openssl s_client -connect "127.0.0.1:$port" -CAfile "$scratch/tls/ca.crt" \
      -verify_ip 127.0.0.1 -verify_return_error -brief </dev/null > "$scratch/verified.log" 2>&1; do
    tries=$((tries + 1))
    if [ "$tries" -ge 5 ]; then
      cat "$scratch/broker.log" "$scratch/verified.log" >&2
      exit 1
    fi
    sleep 1
  done

  probe() {
    HOME="$scratch" XDG_CONFIG_HOME="$scratch" mosquitto_sub \
      -h 127.0.0.1 -p "$port" -t 'test/tls' -C 1 -W 3 -d "$@"
  }
  if probe > "$scratch/plain.log" 2>&1; then echo 'Plaintext was accepted' >&2; exit 1; fi
  if probe --cafile "$scratch/wrong-ca.crt" > "$scratch/wrong.log" 2>&1; then
    echo 'Wrong CA was accepted' >&2; exit 1
  fi
  cat "$scratch/plain.log" "$scratch/wrong.log" "$scratch/broker.log"
  grep -Fq 'sending CONNECT' "$scratch/plain.log"
  grep -Eiq 'wrong version number|packet length too long|unknown protocol' "$scratch/broker.log"
  grep -Fiq 'certificate verify failed' "$scratch/wrong.log"
  if grep -Eiq 'received CONNACK|unknown option|connection refused' "$scratch/plain.log" "$scratch/wrong.log"; then
    exit 1
  fi
  echo 'Verified TLS control passed; plaintext and wrong CA refused'
)
```

Plaintext must show a CONNECT attempt without CONNACK and the broker must log an SSL/protocol
rejection. Wrong trust must report `certificate verify failed` without CONNACK. A usage error,
timeout, or `Connection refused` alone is not a pass. The positive TLS control verifies the certificate
without MQTT authentication; use the authenticated state subscription above for a positive MQTT
check on a supervised bench. On the board, require `tls=required` at boot, at most one
`waiting for SNTP` message, and no such message after the clock syncs. Cold boot without the local
time source and confirm MQTT stays down while local safety still works; restore time and measure
recovery. The production Arduino does not enroll in ESP-NOW; follow the
[gateway pairing runbook](../../gateway/README.md#esp-now-bench-pairing-phase-15) for recovering a
split bench pair with a fresh, approved generation.

Fallback tests:

1. **Clean start, no gateway.** Boot with the heartbeat simulator stopped. The state flips
   `gatewayOnline` to false and the ring to dim yellow about 15 s after boot, with no alarm.
2. **Local alarm over a muted cloud alarm.** With the heartbeat simulator running, hold the sensor
   high through three consecutive 5 s cycles so three highs are counted, then send one `setAlarm`
   with both flags true and `"muted":true` so the buzzer never sounds (state shows `muted: true`), and
   only then stop
   the heartbeat simulator while the smoke stays high. The fallback needs those three highs already
   counted: stopping the heartbeats alone, with no high smoking, never sounds the buzzer. The buzzer
   returns as `LOCAL_ALARM` when the gateway goes stale, and the ring is red.
3. **15–16 s fallback.** With heartbeats running, hold the sensor high for three consecutive 5 s
   cycles (three `highCount` steps) and keep it high, then kill the heartbeat simulator and time from
   the last heartbeat to the buzzer: 15–16 s, not 20 s.
4. **Invalid reading.** With three highs counted and the heartbeat still running, let one 5 s cycle
   read `smoke: -1`: it must neither raise the alarm nor reset the count, and the state shows
   `smoke: -1` with an unchanged `fireStatus`. Stopping the heartbeats after that invalid cycle
   still sounds the alarm 15–16 s after the last heartbeat; only three valid normal cycles clear it.
5. **Recovery.** Three normal cycles clear the local alarm; a heartbeat restores `gatewayOnline`
   within one cycle.

## Demo-day runbook

1. Power the board and open the serial monitor: the boot log prints `broker_host` and, once Wi-Fi is
   up, `wifi: connected ip=<board-ip>`.
2. If the hotspot changed, the Wi-Fi credentials changed too — reflash with the new `secrets.h`
   (`pio run -e yolo_uno -t upload`).
3. If the laptop's address changed, update `MQTT_HOST_DEFAULT` in `secrets.h`, regenerate the server
   certificate with that IP SAN (`gateway/README.md`) and reflash; the page has no broker field, so
   nothing reachable over the hotspot can redirect the node's login.
4. Check the page: smoke in mV, gateway online, broker connected, and the ring green.
5. Start the heartbeat simulator if the gateway is not running; otherwise the node is in local mode
   and will alarm from smoke alone.
6. To force an alarm without smoke: `setAlarm` with both flags true, then the page's Mute Buzzer.
   Nothing restores the cloud outputs after a board reset except the gateway replay.

If the serial log reports `mqtt: connect ... failed`, check the CONNACK state:

| State | Meaning |
|---|---|
| `4` | Bad username or password; check the flashed `node2` credentials against the broker login. |
| `5` | Not authorized to connect; check that the username is not empty and the broker accepts the `node2` login. |

## Security notes

- The HTTP API has **no authentication**. Anyone on the hotspot can mute, run the self-test and read
  the status. Accepted for an isolated classroom demo. It cannot change the broker host or the
  credentials: those live only in the flashed `secrets.h`.
- Run it on the hotspot only, never on a shared or campus network.
- The `Content-Type: application/json` guard on every POST blocks drive-by form posts from a page a
  hotspot user opens; it is not a substitute for authentication. The page renders every value with
  `textContent`, so a hostile broker or sensor value cannot inject markup.
- The MQTT broker requires a login and only the `gateway` user can publish actuator commands and
  heartbeats. Client connections use verified TLS 1.2+ against the lab CA; plaintext on 8883 is
  refused, and the firmware has no insecure or plaintext mode. Keep the CA private key on the laptop
  and rotate the CA and server certificate together.

## Known limits

- The heartbeat is timestamped when the MQTT task reads it, so it is never delayed by the web task. A
  stalled MQTT socket can still stamp it late, which only makes the gateway look younger.
- An MQTT stall can merge intermediate state publishes: a state that changed twice between two passes
  is published once, in its latest form. The ack still follows a successful publish.
- A state publish the broker refuses is retried after 250 ms, so a half-open socket does not spin the
  MQTT task; a mute taken meanwhile still supersedes that retry.
- The ring may draw a moment after the buzzer, because the ring task runs below the safety task.
- The MQTT buffer is allocated once at boot. When `setBufferSize` fails, MQTT stays disabled for the
  whole run — no connect, no commands, no acks — while the alarm logic, the ring and the page keep
  working.
- A board reset drops the cloud outputs; recovery relies on the gateway replay of `setAlarm` with its
  `muted` flag, so a muted alarm comes back silent.
- The broker host is a build-time constant; pointing the board at a new laptop needs a reflash. The
  server certificate must list the new address as an IP SAN (or a DNS SAN for a name), so it is
  regenerated at the same time.
- TLS needs roughly 40 KB of heap during the handshake, allocated when the MQTT task connects and
  released after `stop()`. If the handshake fails for lack of memory the node logs the failure and
  keeps retrying; the alarm path is unchanged.
- The first TLS attempt waits for SNTP. On a hotspot without internet and without a local NTP server
  in `config.h`, MQTT never comes up; the local smoke rule and the page still work, and the ring shows
  the gateway offline.
- This core's mbedTLS does not check certificate validity dates (`CONFIG_MBEDTLS_HAVE_TIME_DATE` is
  off), so the firmware checks the retained peer certificate itself before sending MQTT credentials;
  an expired or not-yet-valid leaf keeps MQTT down (fail-closed) but cannot stop the local alarm. See
  [TLS and trusted time](#tls-and-trusted-time).
- SNTP is unauthenticated, so clock trust is only as good as the hotspot: a hostile NTP server can
  move the clock and weaken the expiry decision, though not the CA or host checks.
- Pin numbers, LED count, buzzer polarity and the smoke threshold are design candidates until the
  bench checks are recorded in [`../hardware_docs/`](../hardware_docs/).
