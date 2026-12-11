# On-device status page (HTML in flash)

Read `dispatch/00-common-rules.md` first.

**Model:** GLM-5.4, effort high. **Depends on:** nothing.

## Requirements

Phase 4: "HTTP API" table and step 1, in `phase-04-t07-on-device-web-server.md`.

## You own

- `hw/firmware/src/web_page.h` (new)

## Deliverable

A single header (`#pragma once`) defining `inline constexpr char WEB_PAGE_HTML[] = R"html(...)html";`, a C++17 raw string holding one self-contained HTML document (about 60–100 lines), with no external CSS, JS or fonts.

- On load, and every 2 s after, it fetches `GET /api/status`. Expected JSON: `{"smoke":int,"buzzerStatus":bool,"ledStatus":bool,"fireStatus":"NORMAL|FIRE_ALARM|LOCAL_ALARM","muted":bool,"gatewayOnline":bool,"mqttConnected":bool,"mqttHost":string,"ip":string,"rssi":int,"uptimeS":int}`.
- It shows:
  - smoke in mV;
  - buzzer ON/OFF, alarm LED ON/OFF, and muted;
  - `fireStatus`, styled red for either alarm;
  - gateway online/offline and broker connected/disconnected, as two separate indicators;
  - broker host, IP, RSSI and uptime.
- A prominent "Gateway offline: local mode" banner appears when `gatewayOnline` is false. A "board unreachable" state appears when the fetch itself fails.
- Every POST sends `Content-Type: application/json` (the server returns 415 otherwise).
  - **Mute Buzzer** sends `POST /api/mute` with body `{}`.
  - **Test Buzzer/LED (2s)** sends `POST /api/test` with body `{}`. A 409 shows "alarm active, test refused".
  - A **Broker host** text field with **Save** sends `POST /api/config` with `{"mqttHost":"<value>"}`. A 400 shows "invalid host". The field is pre-filled from `mqttHost` and not overwritten while the user is typing.
  - Buttons are disabled while a request is in flight.
- Text is set with `textContent` only, never `innerHTML`. Mobile-friendly layout, readable on a phone.
- The raw-string delimiter must not occur in the content.

## Done when

- The header compiles. Include it from a scratch `.cpp` under your scratch directory, or compile with `g++ -std=c++17 -fsyntax-only` against a tiny driver; do not edit files you do not own.
- Extract the HTML to a temp file and open it with a local static mock of `/api/status` (for example `python3 -m http.server` serving a temp folder with a fake `api/status` file), then confirm the page renders and polls. Stop the server afterwards.
