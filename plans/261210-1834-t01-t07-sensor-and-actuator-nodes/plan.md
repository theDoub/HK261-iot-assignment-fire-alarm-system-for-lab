---
title: "T01 + T07: Tasmota temperature node and Arduino smoke/actuator node"
description: "Deliver YoloUNO #1 (Tasmota + AM2301B over I2C, MQTT to the laptop broker) and YoloUNO #2 (Arduino firmware for SEN0570, MKE-M03 buzzer, WS2812 ring, MQTT, local safety fallback and an on-device web server)."
status: in-progress
priority: P1
effort: 18h
branch: main
tags: [feature, firmware, hardware, mqtt, iot]
blockedBy: []
blocks: []
created: 2026-12-10
---

# T01 + T07: Sensor node and smoke/actuator node

## Overview

Deliver YoloUNO #1 (Tasmota + AM2301B over I2C, MQTT to the laptop broker) and YoloUNO #2 (Arduino firmware for SEN0570, MKE-M03 buzzer, WS2812 ring, MQTT, local safety fallback and an on-device web server). Source design: `firealarm-docs/HK261_IoT_System_Design_and_Plan.md` sections 3, 4.1, 4.2, 5 and 7.

Scope challenge: HOLD SCOPE. The existing code is a stale `hw/firmware/platformio.ini` (ESP32 DevKit, unused libraries), an empty `hw/firmware/src/main.cpp`, empty hardware-doc placeholders, and the CoreIOT command contract in `CoreIOT/actuator_simulator.py` and `CoreIOT/README.md` section 4, which the firmware mirrors.

## Phases

| # | Phase | Status |
|---|-------|--------|
| 1 | [Bench setup, wiring and pin mapping](./phase-01-bench-setup-and-pin-mapping.md) | In progress: broker config, ignore rules and doc templates done; wiring and pin confirmation need the boards |
| 2 | [T01 Tasmota temperature node](./phase-02-t01-tasmota-temperature-node.md) | In progress: build kit, driver patch and guide done, image builds; flash, configure and payload capture need the board |
| 3 | [T07 firmware core: I/O, MQTT, local fallback](./phase-03-t07-firmware-core-io-mqtt-fallback.md) | In progress: firmware builds, 51 native tests pass, three Codex review rounds closed; on-device checks pending |
| 4 | [T07 on-device web server](./phase-04-t07-on-device-web-server.md) | In progress: web API, status page and README done; phone and device checks pending |
| 5 | [Calibration and acceptance](./phase-05-calibration-and-acceptance.md) | Pending |

Order: Phase 1 first. Phase 2 (T01) and Phases 3–4 (T07) touch disjoint files and can run in parallel. Phase 3 code and native tests can start before hardware arrives. Phase 5 needs Phases 2 and 4.

## Execution: parallel OMP dispatch

Code work runs as OMP workers via `orca orchestration worker-start --environment local --agent omp --worktree current --model <id> --effort <level> --spec-file <spec>`. Workers share this checkout, own disjoint files, and never commit; the coordinator reviews each result and commits. Shared worker rules are in [dispatch/00-common-rules.md](./dispatch/00-common-rules.md).

Models:
- DeepSeek: `llmshit-responses/infr/deepseek-v4.1-flash-1017` (V4.1 Flash 1017 on the `infr/` route).
- Qwen (replaces GLM for workers started after 2026-12-11 10:15): `llmshit-responses/alitp-intl/qwen4-max` at effort `medium` (user choice; the route offers low, medium, high). Earlier workers used GLM-5.4 at `llmshit-responses/alitp-intl/glm-5.4`.

