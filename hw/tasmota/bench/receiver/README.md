# Bench receiver (YoloUNO #2, ESP32-S3)

Standalone PlatformIO project that proves Tasmota-to-Arduino delivery for the frozen
[v1 wire contract](../../../../plans/261214-0351-t01-tasmota-espnow-mqtt/phase-02-sensor-sampling-and-dual-publishing.md#v1-wire-contract).
It loads its installed pair from nonvolatile storage before Wi-Fi association, registers that one
encrypted ESP-NOW peer, follows the AP's channel, decodes frames and prints sanitized records. A
separate low-priority task enrolls as `node2` over verified MQTT TLS with its own bench login. It
drives no output, has no actuator or command topic and never sends sensor data.

> **Bench only.** Flashing this image on Board #2 suspends its alarm role for as long as it runs.
> Use an isolated, supervised setup, keep the working production image and its configuration backup
> private, and restore production firmware before the board returns to service.

```sh
pio run -d hw/tasmota/bench/receiver          # firmware for esp32-s3-devkitc-1 (yolo_uno env)
pio run -d hw/tasmota/bench/receiver -t upload
pio device monitor -d hw/tasmota/bench/receiver
pio test -d hw/tasmota/bench/receiver -e native   # host checks in test/
```

## Configuration

This image has **no compile-time peer MAC, PMK or LMK**. Those arrive once from the gateway and live
in NVS; a rebuild does not change or erase them.

Copy `include/secrets.example.h` to `include/secrets.h` (gitignored) and fill in the demo AP and the
dedicated bench login. The build accepts only `bench_node2` as the MQTT username and only port 8883;
there is no plaintext fallback. From `hw/tasmota/bench/receiver/`, generate the CA header from the
public lab CA:

```sh
{ printf '#pragma once\nstatic const char MQTT_CA_CERT[] = R"PEM(\n'; \
  cat ../../../../gateway/tls/ca.crt; printf ')PEM";\n'; } > include/mqtt_ca.h
```

`include/mqtt_ca.h` is gitignored. Without `secrets.h` or `mqtt_ca.h` the build still succeeds: the
radio keeps running from its installed pair, but enrollment reports `"enroll":"disabled"` and no
broker connection is attempted. Keep credentials, the CA header and the broker password private.

| Field | Meaning |
| --- | --- |
| `RX_WIFI_SSID` / `RX_WIFI_PASS` | AP the receiver associates with to follow its channel; an empty name is the AP-off case |
| `RX_MQTT_HOST` / `RX_MQTT_PORT` | local broker, TLS only, port fixed at 8883 |
| `RX_MQTT_USERNAME` / `RX_MQTT_PASSWORD` | dedicated `bench_node2` login; revoke it at cutover |
| `RX_FALLBACK_CHANNEL` | 1-13, used only while unpaired or disconnected with no installed pair |
| `RX_NTP_SERVER_1/2` | optional SNTP sources; defaults are `pool.ntp.org` and `time.google.com` |

## Trust and clock policy

Identical to the approved production Arduino policy: the generated CA is the only trust anchor,
`setCACert` plus a normal host check verifies the chain, no insecure or fingerprint mode exists, and
the handshake, socket and keep-alive bounds match (`10 s`, `1 s`, `5 s`). Before any TLS byte the
wall clock must be at least `2024-01-01T00:00:00Z`; a valid SNTP result is required, and a hotspot
without internet needs reachable numeric local NTP in both receiver slots. Give the laptop a static
or reserved hotspot IPv4 for the broker listener and certificate. After the handshake the verified
leaf must also be inside its validity window (`lib/enroll/cert_time`, the same policy as
`hw/firmware/lib/cert_time`). An untrusted clock means no MQTT and no enrollment, never a plaintext
retry; the radio and the v1 decoder keep running meanwhile.

## Enrollment

Topics are literal, never wildcards: publish `lab/pair/v1/node2/hello` and
`lab/pair/v1/node2/ack`, subscribe `lab/pair/v1/node2/config`. QoS 0, no retained messages, no
persistent session, no payload logging. Only the gateway login has the inverse grants. The bench
receiver has no actuator, command, telemetry, simulator or cloud topic.

- **Hello.** Each new MQTT session generates a fresh 32-hex-digit nonce and publishes
  `{"v":1,"mac":...,"nonce":...,"generation":N}`. `generation` is the installed active generation,
  `0` when unpaired. Hello is republished every 30 s (the contract ceiling), including while a pair
  is active, so a rotation or a lost ack can be retried with the current nonce. A hello never
  authorizes anything.
- **Stage.** A `config` with `action:"stage"` must echo the session nonce and this station's MAC and
  carry `peer`, `generation`, `channel`, `pmk` and `lmk` (each 32 lowercase hex). The receiver
  validates lengths, shapes and key independence, writes the staged record, reads it back and only
  then publishes `{"v":1,"nonce":...,"generation":N,"state":"staged"}`. It never replaces the
  running pair at stage time.
- **Activate.** A `config` with `action:"activate"` has no keys. The receiver promotes the staged
  record and publishes `state:"active"` only after verified storage writes and successful encrypted
  ESP-NOW registration for that generation. A registration failure defers the ACK and retries the
  durable generation, even after reboot. It retains the prior active record for a same-peer
  rotation, but deletes any `prev` record before activating a replacement peer. Previous records
  are never installed automatically. Only literally identical
  re-delivery is idempotent: the same generation staged again re-acks `staged`, the active
  generation staged again re-acks `active`, and an activate for the active generation re-acks
  `active`. A different payload for an installed generation is rejected as `conflict`; a generation
  older than the active or staged one is rejected as `older`; another nonce or MAC is rejected
  outright. No `pmk`/`lmk` ever appears in hello, ack or a log.
- **Ordering.** `lib/enroll` makes every accept/reject decision; the MQTT task only writes NVS and
  publishes the ack. Neither a broker loss nor a rejected update touches the installed pair.

## Nonvolatile records

Three CRC-checked blobs in the `pair` NVS namespace: `active`, `staged` and `prev`. A record holds
the generation, peer MAC, both keys and the AP channel (53 bytes). A key-free `installed` marker
distinguishes missing active data after pairing from a first boot. Loading precedes Wi-Fi
association, so a valid active pair can run without an AP, broker, DNS or gateway.

- Corrupt active data, or missing active data when `installed` or a legacy `prev` exists, reports
  `storageFault`. The radio and enrollment stay off; neither `prev` nor `staged` substitutes for
  active. Only empty or never-activated storage reports `unpaired`.
- An interrupted staging write does not touch valid active data. A valid newer stage survives
  reboot and can be retried against a fresh hello; a stage at or below the active generation is
  ignored. An uncertain activation withholds the ACK; reboot to reconcile durable active state.
- `WiFi.persistent(false)` keeps the SDK from storing a second copy of AP credentials. NVS is not a
  secure vault; physical flash access or a backup may expose keys, including logically erased data.

## Cold boot, approval, rotation and recovery

1. **Approve once.** On the laptop, start the TLS broker and gateway, create the `bench_node2`
   login and its ACL, then run `python pairing.py status` from `gateway/` and
   `approve --channel N` for the two stations. The gateway issues the first generation; the receiver
   stages, acks, activates and acks active. No MAC or key is typed on the board.
2. **Cold boot offline.** Remove the AP and stop the broker, reboot the board. The pair loads before
   association, the encrypted radio starts, and frames are decoded and logged. MQTT reconnects only
   when the AP and broker return.
3. **Rotate.** Run `python pairing.py rotate --channel N` and approve it; the gateway issues the next
   generation to both roles. The receiver stages the new record without disturbing the running pair,
   acks staged, then promotes and re-registers the peer before acking active.
   An interrupted stage or activation is retried by re-sending the same generation against the
   current hello. Do not treat a split pair as healthy or fall back to old radio keys.
4. **Recover under supervision.** With an intact journal retry the approved generation first. If
   recovery requires changing peer or keys, verify both stations and approve a fresh generation with
   `rotate --channel N`. Never restore `prev`, a stale flash backup or a revoked key. For journal
   loss, a stranded stage, or persistent storage failure, follow the
   [gateway recovery runbook](../../../../gateway/README.md#esp-now-bench-pairing-phase-15).
5. **Unpair / revoke.** At cutover revoke the `bench_node2` login and erase the pair with
   `pio run -d hw/tasmota/bench/receiver -t erase` (destroys the whole flash, including NVS). The
   board then boots `"pair":"unpaired"`, radio `unconfigured`, and only the enrollment path runs.
   Re-flashing alone does not clear the pair.

## Behaviour

- Registration is one unicast peer with `encrypt = true`, its `lmk` and `channel = 0`, so the peer
  follows the station channel and an AP channel change needs no re-add. A lost registration (radio
  restart) or an activated rotation is rebuilt with backoff from the installed record; no frame is
  accepted until that encrypted peer is registered.
- A frame is accepted only when it is unicast to this station's MAC and comes from the installed
  peer; broadcast and multicast destinations are dropped.
- Link phases: `dwell` listens on the pair's channel (or `RX_FALLBACK_CHANNEL` when unpaired) for 3 s
  after a disconnect, `scanning` is one bounded association attempt (5 s, doubling to 30 s on
  failure), `up` means associated and the AP owns the channel. The channel is forced only in `dwell`,
  its result is checked (`channelFails`), and while associated or scanning nothing here touches it.
- The radio callback queues frames with their own arrival time. Rotation discards queued and
  in-flight old callbacks and resets sequence, boot, arrival and AHT history. Re-registering the
  same generation does not reset that history. A full ring drops the newest frame.
- AHT is unavailable at a sender-relative age of 30 s or more, even across rollover; a valid smoke
  reading remains usable. The sender's numeric smoke range is 1-3099 mV; zero and saturation are
  represented by faults, not numeric readings.

## Records

Matching is by `(boot, seq)` against `tele/lab_node1/SENSOR`; `at` and `gapMs` are the receiver's own
clock, `at` being that frame's arrival. `smokeFault` marks an unusable sensor on a working link. A
missing peer never appears as an rx line: `peer` turns `missing` when the last accepted frame is
5000 ms old and returns to `ok` on the next accepted frame, including one that carries `smokeFault`.

```
{"ev":"boot","at":3,"fw":"bench-receiver","pair":"paired","gen":3,"enroll":"ready","fallbackCh":6}
{"ev":"pair","at":2100,"state":"hello","gen":3}
{"ev":"pair","at":8400,"state":"staged","gen":4}
{"ev":"pair","at":9100,"state":"active","gen":4}
{"ev":"pair","at":12000,"state":"reject","gen":3,"why":"older"}
{"ev":"rx","at":1234,"boot":"7ab032cf","seq":42,"ms":42000,"gapMs":1000,"smoke":420,"ahtMs":40000,"ahtNew":true,"temperature":31.50,"humidity":55.00}
{"ev":"rx","at":2234,"boot":"7ab032cf","seq":43,"ms":43000,"gapMs":1000,"smokeFault":"invalid"}
{"ev":"reject","at":3234,"why":"outOfOrder","len":98}
{"ev":"stats","at":60000,"ch":6,"wifi":"up","radio":"up","peer":"ok","peerAgeMs":1200,"n":{"accepted":57,"boots":1,"ahtUpdates":3,"empty":0,...}}
{"ev":"link","at":9000,"state":"scanning","ch":6,"attempts":2}
{"ev":"radioStats","at":60000,"starts":1,"fails":0,"attempts":2,"associations":1,"channelFails":0}
{"ev":"radio","at":12,"state":"up"}
```

`ahtNew` is `false` when `ahtMs` repeats, so a repeated timestamp is never counted as a new
measurement. `ch` is the measured channel, `null` when the radio cannot report one. Reject reasons:
`empty`, `oversize`, `malformed`, `version`, `boot`, `number`, `channel`, `peer` (unexpected source,
non-unicast destination, or a frame before the encrypted peer existed), `duplicate`, `outOfOrder`,
`staleBoot`, `queueFull`. `seq` ordering is modular, so frames straddling the
`0xFFFFFFFF -> 0` wrap are accepted while a late pre-wrap frame is rejected. Pair rejects add
`nonce`, `mac`, `action`, `generation`, `key`, `conflict`, `older`, `missingStage`, `storage` and
`connectFailed`/`subscribeFailed` states, never payloads or keys. `storageFault` includes a sanitized
`op` (`open`, `read`, `write`, `erase`, `readback`) and NVS slot, not the record or its data.

## Offline capture comparison

`tools/compare_rx_mqtt.py` matches sanitized `rx` records against `tele/lab_node1/SENSOR` payloads
by `(boot, seq)`. It reads files only: no broker, no network, nothing is published. Keep captures
sanitized and outside the checkout.

```sh
python3 tools/compare_rx_mqtt.py --rx receiver.log --mqtt sensor.ndjson [--decimals 1]
python3 tools/compare_rx_mqtt.py --self-test   # built-in deterministic vectors
```

- `receiver.log` is the receiver's own stdout; only `{"ev":"rx",...}` lines with sender `ms` are
  compared. Other events and older log lines without `ms` are counted as ignored.
- `sensor.ndjson` is one `SENSOR` payload per line, for example
  `mosquitto_sub -t tele/lab_node1/SENSOR > sensor.ndjson` without `-v`. The nested `Fire` object
  supplies `v`, `boot`, `seq`, `ms`, `smoke` or `smokeFault` and `ahtMs`; the driver object supplies
  `Temperature`/`Humidity`. The cached `Global` object is never used.
- `match`: smoke equal, or the same `smokeFault`; `ahtMs` equal when either side carries it;
  `Temperature`/`Humidity` within half a display step, where `--decimals` is the MQTT precision
  (default one decimal, so 0.05). Smoke is compared exactly and never with a tolerance.
- `mismatch` means the matched snapshot time or channel differs. `missing_rx` means MQTT has a
  snapshot the receiver did not log. `peer_only` is expected between the five-second publications.
- `missing_mqtt_gaps` counts same-boot sender-time gaps over 7 s, including at receiver capture
  boundaries. It does not invent the exact dropped snapshot keys or identify the cause of a gap.
  Align the capture windows. Any gap, mismatch or missing receiver publication exits 1. No samples
  on either input (including an entirely MQTT-down capture) exits 2 instead of passing.

Running it on a real capture pair is an operator gate, before and after a broker outage. Acceptance
needs three distinct AHT conversions across three healthy five-second publications on both sides;
during the outage only new conversions on the peer (`ahtNew`) count.

## Host-testable core (`lib/enroll`, `lib/v1frame`)

- `enroll::parseConfig` validates one config message; `enroll::decide` applies nonce/MAC binding,
  idempotent re-delivery, conflict, replay/older-generation and missing-stage rules.
- `enroll::encodeRecord`/`decodeRecord` cover the CRC-checked NVS blobs; `resolveStored` loads only
  the valid active pair and a newer stage, never the previous pair. `persistActivation` drops the
  previous backup on peer replacement before installing the new active record.
- `enroll::formatHello`/`formatAck` build the wire lines; ack never includes key material.
- `rx::parseFrameV1(const char* data, size_t len, rx::Frame&)` returns `rx::Reject` and strips expired
  AHT values. `rx::PeerSession::accept(const Frame&, uint32_t arrivalMs, bool* ahtNew)` applies
  duplicate, wrap-safe ordering, stale-boot and AHT deduplication rules and holds `RxCounters`.
- `rx::PeerSession::peerLive(nowMs)` / `peerAgeMs(nowMs)` decide contact against `kPeerTimeoutMs`.
- `rx::formatRxRecord` / `rx::formatStatsRecord` build the lines above and fail instead of
  truncating.
- `test/test_enrollment` covers storage failure and reboot, replay, duplicate activation, and
  radio replacement and the receive fence.
- `test/test_v1frame` checks size, malformed input, faults and ordering. The native build extracts
  `fire-snapshot.h` from the Tasmota patch and encodes real sender bytes to check ADC fault/range
  and AHT expiry against the decoder.
- `tools/compare_rx_mqtt.py` is the offline `(boot, seq)` comparison described above.

## Open physical evidence

Host tests and builds are not hardware results. Still required on the bench: pair from empty NVS
with the gateway and verify hello/stage/active; reboot with AP and broker absent and confirm the
encrypted radio and the 57-frames-per-60-seconds rate; reject a wrong login and a wrong CA; corrupt
or replay a config and confirm the good record survives; interrupt staging and activation, reboot
gateway and board, retry and verify recovery; rotate one board's keys without rebuilding the
surviving board and reject the retired peer after reboot; then revoke `bench_node2` at cutover.
Measure first valid frame and longest gap during broker loss, AP loss, cold boot, and verified TLS
recovery, including with no local time source, per the
[Phase 1 timing gate](../../../../plans/261214-0351-t01-tasmota-espnow-mqtt/phase-01-start.md#exit-gate).
Keep smoke on #2 if any step fails.

## SDK notes

- This core exposes no `esp_now_set_peer_key`: the key goes into `esp_now_peer_info_t.lmk` with
  `encrypt = true` at `esp_now_add_peer` time, after `esp_now_set_pmk`.
- The receive callback is `void(*)(const esp_now_recv_info_t*, const uint8_t*, int)`, not the
  Arduino core 2.x `(const uint8_t* mac, const uint8_t* data, int len)`; `src_addr` and `des_addr`
  come from that struct.
- `ESP_NOW_MAX_DATA_LEN` is 250; a longer frame is rejected as `oversize`.
- Station power save is disabled (`WIFI_PS_NONE`); a sleeping station misses peer frames.
- The MQTT client runs in its own task on core 0, so a slow TLS handshake never delays the radio
  callback or frame decoding on the loop task.
