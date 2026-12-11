---
title: "Phase 1: Bench setup, wiring and pin mapping"
status: todo
priority: P1
effort: 2h
dependencies: []
---

# Phase 1: Bench setup, wiring and pin mapping

## Overview

Prepare the shared test bench both nodes need: a LAN MQTT broker on the laptop, a demo hotspot, the confirmed YoloUNO pin map, and safe wiring for both boards. Nothing in Phase 2 or Phase 3 can be verified on hardware without this.

## Context

- Design doc wiring and safety rules: `firealarm-docs/HK261_IoT_System_Design_and_Plan.md` sections 3.2 and 5.1.
- Unverified facts listed in design doc section 5.3. This phase resolves the pin map, LED count and buzzer polarity; SEN0570 mV values are measured in Phase 5.
- The course PlatformIO template (`nhanksd85/YoloUNO_PlatformIO`) declares 8 MB flash and borrows the M5Stack AtomS3 variant, whose pin macros (`SDA=38`, `SCL=39`, RGB on 35) do not describe the YoloUNO. No official OhStem pin table was found online, so the mapping must come from the board silkscreen, OhStem docs, or course materials. [UNVERIFIED]

## Files to Create / Modify

- Create: `gateway/mosquitto.conf`. This is the LAN broker config; the T08 gateway reuses it later.
- Modify: `hw/hardware_docs/pin_mapping/README.txt`, a header-label to GPIO table for both boards.
- Modify: `hw/hardware_docs/wiring_diagram/README.txt`, the wiring tables for both boards with the safety rules.
- Modify: `hw/hardware_docs/bill_of_materials/README.txt`, the BOM with the actual LED count and module variants received.
- Modify: `.gitignore`, adding `.pio/`, `**/secrets.h` and `*.dmp` (Tasmota config backups carry the Wi-Fi password). `hw/tasmota/dist/` is already covered by the existing `dist/` rule. This is done first, in wave 1, before any worker creates a local `secrets.h`, so Phases 2 and 3 never edit the same file. <!-- Updated: Red Team Session 1 - secrets and .dmp ignore rules, ordering -->

The repository is public on GitHub, so anything committed by mistake is published.

## Execution

The repo scaffolding package (DeepSeek, wave 1) writes `gateway/mosquitto.conf`, `.gitignore`, and the three hardware-doc templates with `TO VERIFY` markers. The human does steps 1–5 on real hardware and replaces the markers with confirmed values.

## Implementation Steps

1. Broker. Install Mosquitto (macOS: `brew install mosquitto`; Windows: the official installer). Write `gateway/mosquitto.conf` with `listener 1883 0.0.0.0` and `allow_anonymous true`, plus a comment that the config is for an isolated demo LAN only. Run `mosquitto -c gateway/mosquitto.conf -v`. Allow inbound TCP 1883 in the OS firewall.
2. Network. Use a phone hotspot for the laptop and both boards, not the school Wi-Fi (design doc 5.1).
   - The ESP32-S3 is 2.4 GHz only. Set the hotspot to 2.4 GHz; on iPhone, enable "Maximize Compatibility".
   - Confirm that a board can see the SSID, using the Tasmota Wi-Fi scan on board #1 or the firmware boot log on board #2. Seeing it from a phone is not enough. <!-- Updated: Red Team Session 1 - 2.4 GHz check -->
   - Confirm client-to-client traffic: from a second device on the hotspot, `mosquitto_sub -h <laptop-ip> -t test -v` receives `mosquitto_pub -h <laptop-ip> -t test -m hi`.
   - Record the laptop's hotspot IP. It may change after a phone reboot; board #2's broker host can then be set from its web page (Phase 4), and board #1's with `MqttHost`.
3. Pin map. Using the silkscreen, OhStem docs, or course materials, record for YoloUNO the GPIO behind each header pin used: one ADC1 pin (GPIO1–GPIO10) for SEN0570 (design expects A0 = GPIO1), a digital pin for the buzzer (design: GPIO5), a digital pin for the WS2812 data line (design: GPIO7), and the I2C header pins for board #1 (design: GPIO11/GPIO12). Reject any choice on GPIO0/3/45/46 (strapping), GPIO19/20 (USB), GPIO26–32 (flash), or GPIO35–37 (in use on octal-PSRAM modules).
4. Module facts. Count the LEDs on the WS2812 ring. Check the MKE-M03 module's silkscreen or datasheet to find whether it is active-high. Bench-test by touching SIG to 3.3 V and then to GND with the module powered.
5. Wiring, GND first. Board #1: AM2301B to 3.3 V, GND, SDA, SCL. Board #2: SEN0570 to 3.3 V (never 5 V), GND, and the ADC1 pin. MKE-M03 to 5 V, GND and the buzzer pin. Ring to 5 V, GND and the data pin. Peel the SEN0570 protective film.
6. Write the pin map, wiring tables and BOM into the three `hw/hardware_docs/*/README.txt` files.

## Todo

- [ ] Mosquitto running with `gateway/mosquitto.conf`, reachable from another hotspot client
- [ ] Laptop hotspot IP recorded
- [ ] YoloUNO header-to-GPIO map recorded, with the source (silkscreen, doc or course material)
- [ ] LED count and buzzer polarity recorded
- [ ] Both boards wired per the safety rules; SEN0570 film removed
- [ ] `.gitignore` updated

## Success Criteria

- A second hotspot client receives a test message through the laptop broker.
- `hw/hardware_docs/pin_mapping/README.txt` names every GPIO used by Phases 2–3, and each one is outside the reserved list in step 3.
- SEN0570 is on 3.3 V and an ADC1 pin; buzzer and ring are on 5 V.

## Risk Assessment

- The pin map cannot be confirmed from documents. Signal: no source names the GPIO behind a header pin. Response: proceed with the design-doc GPIO numbers. Phase 3 and Phase 2 bring-up confirm them empirically through the smoke reading on `/api/status`, the test button, and `I2CScan`. A mismatch costs one edit in `hw/firmware/include/config.h` or the Tasmota GPIO config.
- AP client isolation on the hotspot. Signal: step 2 fails while the laptop itself can publish and subscribe. Response: switch to another phone or the laptop's own hotspot.

## Security Considerations

The anonymous broker is acceptable only on the private demo hotspot. Never run `gateway/mosquitto.conf` on a shared, dorm or campus network: any client there could publish to `lab/actuator/cmd`, forge `tele/…/SENSOR` or the gateway heartbeat, or send Tasmota `cmnd/lab_node1/*` and `cmnd/tasmotas/*` commands such as `Reset 1`. The config file header must say this. Broker authentication and ACLs belong to the T08 plan. <!-- Updated: Red Team Session 1 - broker exposure documented, ACL deferred to T08 -->