| Wave | Work package (spec) | Model, effort | Waits for | Phase |
|---|---|---|---|---|
| 1 | [Repo scaffolding](./dispatch/wp-01-repo-scaffolding.md) | DeepSeek, low | — | 1 |
| 1 | [Tasmota build kit](./dispatch/wp-02-tasmota-build-kit.md) | DeepSeek, medium | — | 2 |
| 1 | [Firmware skeleton](./dispatch/wp-03-firmware-skeleton.md) | DeepSeek, medium | — | 3 |
| 1 | [Status page](./dispatch/wp-04-web-status-page.md) | GLM, high | — | 4 |
| 2 | [Alarm logic + native tests](./dispatch/wp-05-alarm-logic.md) | GLM, high | skeleton | 3 |
| 2 | [Hardware I/O module](./dispatch/wp-06-hardware-io.md) | DeepSeek, medium | skeleton | 3 |
| 2 | [T01 guide](./dispatch/wp-07-t01-guide.md) | DeepSeek, low | build kit | 2 |
| 3 | [Firmware integration](./dispatch/wp-08-firmware-integration.md) | GLM, high | alarm logic, hardware I/O, status page | 3, 4 |
| 4 | [Firmware README](./dispatch/wp-09-firmware-readme.md) | DeepSeek, low | integration | 4 |

Human-only work (needs the physical boards):
- Phase 1 wiring and pin confirmation.
- Phase 2 steps 3–9: flash, configure, capture the payload.
- Phase 3 step 6 and the Phase 4 device checks.
- All of Phase 5.

The coordinator checks each package by diff and by rerunning its verification. After the firmware integration package, a Codex `gpt-6.2-sol` worker (`orca orchestration worker-start --agent codex --model gpt-6.2-sol`) reviews all code from this plan, read-only; the coordinator triages its findings and sends fixes back to the owning workers. This replaces the earlier `code-reviewer` passes (user decision, 2026-12-11).

## Key decisions

- Tasmota's AHT2x driver (AM2301B) is not in the precompiled binaries, so T01 uses a custom `tasmota32s3` build with `USE_AHT2x`, pinned to a commit SHA.
- PlatformIO has no `yolo_uno` board. The firmware uses env `yolo_uno` on the built-in `esp32-s3-devkitc-1` board (8 MB layout, no PSRAM). All pins are raw GPIO numbers in one header.
- The firmware mirrors the CoreIOT RPC semantics from `CoreIOT/actuator_simulator.py`, including state-before-response ordering and "Invalid JSON request" for non-object JSON.
- The local fallback is driven by a gateway heartbeat (`lab/gateway/heartbeat`, stale after 15 s), not by the broker connection. One mechanism therefore covers a broker crash, a vanished laptop, a gateway crash and a cloud outage.
- Alarm state is layered: cloud outputs, a local alarm, and a mute latch that lives for one alarm episode. A local alarm re-sounds even after a cloud mute. The idle ring is dim green with the gateway online and dim yellow offline.
- The broker host is settable from the board's web page (stored in NVS), so a hotspot change needs no reflash.
- Smoke is reported as raw millivolts (qualitative), never as ppm.

## Cross-plan dependencies

| Relationship | Work | Note |
|---|---|---|
| Feeds | T08/T15 gateway (not yet planned) | The gateway must:<br>• Publish `lab/gateway/heartbeat` every 5 s, only while its CoreIOT session is up.<br>• Send non-retained commands with an `id`.<br>• Re-send the last `setAlarm` (plus `setBuzzer(false)` if muted) when `lab/node2/status` becomes `online`.<br>• Subscribe to `tele/lab_node1/SENSOR` only, and read `Temperature` only from the sensor object, never from Tasmota's reserved `Global` object, and treat no `SENSOR` message carrying it for more than 30 s as a sensor fault (the patched T01 driver stops publishing once its last valid sample is 30 s old).<br>• Treat `smoke: -1` from `lab/node2/state` as an invalid reading, not clean air.<br>• Keep command ids to integers or 1–32 printable ASCII characters, and payloads under 512 bytes.<br>• Reuse `gateway/mosquitto.conf`.<br>• Own broker authentication and ACLs. |
| Feeds | T12 RuleChain update (not yet planned) | CoreIOT `SMOKE_THRESHOLD` is 400 today. Phase 5 produces the measured mV threshold that T12 must adopt, or the cloud alarm will misfire on raw mV. |

## Success criteria

