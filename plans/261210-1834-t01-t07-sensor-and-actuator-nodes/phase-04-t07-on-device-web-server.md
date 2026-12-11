---
title: "Phase 4: T07 on-device web server"
status: todo
priority: P1
effort: 3h
dependencies: [3]
---

# Phase 4: T07 on-device web server

<!-- Updated: Red Team Session 1 - JSON content-type guard, gateway vs broker status, phone-page mute timing, async-server fallback replaces FreeRTOS -->
<!-- Updated: Validation Session 1 - broker host settable from the page (NVS) -->

## Overview

Serve a minimal status page and JSON API from YoloUNO #2 on port 80. Anyone on the LAN can see smoke level, buzzer, LED, gateway and broker state; silence the buzzer at the board; and fix the broker address after a hotspot change without reflashing. The page keeps working when the gateway, the broker, or the cloud is down.

## Context

- Design doc section 4.2, "Web Server cục bộ T07" (the on-device web server).
- Arduino-ESP32 `WebServer` is synchronous and bundled with the core. It offers `on(uri, method, fn)`, `send`/`send_P`, `onNotFound` and `handleClient()`. It serves one client at a time and waits up to `HTTP_MAX_DATA_WAIT` = 5000 ms for an idle accepted socket to send its request (`libraries/WebServer/src/WebServer.h:66`, `WebServer.cpp:601`, not overridable). A browser's spare preconnect socket can therefore delay the next request.
- Mute semantics and the alarm state table are defined in Phase 3 and implemented in `alarm_logic`.

## HTTP API

POST endpoints require `Content-Type: application/json`; anything else gets 415. Browsers cannot send that header cross-origin without a CORS preflight, which this server never approves.

| Method and path | Behaviour | Response |
|---|---|---|
| `GET /` | Static HTML/CSS/JS page (about 80–100 lines). Polls `/api/status` every 2 s. Shows smoke mV, buzzer ON/OFF, alarm LED ON/OFF, `fireStatus`, muted, gateway online/offline (heartbeat), broker connected and broker host. Buttons: **Mute Buzzer**, **Test Buzzer/LED (2s)**, and a **Broker host** field with Save. | 200 `text/html` |
| `GET /api/status` | Current state | 200 JSON: `{"smoke":…,"buzzerStatus":…,"ledStatus":…,"fireStatus":"…","muted":…,"gatewayOnline":…,"mqttConnected":…,"mqttHost":"…","ip":"…","rssi":…,"uptimeS":…}` |
| `POST /api/mute` | Applies the Phase 3 mute event, applies outputs at once, publishes `lab/node2/state` immediately if connected, and cancels a running self-test | 200 status JSON |
| `POST /api/test` | Self-test: buzzer on and ring red for 2 s, then the outputs are re-rendered from `alarm_logic`. The reported state is not changed or published. Refused unless `fireStatus` is `NORMAL`. | 200 status JSON, or 409 `{"error":"alarm active"}` |
| `POST /api/config` | Body `{"mqttHost":"192.168.43.10"}`: a hostname or IPv4 of 1–63 characters from `[A-Za-z0-9.-]`. Saved to NVS key `mqtt_host`; the MQTT client disconnects and reconnects to the new host. An empty string resets to `MQTT_HOST_DEFAULT`. | 200 status JSON, or 400 `{"error":"invalid host"}` |
| wrong method on a known path | — | 405 |
| anything else | — | 404 |

## Files to Create / Modify

- Create: `hw/firmware/src/web_page.h`, the page as an `inline constexpr char[]` raw string literal in flash.
- Modify: `hw/firmware/src/main.cpp`. Add the `WebServer server(80)`, the route handlers, `server.begin()` once Wi-Fi is up, `server.handleClient()` in `loop()`, the self-test timer, and NVS host handling.
- Modify: `hw/firmware/README.md` (currently empty).
  - Wiring summary linking to `hw/hardware_docs/`.
  - Setup: copy `secrets.example.h` to `secrets.h`; build, flash and monitor commands.
  - The MQTT contract and alarm state table from Phase 3.
  - The HTTP API table.
  - The `curl` and `mosquitto_pub` test recipes, including the gateway heartbeat simulator.
  - A demo-day runbook: hotspot changed, so set the broker host from the page.

