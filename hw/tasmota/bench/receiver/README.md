# Bench receiver (YoloUNO #2, ESP32-S3)

Standalone PlatformIO project that proves Tasmota-to-Arduino delivery for the frozen
[v1 wire contract](../../../../plans/261214-0351-t01-tasmota-espnow-mqtt/phase-02-sensor-sampling-and-dual-publishing.md#v1-wire-contract).
It registers one encrypted ESP-NOW peer, follows the AP's channel, decodes frames and prints
sanitized records. It drives no output, speaks no MQTT and never sends anything.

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

Copy `include/secrets.example.h` to `include/secrets.h` (gitignored) and fill it from the bench
record. The lengths are enforced at compile time: a short or long MAC or key list stops the build
with `RX_PMK must list exactly 16 bytes` or the matching message, so a zero-padded value cannot be
registered. Placeholders are all zero, so the radio stays `unconfigured` at runtime and there is no
plaintext or broadcast fallback; `rx::keysUsable` rejects a non-unicast or all-zero MAC and
all-zero or identical keys. A private include path may hold `secrets.h` instead of this directory.

| Field | Meaning |
| --- | --- |
| `RX_PEER_MAC` | sender station MAC, exactly 6 bytes, the only accepted source |
| `RX_PMK` | 16-byte primary master key, same on both endpoints |
| `RX_LMK` | 16-byte pair local master key, same on both endpoints, different from the PMK |
| `RX_FALLBACK_CHANNEL` | 1-13, the fixed demo AP channel both boards start on |
| `RX_WIFI_SSID` / `RX_WIFI_PASS` | AP the receiver associates with; empty name keeps the fallback channel |

## Behaviour

- Registration is one unicast peer with `encrypt = true`, its `lmk` and `channel = 0`, so the peer
  follows the station channel and an AP channel change needs no re-add. A lost registration (radio
  restart) is rebuilt with backoff and the same keys; no frame is accepted until that encrypted peer
  is registered.
- A frame is accepted only when it is unicast to this station's MAC and comes from `RX_PEER_MAC`;
  broadcast and multicast destinations are dropped.
- Link phases: `dwell` listens on `RX_FALLBACK_CHANNEL` for 3 s after a disconnect, `scanning` is one
  bounded association attempt (5 s, doubling to 30 s on failure), `up` means associated and the AP
  owns the channel. The channel is forced only in `dwell`, its result is checked
  (`channelFails`), and while associated or scanning nothing here touches it.
- The radio callback filters and copies one frame into a 4-slot ring with that frame's own arrival
  time; decoding, ordering and printing happen in `loop()`. A full ring drops the newest frame.

## Records

Matching is by `(boot, seq)` against `tele/lab_node1/SENSOR`; `at` and `gapMs` are the receiver's own
clock, `at` being that frame's arrival. `smokeFault` marks an unusable sensor on a working link. A
missing peer never appears as an rx line: `peer` turns `missing` when the last accepted frame is
5000 ms old and returns to `ok` on the next accepted frame, including one that carries `smokeFault`.

```
{"ev":"rx","at":1234,"boot":"7ab032cf","seq":42,"gapMs":1000,"smoke":420,"ahtMs":40000,"ahtNew":true,"temperature":31.50,"humidity":55.00}
{"ev":"rx","at":2234,"boot":"7ab032cf","seq":43,"gapMs":1000,"smokeFault":"invalid"}
{"ev":"reject","at":3234,"why":"outOfOrder","len":98}
{"ev":"stats","at":60000,"ch":6,"wifi":"up","radio":"up","peer":"ok","peerAgeMs":1200,"n":{"accepted":57,"boots":1,"ahtUpdates":3,"empty":0,...}}
{"ev":"link","at":9000,"state":"scanning","ch":6,"attempts":2}
{"ev":"radioStats","at":60000,"starts":1,"fails":0,"attempts":2,"associations":1,"channelFails":0}
{"ev":"radio","at":12,"state":"up"}
{"ev":"boot","at":3,"fw":"bench-receiver","config":"ok","fallbackCh":6}
```

`ahtNew` is `false` when `ahtMs` repeats, so a repeated timestamp is never counted as a new
measurement. `ch` is the measured channel, `null` when the radio cannot report one. Reject reasons:
`empty`, `oversize`, `malformed`, `version`, `boot`, `number`, `channel`, `peer` (unexpected source,
non-unicast destination, or a frame before the encrypted peer existed), `duplicate`, `outOfOrder`,
`staleBoot`, `queueFull`. `seq` ordering is modular, so frames straddling the `0xFFFFFFFF -> 0` wrap
are accepted while a late pre-wrap frame is rejected.

## Host-testable core (`lib/v1frame`)

- `rx::parseFrameV1(const char* data, size_t len, rx::Frame&)` returns `rx::Reject`; no Arduino calls.
- `rx::PeerSession::accept(const Frame&, uint32_t arrivalMs, bool* ahtNew)` applies duplicate,
  wrap-safe ordering, stale-boot and AHT freshness rules and holds `RxCounters`.
- `rx::PeerSession::peerLive(nowMs)` / `peerAgeMs(nowMs)` decide contact against `kPeerTimeoutMs`.
- `rx::keysUsable(...)` is the fail-closed configuration check.
- `rx::formatRxRecord` / `rx::formatStatsRecord` build the lines above and fail instead of truncating.

## SDK notes

- This core exposes no `esp_now_set_peer_key`: the key goes into `esp_now_peer_info_t.lmk` with
  `encrypt = true` at `esp_now_add_peer` time, after `esp_now_set_pmk`.
- The receive callback is `void(*)(const esp_now_recv_info_t*, const uint8_t*, int)`, not the
  Arduino core 2.x `(const uint8_t* mac, const uint8_t* data, int len)`; `src_addr` and `des_addr`
  come from that struct.
- `ESP_NOW_MAX_DATA_LEN` is 250; a longer frame is rejected as `oversize`.
- Station power save is disabled (`WIFI_PS_NONE`); a sleeping station misses peer frames.
