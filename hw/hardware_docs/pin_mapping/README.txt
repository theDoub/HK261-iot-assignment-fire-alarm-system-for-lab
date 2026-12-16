YoloUNO (ESP32-S3) PIN MAP
==========================

Header label -> GPIO for both boards. The YoloUNO silkscreen labels analogue and
digital headers (A0.., D..) rather than raw GPIO numbers, and no official OhStem
pin table was available when this file was written. Every entry below is a
DESIGN CANDIDATE, not a confirmed wiring. Replace each "TO VERIFY" line with the
value read off the board or the vendor documentation, and fill in the Source:
line with where the number came from (silkscreen / OhStem doc / course material).

Record anything that disagrees with this table. The design candidates come from
the wiring section of the system design document.


BOARD #1 - SENSOR NODE (AM2301B on I2C, SEN0570 on ADC1)
--------------------------------------------------------

The SEN0570 is wired to Board #1 only. Keep it there and complete the physical
acceptance checks before service.

Function        Header label    GPIO               Notes
--------------  --------------  -----------------  -----------------------------------
I2C SDA         D? / SDA        GPIO11 (verified)  AM2301B SDA. I2C address 0x38.
                                                    Preset by the image (Tasmota
                                                    component 640, I2C SDA1).
I2C SCL         D? / SCL        GPIO12 (verified)  AM2301B SCL. Preset by the image
                                                    (Tasmota component 608, I2C SCL1).
Smoke analogue  A0              GPIO1              SEN0570 output. ADC1 only, and
                                                    the pin is compiled in with
                                                    FIRE_ADC_GPIO; never assign
                                                    it to "ADC Input".
3V3             ?               3.3 V rail         Sensor VCC, 2.2-5.5 V part; use 3.3 V.
GND             GND             GND                GND first, then VCC, then signals.

VERIFIED 2026-12-16: GPIO11 = I2C SDA and GPIO12 = I2C SCL on Node 1. With
  them assigned, I2CScan found 0x38 and Tasmota read temperature and humidity.
  The firmware presets both pins through USER_BACKLOG in
  hw/tasmota/user_config_override.h, applied when settings are created.
TO VERIFY: header label that carries GPIO11 (Tasmota assignment: I2C SDA)
  Source: ______________________________________________
TO VERIFY: header label that carries GPIO12 (Tasmota assignment: I2C SCL)
  Source: ______________________________________________
TO VERIFY: header label that carries GPIO1 / A0, that it really is GPIO1, that
  it reaches ADC1 and that it is free of other components
  Source: ______________________________________________
TO VERIFY: the 3.3 V and GND pins used
  Source: ______________________________________________


BOARD #2 - BUZZER + LED RING + WEB SERVER NODE
-----------------------------------------------

Board #2 is the actuator node and has no smoke input.

Function          Header label    GPIO (candidate)   Notes
----------------  --------------  -----------------  ---------------------------------
Buzzer signal     D?              GPIO5              MKE-M03 SIG, active-high assumed.
WS2812 data       D?              GPIO7              Ring DI, single data line.
5V                ?               5 V rail           Buzzer module and ring VCC.
GND               GND             GND                GND first on every module.

TO VERIFY: header label that carries GPIO5 (buzzer)
  Source: ______________________________________________
TO VERIFY: header label that carries GPIO7 (WS2812 data)
  Source: ______________________________________________
TO VERIFY: the 5 V pins used
  Source: ______________________________________________


RESERVED GPIO - DO NOT ASSIGN
-----------------------------

These pins are rejected for both boards regardless of what the header exposes:

  GPIO0, GPIO3, GPIO45, GPIO46   strapping / boot mode pins
  GPIO19, GPIO20                 native USB D-/D+
  GPIO26..GPIO32                 SPI flash
  GPIO35..GPIO37                 used by octal PSRAM on this module
  GPIO45                         also drives the onboard WS2812 on many YoloUNO
                                 revisions; keep the external ring off it

ADC2 (GPIO11..GPIO20) cannot be read while Wi-Fi is on. The SEN0570 input on
Board #1 therefore must stay on ADC1 (GPIO1..GPIO10). Board #1's I2C pins are
inside that range but carry digital I2C, which is fine.

TO VERIFY: whether this YoloUNO revision really has octal PSRAM occupying
GPIO35..GPIO37 (the design document states 8 MB PSRAM)
  Source: ______________________________________________
