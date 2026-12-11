# Firmware README

Read `dispatch/00-common-rules.md` first.

**Model:** DeepSeek V4.1 Flash 1017, effort low. **Depends on:** the firmware integration.

## Requirements

Phase 4: the `hw/firmware/README.md` entry in "Files to Create / Modify", in `phase-04-t07-on-device-web-server.md`.

## You own

- `hw/firmware/README.md` (currently empty)

## Deliverable

Document the firmware from the code as built, not from the plan:

1. What the node does.
2. Wiring summary, with a link to `hw/hardware_docs/`.
3. Setup: copy `include/secrets.example.h` to `include/secrets.h`; adjust `include/config.h`.
4. Commands: build, test (`pio test -e native`), flash and monitor.
5. LED ring colour meanings: red for alarm, dim green for gateway online, dim yellow for gateway offline (local mode).
6. The MQTT contract table read from the code: state, cmd, ack, status, the heartbeat topic, the non-retained and `id` rules, and the 512-byte limit. Also the gateway replay-on-`online` requirement and the alarm state table, read from `src/main.cpp`, `lib/alarm_logic` and `include/config.h`.
7. The HTTP API table, including `/api/config` and the `Content-Type: application/json` requirement (415).
8. Test recipes:
   - the heartbeat simulator loop (`while true; do mosquitto_pub -h localhost -t lab/gateway/heartbeat -m 1; sleep 5; done`);
   - `curl` timing loop, and `curl` POST with the JSON content type;
   - `mosquitto_pub` commands for `setAlarm`, `setBuzzer`, `[]` and an unknown method;
   - the fallback tests.
9. Demo-day runbook: if the hotspot changed, open the board page and set the broker host. A Wi-Fi SSID change still needs a reflash.
10. Security notes: open LAN API, anonymous broker, hotspot only.

## Done when

- Every topic, field, endpoint, status code and constant in the README matches the source. Grep each one, and list any mismatch in the report rather than guessing.
- All relative links resolve.