## Execution

| Steps | Who |
|---|---|
| Step 1 | Status page package (GLM, wave 1) |
| Steps 2–4 | Integration package (GLM, together with Phase 3 steps 4–5, since both edit `main.cpp`) |
| Step 5 | Firmware README package (DeepSeek) |
| Device checks under Verification | Human |

## Implementation Steps

1. Add `web_page.h`.
   - Use plain `fetch` with `Content-Type: application/json` on every POST, and DOM updates through `textContent` only. No external assets, because the hotspot may have no internet.
   - Show a "Gateway offline: local mode" banner when `gatewayOnline` is false, and a separate "board unreachable" state when the fetch itself fails.
2. Register the routes, with the content-type guard and 404/405/415 handling. Serialise status JSON with ArduinoJson into a stack buffer, without `String` concatenation. Serve the page with `send_P`.
3. Implement the self-test timer. While it runs, buzzer and ring come from the test pattern. When it ends, re-render from `alarm_logic`; the Phase 3 last-drawn tuple includes "test active", so the redraw always happens. A command or mute that arrives mid-test cancels the test.
4. Implement `/api/config`: validate the host, write it to `Preferences`, then force an MQTT reconnect. Log the board IP and broker host once at Wi-Fi connect.
5. Write `hw/firmware/README.md`.

## Verification

- `pio run -e yolo_uno` builds; `pio test -e native` still passes.
- Status timing: `for i in $(seq 20); do curl -s -o /dev/null -w '%{http_code} %{time_total}\n' http://<board-ip>/api/status; done` returns all 200, each under 0.3 s, with Wi-Fi sleep off.
- Mute: trigger an alarm with `mosquitto_pub` (Phase 3 recipe), then run `curl -X POST -H 'Content-Type: application/json' http://<board-ip>/api/mute`. The buzzer stops within 0.5 s, the ring stays red, and a state message with `buzzerStatus:false,"muted":true` follows straight away.
- Phone mute: from Chrome on a phone, open the page, leave it polling for 1 minute, then press Mute during an alarm. Time it on video; it must be under 0.5 s.
- `curl -X POST http://<board-ip>/api/mute` (no content type) returns 415. `curl -i -X GET …/api/mute` returns 405. `curl -i …/nope` returns 404.
- `/api/test` with no alarm gives a 2 s beep and red ring, then the previous ring colour, and no state message. During an alarm it returns 409.
- Config: `POST /api/config` with a bad host returns 400. With the laptop's new IP, the board reconnects within one reconnect interval, and the host survives a reboot.

## Todo

- [ ] `web_page.h` status page with mute, test and broker-host controls
- [ ] `/api/status`, `/api/mute`, `/api/test`, `/api/config` with the 404/405/415/400/409 handling
- [ ] Non-blocking self-test timer with correct restore and cancel
- [ ] `hw/firmware/README.md`, including the demo-day runbook
- [ ] `curl` timing, mute, phone-mute and config checks passed

## Success Criteria

- All verification commands pass on hardware while Wi-Fi and MQTT are connected.
- With the broker stopped, the page still loads and mute still works, with a worst case of about 2 s (one reconnect attempt).

## Risk Assessment

- An idle browser socket holds the synchronous server. Signal: phone-page mute takes more than 0.5 s while `curl` is fast. Pre-decided response: switch to an asynchronous web server library that supports core 4 (check compatibility before adopting), keeping the same routes and handlers. Do not move MQTT to a separate FreeRTOS task, because PubSubClient and NeoPixel writes are not thread-safe.
- Heap fragmentation. Signal: `ESP.getFreeHeap()` falls steadily over 30 minutes of polling. Response: confirm `send_P` and stack JSON buffers are used everywhere; remove any `String` building.
- A bad broker host saved to NVS. Signal: the board never reconnects after a config change. Response: POST an empty host to reset to the default, or erase NVS by reflashing with an erase.

## Security Considerations

The API has no authentication: any hotspot client can mute, test, or change the broker host. That is accepted for an isolated classroom demo, and the README must say so. It must never run on a shared network. The content-type guard blocks drive-by cross-site POSTs from pages a hotspot user opens. The page renders values with `textContent` only.
