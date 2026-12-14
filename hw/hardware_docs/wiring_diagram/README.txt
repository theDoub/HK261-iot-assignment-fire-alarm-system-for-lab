WIRING TABLES
=============

Wire colour and pin order differ between modules and batches. Check the module
silkscreen or the vendor datasheet before the first power-up. GPIO numbers below
are design candidates and are confirmed in the pin map file.

Wiring order for every module: GND, then VCC, then signal. Never plug a module
in while the board is powered.


BOARD #1 - SENSOR NODE
----------------------

  AM2301B pin   YoloUNO #1        Note
  ------------  ----------------  -------------------------------------------
  VCC           3.3 V             I2C logic is 3.3 V on the ESP32-S3
  GND           GND               GND first
  SDA           GPIO11 (I2C SDA)  Tasmota: Configure Module -> I2C SDA
  SCL           GPIO12 (I2C SCL)  Tasmota: Configure Module -> I2C SCL

  SEN0570 pin   YoloUNO #1        Note
  ------------  ----------------  -------------------------------------------
  VCC           3.3 V             NEVER 5 V; 5 V can exceed the ADC range
  GND           GND               Same board ground as the ESP32-S3
  A (AO)        verified ADC1     Compiled in with FIRE_ADC_GPIO; do not
                GPIO              assign the pin to "ADC Input"

The SEN0570 rows are BENCH ONLY. Production keeps the sensor on Board #2 and
Board #2 keeps its alarm role; power down and restore the previous wiring when
the bench run ends. The two boards are not wired together; the radio link needs
no shared conductor.

Checks after power-up: I2C scan finds 0x38, temperature and humidity appear in
Tasmota. A visible 0x38 with no readings means the AHT2x driver is missing from
the flashed binary. Smoke reports "smokeFault":"warming" for five minutes, then
a plausible integer mV with no clipping.

TO VERIFY: wire colour order on the delivered AM2301B cable
  Source: ______________________________________________
TO VERIFY: wire colour order on the delivered SEN0570 cable
  Source: ______________________________________________


BOARD #2 - SMOKE + BUZZER + LED RING NODE (PRODUCTION UNTIL CUTOVER)
--------------------------------------------------------------------

  Module        Module pin   YoloUNO #2              Safety rule
  ------------  -----------  ----------------------  --------------------------------------
  SEN0570       VCC          3.3 V                   NEVER 5 V. 5 V can push the analogue
                                                      output above the 3.3 V ADC range.
  SEN0570       GND          GND                     GND first.
  SEN0570       A (AO)       GPIO1, ADC1             ADC1 only (GPIO1..GPIO10). ADC2
                                                      (GPIO11..GPIO20) stops working while
                                                      Wi-Fi is on.
  MKE-M03       VCC          5 V                     Buzzer module needs 5 V.
  MKE-M03       GND          GND                     GND first.
  MKE-M03       SIG          GPIO5 (digital)         Active buzzer: digitalWrite HIGH/LOW.
                                                      Polarity still to be bench-checked.
  WS2812 ring   5V           5 V                     Keep the ring on its own 5 V feed if
                                                      the USB supply sags.
  WS2812 ring   GND          GND                     GND first.
  WS2812 ring   DI           GPIO7 (digital)         Single data line; no clock.
  WS2812 ring   (DO)         not connected           Chain output, unused.

Brightness and colour limits: cap the ring with setBrightness(40) and drive one
solid colour (red / amber / green) only. Full white at full brightness on USB
power browns out the board when the buzzer sounds and Wi-Fi transmits at the
same time.

SEN0570: peel the protective nylon film before mounting, then power the sensor
and let it warm up at least 5 minutes before recording baseline values.

Bench checks for the buzzer module (powered, SIG free):
  - SIG to 3.3 V -> continuous tone means active-high.
  - SIG to GND     -> continuous tone means active-low.
  Record the result in the bill of materials file.

TO VERIFY: wire colour order on the SEN0570 cable
  Source: ______________________________________________
TO VERIFY: MKE-M03 signal polarity measured on the bench
  Source: ______________________________________________
TO VERIFY: WS2812 ring LED count written on the board or packaging
  Source: ______________________________________________


POWER
-----

Both boards are fed from USB-C. The ring and buzzer draw from the board's 5 V
rail; if the board resets when the alarm sounds, move the ring to an external
5 V supply with a common GND.
