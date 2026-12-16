# Local Web Dashboard (`fe/fire-smoke-figma/`)

React + Vite web dashboard for the Lab Fire Alarm System's local gateway ([gateway/](../../gateway/README.md)). It displays live sensor telemetry, actuator state, device connectivity/freshness, and provides controls for alarm acknowledgment, buzzer muting, alarm dismissal, and ESP-NOW pairing.

---

## Features

- **Node 1 (Sensor):** Temperature (°C), humidity (%), smoke reading (mV) or fault status (`warming`, `invalid`, `saturated`), `sensorFault`, online status, and last-seen age.
- **Node 2 (Actuator):** `fireStatus` (`NORMAL`, `FIRE_ALARM`, `LOCAL_ALARM`), buzzer and LED outputs, mute state, gateway heartbeat liveness, online status, and last-seen age.
- **Freshness tracking:** Both nodes are marked stale after 15 s without a report (`STALE_AFTER_SEC` in `src/app/api.ts`), and stale values are visually muted. Polling runs serially every 2 s (single-flight); if the gateway becomes unreachable, old readings are cleared instead of shown as live.
- **Acknowledge (`POST /api/ack`):** Records operator acknowledgment on the gateway without changing physical outputs. Resets when the alarm clears.
- **Mute Buzzer (`POST /api/mute`):** Queues `setBuzzer(false)` to Node 2 and confirms by polling `/api/state` every 250 ms (up to 2 s) until Node 2 returns a fresh online report with `buzzerStatus: false`.
- **Dismiss Alarm (`POST /api/dismiss`):** Resets the alarm to NORMAL and re-arms detection. Enabled while Node 2 reports a physical alarm and is online, even after the alarm was acknowledged or muted. Like mute, a `200` only means the gateway **queued** `dismissAlarm`; the UI polls every 250 ms for up to 2 s and confirms only on a fresh, online Node 2 report newer than the command with no physical alarm (normal `fireStatus`, buzzer and LED off, not muted), otherwise it shows “Actuator did not report a cleared alarm”. If smoke or heat is still present, the alarm starts again after three new readings.
- **ESP-NOW Pairing (`Settings → ESP-NOW pairing`):** Reviews station MACs, approves initial pairing, rotates keys, and confirms delivery using the gateway's pairing API (requires `GATEWAY_API_TOKEN`).

All three actions surface HTTP errors, a wrong/expired token (401), and an unreachable gateway as text on the page, and each button is disabled while any of them is pending. The mute and dismiss confirmation loops share that same in-flight request instead of racing it.

---

## Setup & Usage

### 1. Start the Local Gateway

Run `./deploy.sh gateway` from the repository root (which starts Mosquitto, the gateway, and this dashboard automatically), or start the gateway manually in `gateway/`:

```bash
cd gateway
source .venv/bin/activate
python main.py
```

By default, the gateway API listens on `http://127.0.0.1:8000` and allows CORS from `http://localhost:5173` and `http://127.0.0.1:5173`.

### 2. Install & Run the Dashboard

```bash
cd fe/fire-smoke-figma
npm install        # or: pnpm install
npm run dev        # or: pnpm dev
```

Open `http://localhost:5173`.

### 3. Configure Settings

Open **Settings** in the web UI:
- **API origin:** Gateway base URL (default `http://127.0.0.1:8000`). Resolution order: saved setting (`localStorage`) → `VITE_GATEWAY_ORIGIN` → `http://127.0.0.1:8000`.
- **X-Gateway-Token:** Required for ESP-NOW pairing, and required for Ack/Mute whenever `GATEWAY_API_TOKEN` is configured on the gateway. Stored only in `localStorage` (never bundled via `VITE_*`).

> Keep the gateway HTTP API bound to loopback (`127.0.0.1`) unless LAN access is explicitly needed. If exposing on an isolated hotspot, set a strong `GATEWAY_API_TOKEN` and add the browser origin to `GATEWAY_API_CORS_ORIGINS`.

---

## Build & Tests

```bash
cd fe/fire-smoke-figma

# Run unit tests (Node built-in test runner)
npm test

# Production build
npm run build
```

Tests under `tests/` (`session.test.ts`, `pairing.test.ts`) verify incident alarm derivation, freshness/age formatting, and pairing session state without a browser.
