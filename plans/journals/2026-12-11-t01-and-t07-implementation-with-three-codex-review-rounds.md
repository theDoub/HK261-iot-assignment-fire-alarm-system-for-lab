---
title: T01 and T07 implementation with three Codex review rounds
date: 2026-12-11
summary: "Orca/OMP workers built the Tasmota kit and T07 firmware; Codex gpt-6.2-sol reviews drove a FreeRTOS safety task, 15-16 s fallback and a Tasmota fresh-sample patch"
---

# T01 and T07 implementation with three Codex review rounds

## What happened

Executed the T01/T07 plan (`plans/261210-1834-t01-t07-sensor-and-actuator-nodes`) through Orca orchestration: OMP workers implemented nine work packages plus review fixes; Codex `gpt-6.2-sol` reviewed in three passes. Models changed mid-run at the user's request: DeepSeek V4.1 Flash 1017 moved to `infr/` (cyber variant tried, then dropped), GLM-5.4 moved to `alitp-intl/`, and later new workers were switched to Qwen4 Max (`alitp-intl/qwen4-max`, medium).

Delivered (uncommitted): `gateway/mosquitto.conf`; `hw/hardware_docs/*` templates; `hw/tasmota/` build kit (pinned v16.0.0 + SHA, clean-tree and ignored-input refusal, AHT2x fresh-sample driver patch, masked Wi-Fi provisioning); `docs/t01-tasmota-sensor-node.md`; `hw/firmware/` (alarm_logic library with 51 native tests, hardware I/O, status page, `main.cpp`, README).

## Review findings that mattered

- First Codex pass (0 critical, 2 high, 10 medium, 6 low): sampling and outputs shared the loop with synchronous HTTP/MQTT, so stalls could push the local alarm past 20 s. User chose a FreeRTOS safety task over the plan's async-web-server fallback. Also: ADC failures read as clean air, Tasmota kept publishing stale AHT values (user chose a driver patch), `Password1` echoed over MQTT, id/NUL/control-byte parsing, NVS failure handling.
- Second pass on the safety task (3 high): zero timing margin (alarm waited for the next 5 s cycle after staleness), a pre-lock timestamp that could expire a fresh heartbeat into a false alarm, and an unbounded NeoPixel RMT wait inside the safety task. Fixed by raising the fallback at the stale transition (worst case 15–16 s), timestamps under the lock with signed heartbeat age, and a separate lower-priority ring task.
- Third pass: no high findings; replies now use a snapshot after the serviced safety pass, MQTT stays off on buffer allocation failure, buzzer GPIO initialised before tasks.

## Process lessons

- Codex workers block on an interactive "hooks need review" screen; Orca cannot answer it, and the first start timed out until the user answered it in the terminal.
- Workers kept editing after `worker_done` (render handshake, timeout calls dropped then restored). Always re-read files before review and tell an in-flight reviewer when its target changes.
- Native tests on Apple clang default to C++14; set `-std=gnu++17` for the native env.
- PlatformIO only compiles a `lib/` library when `src/` includes it; use `pio ci --lib` to prove a library builds for the target.
- I asked for a Tasmota busy-bit check that the stock driver already had; verify upstream code before requesting a change.

## Next steps

- Bench work (Phases 1–2, 5): confirm pins, LED count, buzzer polarity; flash T01 and capture the real SENSOR payload; calibrate SEN0570 and the threshold; measure fallback timing and task stack high-water marks.
- T08 gateway must implement: heartbeat only while CoreIOT is up, replay on `online`, ignore Tasmota `Global`, 30 s SENSOR-silence fault, `smoke: -1` as invalid.
- Commit when the user asks; `.claude/agent-memory/` reviewer notes are untracked and not part of the work.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