- [ ] T01: `I2CScan` finds `0x38`; `tele/lab_node1/SENSOR` carries temperature and humidity to the laptop broker for at least 5 minutes, with no gap over 10 s and no `Offline` LWT.
- [ ] T07: `hw/firmware` builds with `pio run -e yolo_uno`, and `pio test -e native` passes. `GET /api/status` returns 200 in under 300 ms. `POST /api/mute` silences the buzzer in under 500 ms, from `curl` and from a phone browser, and publishes the new state. No MCU reset with buzzer and ring on together.
- [ ] T07 MQTT: `lab/actuator/cmd` commands drive the outputs, followed by a state message and then an ack; `lab/node2/state` publishes every 5 s and on every change.
- [ ] T07 fallback: with smoke high, losing the gateway heartbeat, the broker, or the laptop's Wi-Fi starts the local alarm within 20 s; the web page can mute it; a mute outside an alarm never silences a later alarm.
- [ ] Calibration data, pin map, wiring and evidence files (`.txt`, tracked per `git ls-files`) are committed under `hw/`.

## Red Team Review

### Session — 2026-12-11
**Findings:** 15 after deduplicating 27 raw findings from 3 reviewers (14 accepted, 3 of them in part; 1 rejected)
**Severity breakdown:** 3 Critical, 4 High, 8 Medium
**Also rejected:** broker password and ACL (moved to T08), command-`id` deduplication, mandatory serial provisioning (made optional)

| # | Finding | Severity | Disposition | Applied To |
|---|---------|----------|-------------|------------|
| 1 | Mute latch outlives its episode and silences the next alarm | Critical | Accept | Phase 3, 4, 5; specs 05, 08 |
| 2 | Fallback watches the broker, not the gateway | Critical | Accept (heartbeat) | Phase 3, 4, 5; plan; specs 03–05, 08 |
| 3 | No resync after a reset or a lost Cleared command | Critical | Accept (gateway replay contract) | Phase 3; plan |
| 4 | Cloud and local alarms overwrite each other's outputs | High | Accept (layered state table) | Phase 3; spec 05 |
| 5 | Offline detection 45–50 s; reconnect blocks about 3 s | High | Accept (heartbeat; 1 s/5 s timeouts) | Phase 3, 4, 5; specs 03, 08 |
| 6 | Wi-Fi modem sleep threatens the 300 ms target | High | Accept | Phase 3, 4, 5; spec 08 |
| 7 | Broker IP compiled into firmware | High | Accept (NVS host via web page) | Phase 1, 3, 4; specs 03, 04, 08, 09 |
| 8 | `*.log` ignore drops the T01 evidence | Medium | Accept (`.txt` + `git ls-files`) | Phase 1, 5; spec 01 |
| 9 | Command contract drift from the simulator; unbounded `id` | Medium | Accept | Phase 3; spec 05 |
| 10 | One shared changed-flag for four consumers | Medium | Accept (revision counter) | Phase 3; specs 05, 08 |
| 11 | Secrets hygiene: `*.dmp`; SSID and BSSID in logs; ordering | Medium | Accept | Phase 1, 2, 5; specs 01, 07 |
| 12 | 2.4 GHz-only Wi-Fi never checked | Medium | Accept | Phase 1 |
| 13 | Synchronous server stalls on idle browser sockets | Medium | Accept (phone timing; async fallback) | Phase 4 |
| 14 | Supply chain: tag-only Tasmota pin; version ranges | Medium | Accept | Phase 2, 3; specs 02, 03, 07 |
| 15 | Anonymous broker exposes `cmnd/`; API open to cross-site POSTs | Medium | Accept in part (JSON content-type guard; broker ACL rejected, moved to T08) | Phase 1, 4; specs 01, 04 |

## Validation Log

### Session 1 — 2026-12-11
Questions asked: 3 (asked together with the red-team disposition). Verification tier: Full. The red-team reviewers acted as fact checker, flow tracer and scope auditor. They found 3 FAILED claims (`.gitignore` evidence, "identical to `apply_command`", "each pinned"), all fixed above.

