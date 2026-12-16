# Debug: Node 1 (Tasmota) stale on the dashboard and dropping off the broker

Date: 2026-12-16, 10:26–11:18 (Asia/Saigon). Board `lab_node1`, MAC `a4cb8feb2afc`, IP `10.0.45.54`,
firmware `16.0.0(firealarm)` built 2026-12-16T10:34:00. Network SSID "The Little Bean", channel 6, RSSI −50 dBm.

## Outcome

Two separate faults overlap.

1. **Stale (root cause, confirmed).** The stored `Rule1` is truncated, so the 5 s publish loop never runs.
   Telemetry falls back to `TelePeriod 10`, which stretches to 13–17 s in practice. Gateway
   (`SMOKE_STALE_SEC = 15`, `gateway/state.py:14`) and dashboard (`STALE_AFTER_SEC = 15`,
   `fe/fire-smoke-figma/src/app/api.ts:49`) both expect 5 s, so one late frame marks the node stale.
2. **Disconnects.** One reboot was a power cut, one was most likely the 11:01 firmware flash, and one was a link
   loss that took 3 min 17 s to recover. Recovery is slow because of the firmware's own Wi-Fi and TLS timeouts.

## Evidence

### Stale

- Live `Rule1`: `"Length":65`, `"Rules":"ON System#Boot DO RuleTimer1 5 ENDON ON Rules#Timer=1 DO Backlog "`.
  The tail `TelePeriod; RuleTimer1 5 ENDON` is missing, so the timer fires once after boot and never re-arms.
  The documented rule (`docs/03-setup-guide.md:120`) is complete; the text was lost when it was entered.
- Mosquitto log: 205 of 235 SENSOR intervals are exactly 10 s before 11:01. After 11:02 they become 13–17 s
  (11:17:06 → :22 → :38 → :55).
- Why 10 s grows: Tasmota drops seconds it missed (`SetNextTimeInterval`, `support.ino:2402`), and
  `TelePeriod` counts only the seconds that ran (`support_tasmota.ino:1229`). Each MQTT publish now blocks the
  loop for about 2 s (STATE and SENSOR arrive 2 s apart, and `LoadAvg` jumps from 35–60 to about 630 right after
  each telemetry burst).

### Disconnects

| Time | Broker log | Cause |
|---|---|---|
| 11:01:25 | `connection closed by client`, back 11:02:24 with INFO1–3 (= reboot) | Clean close then reboot, which fits an OTA flash of the 10:34 build. **Needs confirmation.** |
| 11:05:38 → 11:08:55 | `exceeded timeout` at 11:06:23; TLS attempts at 11:07:15 and 11:08:43 closed by the node after 3 s (`Protocol error`, `unexpected eof`) | Link loss, then slow recovery (see below) |
| 11:10:30 → 11:11:34 | `exceeded timeout`, back with INFO1–3 | `RestartReason: "Vbat power on reset"`: the board lost power (cable, supply or hub), not a crash |

Why recovery is slow (from the firmware code):

- `firealarm-node.patch` turns Wi-Fi auto-reconnect off (`support_wifi.ino`, `WiFi.setAutoReconnect(false)`).
  It retries only from `WifiCheckIp`, which runs every `WIFI_CHECK_SEC = 20` s. `FireNode::poll` aborts any
  attempt that has not associated within 4 s (`esp_wifi_disconnect()` when `fireScanning`).
  That trade-off exists to leave airtime for ESP-NOW, but this board is unpaired: the gateway journal
  holds generation 0 for `a4cb8feb2afc`, and the active pair names another node1 MAC, `a4cb8ff1f640`.
- `mqtt-tls.patch` (`configureLabBroker`) sets `_loopTimeout = 600` ms, which applies to each
  `_run_until` step of the handshake (`_wait_for_handshake`), and sets the TCP connect timeout to 300 ms.
  Upstream values are 10 s. On this link (ping to the node 12–168 ms, avg 84 ms; router 6 ms), the
  ECDHE handshake does not fit, so the node abandons it. The broker logged this at 11:07:18 and 11:08:46.
- The node's high RTT against a 6 ms router suggests Wi-Fi modem sleep (`Sleep 50` dynamic,
  `SetOption127 OFF`). This is a hypothesis; it has not been tested.

## Ruled out

- RF signal: RSSI −49 to −53 dBm, LinkCount 1 in the current boot.
- ESP-NOW airtime or channel forcing: the board is unpaired, so `poll()` never starts ESP-NOW.
- Heap: 197–203 KB free.
- Gateway or broker restarts: both processes have been up since 10:23.

## Recommended fixes

1. Immediate, on the device: re-enter `Rule1` as one console line (never inside a `Backlog`), then check that
   `Rule1` reports `Length` 95. Better: publish SENSOR every 5 s from `xdrv_98` so there is no fragile manual rule.
2. Firmware: raise the TLS timeouts (`_loopTimeout` about 5000 ms, connect timeout about 3000 ms). Bypass the 4 s
   abort and the 20 s gating while `journal.active.generation == 0`, or relax them generally.
3. Power: use a solid USB cable and supply for Node 1.
4. Test: `SetOption127 1` (no Wi-Fi sleep) and compare ping RTT and the STATE→SENSOR spacing.

## Unresolved questions

- Was the 11:01 reboot an OTA flash of the 10:34 build?
- Was a Tasmota web page open after 11:02? The web server runs in the main loop and would add to the blocking.
- How was `Rule1` entered (web console, a `Backlog`, or a script)? The answer shows where the text was cut.
