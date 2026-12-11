---
title: "Phase 5: Calibration and acceptance"
status: todo
priority: P1
effort: 4h
dependencies: [2, 4]
---

# Phase 5: Calibration and acceptance

<!-- Updated: Red Team Session 1 - evidence as .txt plus git ls-files check, SENSOR/LWT-only logging, heartbeat-based fallback tests incl. laptop Wi-Fi off, latch tests, alarm reset before fallback test -->

## Overview

Measure the real SEN0570 response, choose the smoke threshold, and run the T01 and T07 acceptance tests from design doc section 7, plus the fallback and mute-latch scenarios. Commit the evidence the report and video will cite.

## Context

- Design doc section 4.4 step 2 and checklist step 3: baseline versus alcohol-vapour mV after a 5-minute warm-up at 3.3 V. The doc expects roughly 200–400 mV baseline and 1000–2000 mV with alcohol, but both are [UNVERIFIED].
- CoreIOT treats `smoke >= 400` as abnormal (`CoreIOT/README.md:47`, `CoreIOT/fire_alarm_detection.json` `SMOKE_THRESHOLD = 400`). If the measured baseline is near 400 mV, the cloud rule will false-trigger once the gateway forwards raw mV. The threshold chosen here must go to the T12 RuleChain update.
- `.gitignore` ignores `*.log`, so all evidence files here use `.txt`.
- T08 is not built yet. Simulate its heartbeat with `while true; do mosquitto_pub -h localhost -t lab/gateway/heartbeat -m 1; sleep 5; done`, and stop it with Ctrl-C. This is referred to below as "the heartbeat loop".

## Files to Create / Modify

- Modify: `hw/hardware_docs/calibration/README.txt`. Record the method, warm-up time, a baseline table (mean, min and max over 2 minutes) and an alcohol table (peak mV, time to cross the threshold, recovery time), the chosen threshold, and its rationale.
- Modify: `hw/firmware/include/config.h`. Set `LOCAL_SMOKE_THRESHOLD_MV` to the measured value.
- Create: `hw/test_logs/t01-mqtt-5min.txt`, timestamped `SENSOR` and `LWT` messages only.
- Create: `hw/test_logs/t07-acceptance.txt`, with `curl` timings, the command, state and ack transcript, the fallback and latch transcripts with measured times, uptime before and after the stress test, and observations.
- Modify: `hw/test_logs/README.txt`, an index of the logs and how each was produced.
- Modify: `firealarm-docs/HK261_IoT_System_Design_and_Plan.md`. Set the T01/T07 status rows; tick checklist steps 2–4; resolve the section 5.3 items with measured facts (pin map, Tasmota AHT2x build requirement, SEN0570 mV, LED count); add the heartbeat and replay contract to section 4.3 for T08.

## Implementation Steps

1. Calibration. Run the heartbeat loop and power board #2 for at least 5 minutes. Log `smoke` from `lab/node2/state` for 2 minutes in clean air. Then hold an alcohol swab (hand sanitiser or 70° alcohol) about 2 cm from the sensor for 15 s and remove it. Log the peak and the recovery. Repeat 3 times. Choose a threshold clearly above the baseline maximum and well below the typical alcohol peak, and record why.
2. Update `LOCAL_SMOKE_THRESHOLD_MV`, then rebuild and reflash.
3. T01 acceptance. Run `mosquitto_sub -h localhost -t tele/lab_node1/SENSOR -t tele/lab_node1/LWT -v | while read l; do echo "$(date +%T) $l"; done | tee hw/test_logs/t01-mqtt-5min.txt` for at least 5 minutes, and take an `I2CScan` screenshot. Pass when there are at least 50 SENSOR lines, no gap over 10 s, and no `Offline`. Only SENSOR and LWT are logged, because STATE carries the hotspot SSID and BSSID and the repository is public.
4. T07 acceptance, with Wi-Fi, MQTT and the heartbeat loop up:
   - 20× `curl` timing on `/api/status`: all 200 and under 0.3 s.
   - `setAlarm(true,true)`, then `POST /api/mute`: the buzzer stops within 0.5 s (check on video); state shows `buzzerStatus:false`, `muted:true`, and the LED stays on. Repeat the mute from the phone page and time it.
   - Stress: buzzer and red ring on together for 2 minutes with Wi-Fi active and sleep off. `uptimeS` keeps increasing, with no reset.
   - Finish with `setAlarm(false,false)`. Confirm `fireStatus` `NORMAL`, `muted:false`, and a dim green ring before step 5.
5. Fallback acceptance. Hold the alcohol swab so `highCount` reaches 3 before each break, and record the time from the break to `LOCAL_ALARM` on the page. The target is 20 s or less.
   - a. Gateway dead, broker up: stop the heartbeat loop. With three highs already counted, the local alarm starts and the ring goes straight to red (no yellow step), about 15–16 s after the last heartbeat. Check the yellow "gateway offline" ring separately: stop the heartbeat with clean air and confirm yellow with no alarm.
   - b. Broker down: restart the loop, then stop Mosquitto. The local alarm starts.
   - c. Laptop gone: restart everything, then turn the laptop's Wi-Fi off. The local alarm starts, still within 20 s, because detection uses heartbeat staleness, not TCP.
   - For one of a–c, mute from the page (silent, LED stays red). Then remove the swab: after 3 normal cycles the alarm clears and the ring returns to idle.
   - Restore everything: the board reconnects and publishes `online` and its state.
6. Latch acceptance:
   - Press Mute while `NORMAL`, then run scenario 5a: the local alarm sounds.
   - Send `setAlarm(true,true)`, mute, then stop the heartbeat loop with the swab held: the local alarm sounds (validation decision).
   - Record both.
7. Write the logs, calibration notes and doc updates.
   - Run `git ls-files --others --exclude-standard hw/test_logs`, then `git add hw/test_logs`, then confirm with `git ls-files hw/test_logs` that every evidence file is tracked.
   - Report the chosen threshold to the T12 owner, and the heartbeat and replay contract to the T08 owner.

## Todo

- [ ] SEN0570 baseline and alcohol data recorded; threshold chosen and set in `config.h`
- [ ] T01 5-minute SENSOR/LWT log committed and passing
- [ ] T07 `curl`, mute (`curl` and phone), state-then-ack, and stress tests passing and logged
- [ ] Fallback scenarios a–c passing, with measured times of 20 s or less, logged
- [ ] Latch scenarios passing and logged
- [ ] `git ls-files hw/test_logs` lists every evidence file
- [ ] Design doc statuses, section 5.3 facts, and the T08 contract updated
- [ ] Threshold handed off for the CoreIOT `SMOKE_THRESHOLD` update

## Success Criteria

- All of the following pass with tracked evidence files: T01 and T07 rows of design doc section 7, fallback scenarios a–c within 20 s, both latch scenarios, and the stress test without a reset.
- `LOCAL_SMOKE_THRESHOLD_MV` is backed by the recorded measurements.

## Risk Assessment

- Baseline drifts with temperature, humidity or warm-up time. Signal: the baseline mean shifts by more than 20% between runs. Response: extend warm-up to 10 minutes, widen the margin, and record the conditions.
- Alcohol saturates the ADC (about 3100 mV clip at 11 dB). This is harmless, because only the threshold crossing matters. Note it in the calibration file.
- A test fails on hardware. Response: fix it in the owning phase's files (Phase 2, 3 or 4), rerun only the failed check, then rerun the full step 4–6 set before recording.