| Question | Decision | Propagated to |
|---|---|---|
| How does board #2 find the broker after a hotspot change? | Default from `secrets.h`, settable on the web page, stored in NVS | Phase 3, 4; specs 03, 04, 08, 09 |
| Does a local alarm re-sound after a cloud mute? | Yes; the local alarm is a new episode | Phase 3, 5; spec 05 |
| Idle ring | Dim green with the gateway online, dim yellow offline | Phase 3; specs 08, 09 |

Earlier session decisions: OMP models may come from any provider route; GLM-5.4 uses `alitp-intl/glm-5.4` and DeepSeek uses `infr/deepseek-v4.1-flash-1017` (both user-chosen on 2026-12-11).

### Whole-Plan Consistency Sweep
- Files reread: plan.md, phases 01–05, dispatch/00 and wp-01…wp-09
- Decision deltas checked: 11 (heartbeat replaces broker-down trigger, layered state table, mute lifecycle, `revision()` replaces the changed flag, timeouts 1 s/5 s, Wi-Fi sleep off, NVS broker host, `.txt` evidence, ignore rules, Tasmota SHA pin, shared exact library pins)
- Reconciled stale references: 1 (literal timeouts in the integration spec replaced with `config.h` constants); the search for old terms found no other hits
- Unresolved contradictions: 0
- `ak plan validate`: OK; all internal links resolve

## Codex Review (2026-12-11)

Report: [codex-review-261211-0248-t01-t07-nodes.md](../reports/codex-review-261211-0248-t01-t07-nodes.md), by `gpt-6.2-sol`: 0 critical, 2 high, 10 medium, 6 low.

| # | Finding | Disposition |
|---|---|---|
| 1–2 | HTTP parsing and MQTT reads, reconnects and writes run in the same loop as sampling and outputs, so a stall can push the local alarm past 20 s | Fix (user decision): sampling, the 5 s cycle, gateway refresh and buzzer/ring output move to a dedicated FreeRTOS safety task that shares the alarm state behind a mutex; web and MQTT stay in `loop()`. This replaces the earlier async-web-server fallback. |
| 3 | A failed ADC conversion reads as 0 mV and counts as clean air | Fix: an all-zero sample set is reported as invalid, and invalid readings do not advance either counter |
| 4 | The pinned AHT2x driver keeps publishing cached values after an I2C failure | Fix (user decision): `build.sh` applies a checked-in patch to the pinned driver so it publishes only a fresh, complete sample |
| 5 | `Password1` on a connected Tasmota echoes the Wi-Fi password over MQTT; `Backlog` splits on `;` | Fix: masked password command and separate console lines |
| 6 | The wildcard listener exposes the anonymous broker on every laptop interface | Fix: bind instructions for the hotspot address |
| 7 | A cached Tasmota checkout at the right SHA can still hold edited files | Fix: refuse a dirty checkout; keep the PlatformIO core outside the source tree. The colorama version pin stays without a hash (local build, accepted risk). |
| 8 | ArduinoJson accepts non-strict JSON; a method with an embedded NUL matches by prefix | Fix the full-length method compare. Lenient JSON is accepted: only the gateway publishes commands, and anyone on the broker can already send valid JSON. |
| 9 | String `id` with NUL or control bytes, UTF-8 length, unsigned 64-bit integers | Fix: string ids are 1–32 printable ASCII characters; integer ids cover the signed and unsigned 64-bit range |
| 10 | `/api/config` can read a query argument named `plain`; NUL in the host | Fix |
| 11 | NVS write failure still returns 200 and switches brokers | Fix |
| 12 | A broker switch leaves retained `online` on the old broker | Fix |
| 13 | Content-Type prefix match; unknown HTTP methods get no 405 | Fix the media-type compare. Unknown methods are dropped by the core parser; accepted. |
| 14–15 | Gateway liveness is live in the UI but sampled for `revision()`; staleness reverses after the 49.7-day wrap | Fix: re-evaluate every loop pass, latch staleness until a real heartbeat, and mark a revision published only after a successful publish |
| 16 | 512-byte buffer leaves 489 bytes of payload | Fix: reserve framing overhead in the buffer |
| 17 | `handleCommand` returns true for a rejected command | Fix |
| 18 | An older poll response can overwrite a newer mute result on the page | Fix |
| — | Muting a buzzer-only cloud alarm shows `NORMAL` with `muted:true` | No change: the reviewer confirmed it follows the state table, and CoreIOT never sends a buzzer-only alarm |

