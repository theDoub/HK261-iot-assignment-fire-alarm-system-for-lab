---
title: "Phase 2: T01 Tasmota temperature node"
status: todo
priority: P1
effort: 3h
dependencies: [1]
---

# Phase 2: T01 Tasmota temperature node

## Overview

Turn YoloUNO #1 into a Tasmota node that reads the AM2301B over I2C (`0x38`) and publishes temperature and humidity to the laptop broker every 5 seconds. The phase also documents the exact payload the T08 gateway must parse.

## Key Insights (verified via Tasmota docs, Context7 `/websites/tasmota_github_io`)

- The AHT2x/AM2301B driver "is not included in precompiled binaries". It must be compiled in with `#define USE_AHT2x` (I2C driver 43) in `user_config_override.h`. A stock web-installer binary will find `0x38` in `I2CScan` but will not read the sensor.
- On ESP32 any GPIO can be assigned to I2C SDA/SCL in Configure Module.
- `TelePeriod` accepts 10..3600 s, so 5 s cannot be set directly. Sending `TelePeriod` with no argument "forces publish STATE and SENSOR message", so a 5 s `RuleTimer` loop issuing bare `TelePeriod` gives the 5 s cadence.
- Telemetry goes to `tele/<Topic>/SENSOR` with a sensor object holding `Temperature` and `Humidity`, plus `"TempUnit":"C"`. The exact object key for this driver (`AHT2X`, or an address-suffixed variant) is [UNVERIFIED] and is captured in step 9.
- Tasmota publishes `tele/<Topic>/LWT` as `Online` or `Offline` (retained). The gateway can use it for board #1 connection status (T10).

## Files to Create / Modify

- Create: `hw/tasmota/user_config_override.h`, which enables `USE_AHT2x` and sets `CODE_IMAGE_STR` to `firealarm`. It holds no Wi-Fi or MQTT credentials.
- Create: `hw/tasmota/platformio_override.ini`, with `default_envs = tasmota32s3`.
- Create: `hw/tasmota/build.sh`. <!-- Updated: Red Team Session 1 - commit SHA pin and binary hash -->
  - Shallow-clones Tasmota at a pinned release tag into a directory outside the repo (default `$HOME/.cache/firealarm-tasmota`, overridable with `TASMOTA_SRC`).
  - Verifies `git rev-parse HEAD` equals the pinned commit SHA, and refuses to build otherwise. This also catches a stale cached clone.
  - Copies the two override files in and runs `pio run -e tasmota32s3`.
  - Copies `tasmota32s3.factory.bin` to `hw/tasmota/dist/` and prints its SHA-256.
- Create: `hw/tasmota/setup-commands.txt`, the console commands from step 7 with `<LAPTOP_IP>` placeholders and no secrets.
- Create: `docs/t01-tasmota-sensor-node.md`, covering the build, flashing, configuration, the captured payload contract and the verification steps.

## Execution

| Steps | Who |
|---|---|
| Steps 1–2, and the command file for step 7 | Tasmota build kit package (DeepSeek) |
| Step 10 | T01 guide package (DeepSeek). The payload block stays `TO CAPTURE ON HARDWARE` until step 9. |
| Steps 3–9 | Human, on hardware |

## Implementation Steps

1. Write `user_config_override.h` and `platformio_override.ini`. Pin the Tasmota release tag and its commit SHA in `build.sh` (the latest stable tag on implementation day). Record the tag, the SHA, and the built binary's SHA-256 in the doc.
2. Run `hw/tasmota/build.sh`. The first run downloads Tasmota's own ESP32 platform, which is large and takes several minutes. Confirm that the build log shows the `#warning` from the override file.
3. Flash `hw/tasmota/dist/tasmota32s3.factory.bin` at offset `0x0` over native USB (`esptool.py --chip esp32s3 write_flash 0x0 …`, or `pio run -t upload` inside the Tasmota tree). If the port does not appear, hold BOOT while plugging in.
4. Set Wi-Fi.
   - If the USB serial console works, use it: `Backlog SSID1 <ssid>; Password1 <password>`. This keeps the password off the air.
   - Otherwise join the board's open `tasmota-XXXXXX` access point, open `192.168.4.1`, and enter the hotspot SSID and password. Do this away from other people, because the access point is unencrypted.
   - Credentials stay on the device and are never committed. <!-- Updated: Red Team Session 1 - prefer serial provisioning -->
