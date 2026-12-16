# fire-smoke — T10 Local LAN UI

React + Vite UI for the laptop Local IoT Gateway (`gateway/`). It shows the two YoloUNO boards, live readings, connectivity and freshness, and supports acknowledgment, buzzer mute and ESP-NOW pairing.

## What it shows

- **YoloUNO Sensor** (`node1`): Tasmota temperature (°C) and humidity (%), smoke in **mV** or `smokeFault` (`warming`, `invalid`, `saturated`), `sensorFault`, link age.
- **YoloUNO Actuator** (`node2`): `fireStatus`, buzzer, LED, board-reported `muted`, gateway heartbeat, link age. Node 2 has no smoke reading; smoke comes only from Node 1.
- Connectivity (`online`) and freshness (`stale`) per board. Both boards go stale after 15 s without a report (`STALE_AFTER_SEC` in `src/app/api.ts`). Stale readings are greyed out.
- Incident alerts derived from Node 2's physical state (buzzer, LED, `fireStatus`, or a board-reported mute). An alarm stays visible while Node 2 is online even if its last report went stale, because the buzzer may still sound; it clears when Node 2 reports a clear state or goes offline.

## Actions

- **Acknowledge** → `POST /api/ack`. The gateway records the ack; outputs are unchanged. The ack is spent when the alarm clears, so a new alarm is unacknowledged again.
- **Mute buzzer** → `POST /api/mute`. A `200` only means the gateway **queued** `setBuzzer(false)` on local MQTT. While confirming, the UI polls `/api/state` every 250 ms for up to 2 s and shows success only for a report that is (a) from Node 2 while online, (b) fresh (within its 15 s window), (c) newer than the command, and (d) has `buzzerStatus: false`. Silence, stale data or an offline board never counts; otherwise it shows “Actuator did not report a silenced buzzer”. A disconnected local broker returns `queued: false` and the UI reports that instead.

Both actions surface HTTP errors, a wrong/expired token (401), and an unreachable gateway as text on the page. Polling is serial every 2 s and single-flight, so a slow gateway never stacks requests; when a poll fails the last snapshot is cleared and the UI stops presenting old values as live. The mute confirmation loop shares that same in-flight request instead of racing it.

**Settings → ESP-NOW pairing** uses the same enrollment journal as the CLI. Set and save the gateway token first. Follow the [pairing runbook](../../gateway/README.md#esp-now-pairing) for address verification, approval, key rotation and receiver checks. An active acknowledgment is not proof of radio delivery.

## Setup

1. Start the gateway (see `gateway/README.md`), with the local broker and boards running:

   ```bash
   cd gateway
   python -m venv .venv && . .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env   # fill COREIOT_GATEWAY_TOKEN etc.
   python main.py
   ```

   The API listens on `GATEWAY_API_HOST:GATEWAY_API_PORT` (default `127.0.0.1:8000`). Pairing requires `GATEWAY_API_TOKEN` for both reads and writes. Setting it also protects Ack and Mute. If you open the UI from another port or host, add that origin to `GATEWAY_API_CORS_ORIGINS` (default `http://localhost:5173,http://127.0.0.1:5173`).

2. Run the UI:

   ```bash
   cd fe/fire-smoke-figma
   pnpm install   # or npm install
   pnpm dev       # or npm run dev, then open http://localhost:5173
   ```

3. In the app open **Settings**:
   - **API origin**: the gateway base URL, e.g. `http://127.0.0.1:8000` or the laptop's hotspot address `http://192.168.43.10:8000`.
   - **X-Gateway-Token**: only if `GATEWAY_API_TOKEN` is set on the gateway. It is kept in `localStorage` and sent as a request header; it is never compiled into the bundle.

   Origin resolution: saved settings → `VITE_GATEWAY_ORIGIN` → default `http://127.0.0.1:8000`. The token is read only from the Settings field (`localStorage`), never from a `VITE_*` variable, so it cannot leak into the built bundle.

## Verify against real hardware (T10)

1. `curl http://127.0.0.1:8000/api/state` returns both nodes; the page shows the same values within 2 s.
2. `curl http://<YOLOUNO_2_IP>/api/status` shows `buzzerStatus: true` during an alarm. Click **Mute Buzzer**; the button spins until the page shows the confirmation timestamp, then the T07 page also reports `buzzerStatus: false`.
3. Stop Mosquitto: mute returns “Command was not sent: local MQTT is disconnected”, not a success.
4. Stop the gateway: the home screen shows “Gateway Unreachable” and the browser console shows no unhandled rejections.

## Tests

```bash
pnpm test   # node --test tests/, no test-runner dependency
```

Covers the alarm/freshness derivation (`incidentAlarmActive`) and age formatting.

## Notes

- The UI loads TypeScript sources; `tests/hooks.mjs` only teaches `node --test` to load them without a bundler.
- Health, readings and device names stay public to anyone who can reach the gateway. Keep the API on loopback whenever possible.