### Re-review of the fixes (2026-12-11)

Report: [codex-rereview-261211-1005-fixes-excluding-main.md](../reports/codex-rereview-261211-1005-fixes-excluding-main.md), covering everything except `main.cpp` and `config.h`: 7 findings fixed, 4 partly fixed, 8 new (4 medium, 4 low). All 8 are being fixed:

| New finding | Fix |
|---|---|
| Partial ADC failures still lower the average | Zero samples are left out of the average; `-1` only when no sample is valid (done) |
| `Password3` input is still logged in plaintext | USB provisioning before network access; logging off while re-provisioning a connected board |
| Git-ignored Tasmota build inputs (`platformio_tasmota_cenv.ini`) are unchecked | `build.sh` refuses ignored build-config files it did not write |
| Tasmota `Global` telemetry can carry an old temperature | `SetOption2 0` in provisioning; the gateway ignores `Global` |
| The gateway getter can disagree with `revision()` at the expiry boundary | The getter returns the stored state |
| Other poll/POST orders can show stale data on the page | Polls pause during a POST and a POST discards earlier polls, including their errors (done) |
| A config POST updates edit tracking before its body is parsed | Moved after parsing (done) |
| `SSID1` alone can restart the board | Documented reconnect step |

### Review of the safety-task integration (2026-12-11)

Report: [codex-rereview-261211-1027-main-safety-task.md](../reports/codex-rereview-261211-1027-main-safety-task.md): 5 earlier findings fixed, 3 partly fixed; 9 new (3 high, 5 medium, 1 low).

| Finding | Disposition |
|---|---|
| 20 s deadline has no margin | Fix: the local alarm also starts at the moment the gateway turns stale when three highs are already counted (state table updated in Phase 3) |
| A timestamp taken before the lock can expire a fresh heartbeat | Fix: timestamps taken under the lock; a heartbeat newer than `now` counts as fresh |
| An RMT stall in the ring write can freeze the safety task | Fix: ring writes move to a lower-priority ring task; the safety task keeps the buzzer and never waits for the ring |
| Render acknowledgment can report undrawn outputs; its counters are unsynchronised | Fix: handshake removed; ordering comes from the safety task preempting the loop on the same core |
| Ack sent after a failed state publish | Fix: ack only after a successful state publish |
| Safety task created after network start, unchecked | Fix: created and checked first; restart on failure |
| `smoke` reads 0 before the first sample | Fix: starts at `-1` |
| `/api/config` without a body, or with a NUL in it | Fix: non-empty body whose length matches the request's content length |
| QoS 0 command of 512–513 bytes reaches the callback | Fix: drop payloads of 512 bytes or more; check the buffer allocation |
| A stalled loop stamps a heartbeat late | Accepted: heartbeats arrive only through the network loop; documented |
| A stall can collapse intermediate state publications | Accepted: the state topic carries the latest state; documented |

### Verification of the second-review fixes (2026-12-11)

Report: [codex-rereview-261211-1050-second-fixes.md](../reports/codex-rereview-261211-1050-second-fixes.md): 8 of 12 fixed, 3 partly fixed, 1 accepted; no high findings; nominal heartbeat-to-buzzer 15,001–16,000 ms. Follow-ups: replies (state and ack outputs) come from a snapshot taken after the serviced safety pass; MQTT stays disabled if its buffer allocation fails; buzzer GPIO is initialised in `setup()` before the safety task, ring init stays in the ring task; Phase 5 scenario (a) now expects red directly. Accepted: a reply can precede the buzzer write by the length of a short ADC driver lock; the ring draws asynchronously after the buzzer.
