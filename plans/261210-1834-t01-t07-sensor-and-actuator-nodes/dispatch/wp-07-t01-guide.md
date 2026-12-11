# T01 Tasmota node guide

Read `dispatch/00-common-rules.md` first.

**Model:** DeepSeek V4.1 Flash 1017, effort low. **Depends on:** the Tasmota build kit (`hw/tasmota/*`).

## Requirements

All of `phase-02-t01-tasmota-temperature-node.md`, plus the files under `hw/tasmota/`.

## You own

- `docs/t01-tasmota-sensor-node.md` (new; create `docs/` if missing)

## Deliverable

A step-by-step guide covering:

1. Why a custom build is needed (AHT2x is not in precompiled binaries).
2. Building with `hw/tasmota/build.sh`: the pinned tag and commit SHA, the output path, and a placeholder for the binary's SHA-256 marked `TO RECORD AFTER BUILD`.
3. Flashing over native USB, including the BOOT-button tip.
4. Wi-Fi setup via the AP portal.
5. I2C pin assignment, with a pointer to `hw/hardware_docs/pin_mapping/README.txt`.
6. `I2CScan` and `I2CDriver43`.
7. MQTT and the 5 s rule, with a pointer to `hw/tasmota/setup-commands.txt`.
8. The MQTT contract for the gateway:
   - topic `tele/lab_node1/SENSOR`; subscribe to this exact topic, not `tele/+/SENSOR`
   - `tele/lab_node1/LWT`
   - a placeholder block marked `TO CAPTURE ON HARDWARE` for the real payload
   - the parsing rule: first object containing `Temperature`
9. Verification with `mosquitto_sub` on SENSOR and LWT only, with a warning not to log or commit `STATE`, because it carries the hotspot SSID and BSSID and the repository is public.
10. Wi-Fi provisioning: prefer the serial console, with the open access point as the alternative.
11. The troubleshooting and fallback routes from the phase's risk table.
12. Security notes.

## Done when

- Every command in the guide matches `hw/tasmota/setup-commands.txt` and `build.sh`. Do not duplicate long command lists; link to the file.
- No credentials or real IPs. All relative links resolve (`ls` each target).
