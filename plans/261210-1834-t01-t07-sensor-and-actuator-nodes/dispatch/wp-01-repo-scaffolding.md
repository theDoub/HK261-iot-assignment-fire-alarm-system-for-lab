# Repo scaffolding: broker config, gitignore, hardware doc templates

Read `dispatch/00-common-rules.md` first.

**Model:** DeepSeek V4.1 Flash 1017, effort low. **Depends on:** nothing.

## Requirements

Phase 1, sections "Files to Create / Modify" and "Implementation Steps" steps 1, 3–6, in `phase-01-bench-setup-and-pin-mapping.md`. Write the files only; the physical steps belong to the human.

## You own

- `gateway/mosquitto.conf` (new)
- `.gitignore`
- `hw/hardware_docs/pin_mapping/README.txt`
- `hw/hardware_docs/wiring_diagram/README.txt`
- `hw/hardware_docs/bill_of_materials/README.txt`

## Deliverable

1. `gateway/mosquitto.conf`: `listener 1883 0.0.0.0` and `allow_anonymous true`. The header comment states:
   - how to run it: `mosquitto -c gateway/mosquitto.conf -v`;
   - that it is for an isolated demo hotspot only and must never run on a shared, dorm or campus network, because any client could then command the actuators or Tasmota (`cmnd/…`).
2. `.gitignore`: append `.pio/`, `**/secrets.h` and `*.dmp`, keeping the existing entries. `dist/` already covers `hw/tasmota/dist/`. Do this first, before the other files.
3. The three hardware-doc files, as plain-text templates filled from design doc sections 3.1 and 3.2 (`firealarm-docs/HK261_IoT_System_Design_and_Plan.md`):
   - Pin map tables for both boards, with the design-doc GPIO candidates. Every unconfirmed value carries a `TO VERIFY` marker and a "Source:" line for the human to complete.
   - The reserved-pin list from Phase 1 step 3.
   - Wiring tables with the safety rules: SEN0570 on 3.3 V and an ADC1 pin; GND first; ring brightness cap.
   - The BOM, with blanks for LED count and buzzer polarity.

## Done when

- `mosquitto -c gateway/mosquitto.conf -t` (config test), if `mosquitto` is installed, or a careful read, shows a valid config.
- `git check-ignore -v hw/firmware/include/secrets.h .pio/x backup.dmp` reports all three as ignored. `git check-ignore -v hw/test_logs/t01-mqtt-5min.txt` reports nothing.
- Each doc file names every pin used by the plan and contains no real IPs or credentials.
