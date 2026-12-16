SMOKE CHANNEL CALIBRATION - BOARD #1 (Tasmota sensor node)
==========================================================

STATUS: NO MEASUREMENTS. Nothing in this file is a verified reading, baseline
or threshold yet. The 400 mV value used by the Arduino firmware and the T12
rule chain is provisional and must not be called measured until the rows below
are filled from physical measurements.

This record covers the SEN0570 analogue path on the Tasmota node. It does not
cover sensor sensitivity, because a voltage injection tests the electronics,
not the sensor. Sensitivity needs an approved lab stimulus.

The SEN0570 is wired to Board #1 only. Power down before rewiring and restore
the previous wiring before either board returns to service. Complete the
physical acceptance in the setup guide before service.


REQUIRED RECORD
---------------

Fill every row from the board and the instrument that produced the value. Leave
a row NOT MEASURED rather than estimating it.

Field                     Value
------------------------  ----------------------------------------------------
Date and operator         NOT RECORDED
Board revision            NOT RECORDED
Verified header label     NOT RECORDED
ADC GPIO (FIRE_ADC_GPIO)  NOT RECORDED
ADC unit / attenuation    ADC1, 12 dB (about 3100 mV full scale)
Supply                    NOT RECORDED (3.3 V only; never 5 V)
Common ground point       NOT RECORDED
Measured rail voltage     NOT RECORDED
Instrument                NOT RECORDED (meter / source model and range)
Ambient temperature/RH    NOT RECORDED
Warm-up start (UTC)       NOT RECORDED
Warm-up end (UTC)         NOT RECORDED (minimum 300 s after power-up)
Baseline start (UTC)      NOT RECORDED
Baseline end (UTC)        NOT RECORDED
Baseline mV (min/mean/max) NOT RECORDED
Clipping observed         NOT RECORDED (raw 4095 or about 3100 mV)
Agreed threshold (mV)     NOT RECORDED
Threshold agreed with     NOT RECORDED (Arduino config.h and T12)
Recovery time after test  NOT RECORDED
Peak during test          NOT RECORDED


PROCEDURE
---------

1. Power down. Verify the header and record the label that carries the chosen
   ADC1 GPIO. Confirm the pin is free in Tasmota and is not assigned to
   "ADC Input" or any other component.
2. Wire SEN0570 VCC to 3.3 V, GND first, output to the verified ADC1 GPIO.
   Power up and confirm the board boots without resets.
3. Wait at least five minutes. The driver reports "smokeFault":"warming" and no
   smoke value during that window; this is expected, not a reading. After a
   known sensor power interruption, restore the sensor and power-cycle the
   board: an empty batch restarts the window automatically, but a floating
   input does not.
4. Record a timestamped baseline for at least two minutes: minimum, mean and
   maximum mV in clean air, with the sensor mounted as it will be in service.
   A drifting or implausibly wide baseline is an evidence gap, not a threshold.
5. Apply controlled levels with an approved stimulus or a bench voltage source.
   Record the applied level and the reported mV for each step, ascending and
   descending, until the reading saturates. Do not equate raw counts with mV.
6. Record peak, clipping and the time to return to baseline after the stimulus
   is removed, including a repeated exposure.
7. Agree one integer mV threshold with both consumers and record it here. Use
   the measured baseline and the stimulus response, not the provisional value.
8. Trace or photograph the wiring only if it carries no credential or private
   identifier. Keep raw captures outside the repository unless sanitized.


FAULT RULES (MUST MATCH THE FIRMWARE)
-------------------------------------

- The driver averages up to ten valid readings once per second, excludes
  failed and zero reads, and reports integer mV.
- An empty batch always reports "invalid", even during warm-up, because the
  whole signal may have lost power. When the signal returns, the five-minute
  warm-up restarts from that moment.
- raw 4095 or about 3100 mV is "saturated", not clean air. An over-range signal
  requires attention.
- Do not convert to ppm and do not treat clipping or a floating input as a
  real measurement.
- A disconnected analogue input can float into a plausible range. Until a
  hardware diagnostic distinguishes that from smoke, cable-fault detection is
  not claimed.

THRESHOLD AGREEMENT
-------------------

The same measured mV threshold must be set in hw/firmware/include/config.h
(LOCAL_SMOKE_THRESHOLD_MV) and in CoreIOT/fire_alarm_detection.json
(SMOKE_THRESHOLD). Record both edits and the verification date here once the
physical acceptance is complete.
