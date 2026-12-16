BILL OF MATERIALS
=================

Quantities and variants as ordered. Fill in the blanks once the parts are in
hand: the LED count and the buzzer polarity are not reliably printed on the
vendor pages and must be read off the module.

No.  Item                                  Qty  Board  Order source
---  ------------------------------------  ---  -----  ---------------------------
 1   OhStem YoloUNO (ESP32-S3)               2  both   course kit
 2   AM2301B temperature/humidity, I2C       1  #1     local electronics shop
 3   DFRobot Fermion MEMS Smoke SEN0570      1  #1     local electronics shop
 4   MKE-M03 buzzer module                   1  #2     local electronics shop
 5   WS2812 RGB ring                         1  #2     local electronics shop

Technical notes
---------------

1. YoloUNO: 16 MB flash, 8 MB PSRAM, I2C on GPIO11/GPIO12 by default, USB-C
   native CDC. Two units, one per node.

2. AM2301B: I2C address 0x38, AHT20 core, ships with a plastic shell and a
   2.54 mm connector. Do not accept the bare AHT20-F SMD chip instead.

3. SEN0570: analogue output proportional to smoke and alcohol vapour (EtOH),
   3.3-5 V supply, under 20 mA. Wired to Node 1 only. Signal pin: GPIO1 (ADC1);
   TO VERIFY against the board silkscreen. The protective nylon film must be
   peeled off and the sensor warmed up about 5 minutes before any reading is
   trusted.

4. MKE-M03: active buzzer, 5 V supply, 3.3 V or 5 V TTL signal, onboard
   transistor protecting the GPIO. Signal pin: GPIO5; TO VERIFY.
   Polarity: TO VERIFY - active-high / active-low
     Value: ______________   Source: ______________________________

5. WS2812 ring: single data line, 5 V supply, one solid colour only. Data pin:
   GPIO7; TO VERIFY. Do not move it to GPIO45, which drives the onboard LED.
   LED count: TO VERIFY
     Value: ______ LEDs   Source: ______________________________
   Firmware caps brightness at 40 of 255 to avoid USB brownout.

Receipt and test log
--------------------

No.  Item                                  Qty  Received  Tested
---  ------------------------------------  ---  --------  ------
 1   YoloUNO (ESP32-S3)                      2  ______    ______
 2   AM2301B                                 1  ______    ______
 3   SEN0570                                 1  ______    ______
 4   MKE-M03                                 1  ______    ______
 5   WS2812 RGB ring                         1  ______    ______

TO VERIFY: module variants actually shipped (part number or photo of the bag)
  Source: ______________________________________________

Not part of the parts order but needed for acceptance and operation: a phone
hotspot that can run 2.4 GHz, USB-C cables for both boards, and a laptop that
runs the MQTT broker and the gateway.
