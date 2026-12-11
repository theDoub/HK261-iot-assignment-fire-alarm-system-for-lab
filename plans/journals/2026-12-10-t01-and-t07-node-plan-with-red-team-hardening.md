---
title: T01 and T07 node plan with red-team hardening
date: 2026-12-10
summary: Planned the Tasmota temperature node and Arduino smoke/actuator node; red team forced a heartbeat-driven fallback and a layered alarm state table
---

# T01 and T07 node plan with red-team hardening

## What happened
Planned T01 (YoloUNO #1: Tasmota + AM2301B over I2C) and T07 (YoloUNO #2: Arduino firmware with SEN0570, MKE-M03, WS2812, MQTT, local fallback and an on-device web server). The plan is at `plans/261210-1834-t01-t07-sensor-and-actuator-nodes/`: 5 phases, plus 9 OMP work-package specs under `dispatch/`.

Research facts that changed the design doc's assumptions:
- Tasmota's AHT2x driver is not in the precompiled binaries, so a custom `tasmota32s3` build with `USE_AHT2x` is required. The doc's `tasmota32s3-sensors.bin` was not relied on.
- PlatformIO has no `yolo_uno` board. The course template borrows the M5Stack AtomS3 variant with an 8 MB layout. The plan uses `esp32-s3-devkitc-1` and raw GPIO numbers.
- The installed toolchain is espressif32 9.0.0 / Arduino-ESP32 core 4.0.0 (ESP-IDF 6.1). Wi-Fi defaults to modem sleep.
- No public YoloUNO pin table was found, so the pin map stays a hardware verification step.

## Red team
Three reviewers raised 27 raw findings, deduplicated to 15 (3 Critical). The critical ones all came from the alarm state machine:
- A mute latch with no episode boundary silences the next local alarm.
- The fallback keyed on the broker TCP link instead of the gateway, so a dead `gateway.py` or CoreIOT outage gave no alarm anywhere.
- CoreIOT's one-shot `setAlarm` RPCs plus PubSubClient's clean session mean a reset or lost Cleared is never recovered.

Fixes:
- A gateway heartbeat (`lab/gateway/heartbeat`, stale after 15 s).
- A layered state table: cloud outputs, local alarm, and a mute latch scoped to the episode.
- A T08 replay-on-`online` contract.
- Shorter socket and keep-alive timeouts, Wi-Fi sleep off, and a revision counter instead of a shared changed-flag.
- Evidence as `.txt`, because `*.log` is gitignored. Tasmota pinned to a commit SHA.

## Decisions (user)
- Board #2's broker host is settable from its web page and stored in NVS.
- A local alarm re-sounds even after a cloud mute.
- The idle ring is dim green with the gateway online, dim yellow when offline.
- OMP may use any provider route. GLM-5.4 runs via `llmshit-responses/glm/glm-5.4`; DeepSeek V4.1 Flash 1017 via `sail/`.

## Next steps
- Dispatch wave 1 (scaffolding, Tasmota build kit, firmware skeleton, status page).
- Hardware bring-up and pin confirmation by the team.
- T08 must implement the heartbeat and replay contract; T12 must adopt the measured smoke threshold.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