5. Assign I2C. Use Configuration → Configure Module and set the Phase 1 SDA GPIO (design: GPIO11) to `I2C SDA` and the SCL GPIO (design: GPIO12) to `I2C SCL`, then save. If you use the console instead, confirm the component IDs with the `GPIOs` command before running `Backlog GPIO11 <I2C SDA id>; GPIO12 <I2C SCL id>`.
6. Run `I2CScan`. Expect a device at `0x38`. If the main page shows no temperature, run `I2CDriver43 1` and confirm that the image name reads `firealarm`.
7. MQTT and cadence: `Backlog MqttHost <LAPTOP_IP>; MqttPort 1883; Topic lab_node1; TelePeriod 10`, then `Rule1 ON System#Boot DO RuleTimer1 5 ENDON ON Rules#Timer=1 DO Backlog TelePeriod; RuleTimer1 5 ENDON` and `Rule1 1`. `TelePeriod 10` is the fallback cadence if the rule is lost.
8. Check from the laptop: `mosquitto_sub -h localhost -t tele/lab_node1/SENSOR -t tele/lab_node1/LWT -v`. Expect `LWT Online` and a SENSOR message roughly every 5 s. Do not log or commit `tele/lab_node1/STATE`, because it carries the hotspot SSID and BSSID.
9. Copy one real SENSOR payload into the doc as the gateway contract. State the parsing rule for T08: subscribe to `tele/lab_node1/SENSOR` only (not `tele/+/SENSOR`, which accepts any publisher), then read `Temperature` and `Humidity` from the first object that contains `Temperature`, without hard-coding the object key. <!-- Updated: Red Team Session 1 - topic pinned, STATE excluded -->
10. Write `docs/t01-tasmota-sensor-node.md`.

## Todo

- [ ] Override files and `build.sh` committed; Tasmota tag pinned
- [ ] Custom `tasmota32s3` image built and flashed
- [ ] Wi-Fi joined via the AP portal; I2C pins assigned
- [ ] `I2CScan` finds `0x38`; main page shows temperature and humidity
- [ ] MQTT host, topic `lab_node1`, and the 5 s rule configured
- [ ] Real SENSOR payload captured in the doc
- [ ] `docs/t01-tasmota-sensor-node.md` written

## Success Criteria

- `I2CScan` reports `0x38`, and the Tasmota main page shows plausible values (room temperature 20–35 °C).
- `mosquitto_sub` shows `tele/lab_node1/SENSOR` arriving about every 5 s (never more than 10 s apart) and `tele/lab_node1/LWT` = `Online`.
- The repository contains no Wi-Fi password, MQTT credential or Tasmota config backup (`.dmp`).
- Formal 5-minute acceptance happens in Phase 5.

## Risk Assessment

- The custom build fails (toolchain download, disk space, Tasmota tag breakage). Signal: `build.sh` exits non-zero. Pre-decided response: retry on the previous stable tag. If that also fails, use TasmoCompiler (Docker, image pinned by digest) with "AHT2x" ticked. Last resort: a small Berry I2C driver for AHT20 on the stock `tasmota32s3` binary, using the documented `wire` API and `json_append`. Record which route was used.
- The board does not boot the image, possibly because of a flash or PSRAM layout mismatch on the YoloUNO module. Signal: boot loop on the USB console. Response: erase flash and reflash. If it persists, try the Tasmota web installer's stock ESP32-S3 image to isolate whether the cause is the board or the build, then build the `qio_opi` S3 variant.
- `0x38` found but no reading. Signal: `I2CScan` succeeds and the main page is empty. Response: `I2CDriver43 1`, and confirm that the running image is the custom build.
- The laptop IP changes on the hotspot. Signal: `LWT Offline` and MQTT reconnect logs. Response: update `MqttHost`.

## Security Considerations

The Tasmota web UI is open on the hotspot. That is acceptable for the demo; optionally set `WebPassword`, but keep it out of the repo. Do not commit config backups, because they contain the Wi-Fi password.
