# Sensor node: custom Tasmota build, ESP-NOW and MQTT contract

Board #1 runs the custom Tasmota image. It publishes one snapshot of the AM2301B
temperature and humidity and the SEN0570 smoke channel to the laptop broker every
5 s, and sends the same snapshot over encrypted ESP-NOW once per second. This
guide covers the build, the flash, the on-device configuration, and the wire and
MQTT contracts that Node 2 and the gateway depend on.

Board #1 carries both sensors: the AM2301B on I2C and the SEN0570 on a free ADC1
pin. Board #2 receives the encrypted snapshots and drives only the buzzer and
LED; it has no smoke input. Power down before wiring. Complete the
supervised physical acceptance in [setup guide section 11](03-setup-guide.md#11-esp-now-pairing-and-hardware-acceptance)
before service; nothing here claims the hardware is verified.

The command lines themselves live in [`../hw/tasmota/setup-commands.txt`](../hw/tasmota/setup-commands.txt). Paste
them one at a time and replace every `<PLACEHOLDER>` first. The build script is
[`../hw/tasmota/build.sh`](../hw/tasmota/build.sh).

## 1. Why a custom build is needed

The sensor is an AM2301B (AHT20-class) at I2C address `0x38`. Tasmota's AHT2x
driver (I2C driver 43) is **not included in the precompiled binaries**. A stock
`tasmota32s3` image will list `0x38` in `I2CScan` and still show no reading,
because there is no driver in the image to decode it.

The build kit therefore compiles `USE_AHT2x` in through
[`../hw/tasmota/user_config_override.h`](../hw/tasmota/user_config_override.h), and sets `CODE_IMAGE_STR` to `firealarm`
so the running image is identifiable on the web UI.

## 2. Build

The Node 1 profile keeps the S3 flash layout, web setup, console, rules, I2C,
MQTT TLS and encrypted ESP-NOW. It omits the general-purpose ESP32 driver
bundle, Berry scripting, Matter, lighting and unrelated sensors. In particular,
the ADE7953 driver cannot claim the AM2301B address, and the ESP32 die
temperature cannot stand in for an unplugged room sensor.

The build clones Tasmota into a cache outside this repository (`$HOME/.cache/firealarm-tasmota`,
override with `TASMOTA_SRC`), checks the checkout, and builds one environment.

| Item | Value |
|---|---|
| Tasmota release tag | `v16.0.0` |
| Pinned commit SHA | `1c2173927cdf1be61759bcc3b064b9511a18e5d7` |
| Environment | `tasmota32s3` |
| Output | `hw/tasmota/dist/tasmota32s3.factory.bin` (created by the build; `dist/` is gitignored) |

The build needs no peer header, station address, radio key or channel.
Keep earlier images, caches and private headers protected until retired, since
manual-pairing builds embedded the keys. Use a fresh checkout path when
switching from an older patch set.

Install PlatformIO and Python 3. Run the build from the repository root.

The smoke ADC pin defaults to GPIO1 (header A0 in the
[pin map](../hw/hardware_docs/pin_mapping/README.txt)). Set `FIRE_ADC_GPIO` only to use
another free ADC1 GPIO; the script accepts only GPIO1–GPIO10. Do not reuse a pin
another component owns. The pin is compiled in, so it is not a console command and
a flash with the wrong pin cannot be corrected on the device.

```sh
./hw/tasmota/build.sh                        # GPIO1
FIRE_ADC_GPIO=<ADC1_GPIO> ./hw/tasmota/build.sh   # another pin
```

Two caches, both outside this repository:

| Directory | Default | Contents |
|---|---|---|
| `TASMOTA_SRC` | `$HOME/.cache/firealarm-tasmota` | Git checkout at the pinned tag |
| `TASMOTA_PIO_CORE` | `$HOME/.cache/firealarm-tasmota-pio-core` | PlatformIO core and the ESP32 toolchain (several GB) |

The factory packager also needs the separate S3 safeboot binary. If absent,
upstream tries an HTTP download. To avoid that fallback, place the official
[v16.0.0 safeboot image](https://github.com/arendst/Tasmota/releases/download/v16.0.0/tasmota32s3-safeboot.bin)
in `$TASMOTA_SRC/variants/tasmota/tasmota32s3-safeboot.bin` after checkout
and before packaging. The release asset used for the scratch build had SHA-256
`d1729ea94ce677f7c94cac38fd8999a1021774e18762df8e9344f9e3d458d2dc`.
The MQTT patch applies to the application image only.

The first run downloads the toolchain into `TASMOTA_PIO_CORE` and takes several
minutes; later runs reuse it. The core lives outside the checkout so that a stale
or edited tool package never shows up as part of the pinned Tasmota tree. Runs
that still have the old `$TASMOTA_SRC/.pio-core` are moved to the new directory
once instead of downloading again.

The script refuses to build, and prints what to delete, when:

- the checkout is not at the pinned SHA — `rm -rf "$HOME/.cache/firealarm-tasmota"`;
- after all kit patches are reversed, `git -C
  "$HOME/.cache/firealarm-tasmota" status --porcelain` is not empty, i.e. a
  tracked file was edited or an untracked, non-ignored file was left behind.
  The pinned SHA says nothing about uncommitted content, so an edited driver in
  the cache would otherwise be compiled and hashed silently. The script deletes
  nothing itself: start over with
  `rm -rf "$HOME/.cache/firealarm-tasmota" "$HOME/.cache/firealarm-tasmota-pio-core"`.
  The two override files are gitignored in the pinned tree, so copying them in
  does not trip this check.
- a git-ignored file that can change the build is present and was not written
  by this script: any `*.ini` in the checkout root other than
  `platformio_override.ini`, `platformio_tasmota_cenv.ini` when it differs
  from the pinned `platformio_tasmota_cenv_sample.ini`, or an ignored header
  or driver file under `tasmota/` other than `user_config_override.h`.
  PlatformIO loads these files and `git status --porcelain` does not show
  them. Remove the files the script names and build again.

The build applies
[`../hw/tasmota/patches/aht2x-fresh-sample.patch`](../hw/tasmota/patches/aht2x-fresh-sample.patch)
to the AHT2x driver (`xsns_63_aht1x.ino`) after the clean-tree check. The
patch makes the driver accept a measurement only when all six I²C bytes arrive,
the sensor is not busy, neither value is NaN and humidity is not zero; a failed
read never replaces the last good values. It publishes `Temperature` and
`Humidity` only while the last valid sample is younger than 30 s (the literal
`30000` in the patch; there is no named window constant). The [radio patch](../hw/tasmota/patches/firealarm-node.patch) adds the
ESP-NOW driver and Wi-Fi handling. The [MQTT patch](../hw/tasmota/patches/mqtt-tls.patch)
restricts the built-in MQTT client to TLS on port 8883. The next run reverses all
three patches before checking the tree and reapplying them.

Confirm in the build log that the override was compiled in. A line containing
this text must appear:

```text
firealarm build: AHT2x driver enabled, image string "firealarm"
```

On success the script prints the path, the SHA-256 of the image and of the
patches that went into it (one example shown):

```text
firmware: .../hw/tasmota/dist/tasmota32s3.factory.bin
sha256:   <HASH>
pair header sha256: <HEADER_HASH>
patch:    .../hw/tasmota/patches/aht2x-fresh-sample.patch
sha256:   <PATCH_HASH>
```

Tasmota embeds its build time, so **the factory image SHA-256 changes on every
rebuild**. Record the hash printed by the build you actually flash, not one from
another run:

| Built at (date) | SHA-256 of `tasmota32s3.factory.bin` |
|---|---|
| TO RECORD AFTER BUILD | TO RECORD AFTER BUILD |

If the build fails, follow section 12 before changing anything.

## 3. Flash over native USB

Connect the board's native USB port (not a UART adapter), then flash the
factory image at offset `0x0`:

```sh
python3 -m esptool --chip esp32s3 --port <PORT> write_flash 0x0 \
  hw/tasmota/dist/tasmota32s3.factory.bin
```

`<PORT>` is `/dev/cu.usbmodem*` on macOS and `COM*` on Windows. Use an esptool
new enough to know the ESP32-S3.

Use the kit image for the enrollment driver and the TLS-only MQTT client.

If no port appears, unplug the board, **hold the BOOT button**, plug the USB
cable back in, and release it once the port shows up. Keep holding BOOT through
the whole upload only if the connection drops.

After flashing, power-cycle the board. The first boot has no Wi-Fi configured
and starts its own access point.

## 4. Wi-Fi setup via the AP portal

With both Wi-Fi slots empty, the custom image opens `FireAlarm-Node1-xxxxxx`.
Join it, open `http://192.168.4.1`, enter the hotspot and MQTT settings from
[step 10a](03-setup-guide.md#10a-ap-setup-no-serial), and select **Save & Test Wi-Fi**.
Wait for **connected**, then select **Switch to Production**. The board only
saves these settings on activation. A power cycle during the test returns to setup.
Use **Reconfigure (AP mode)** on the production page to reopen the portal.
Sensor reporting is suspended during setup.

Do this where nobody else is watching: the access point is unencrypted, and
anyone can connect while it is up. The optional private serial route is in
section 11.

The [`FireProvision` command](../hw/firmware/README.md#fireprovision-contract)
sets Wi-Fi and MQTT together over USB; `./deploy.sh` uses it.

**Node 1's Tasmota web page has no password, by decision.** Anyone on the
hotspot can open it and change Node 1's Wi-Fi and broker settings there, and
could point it at another broker and capture its login. Keep the hotspot
private with a strong password.

## 5. Pin assignment: I2C and the smoke ADC

The AM2301B uses I2C SDA on `GPIO11` and I2C SCL on `GPIO12`. These two GPIO
numbers were confirmed on Node 1 on 2026-12-16: with them assigned, `I2CScan`
found `0x38` and the main page showed temperature and humidity. The SEN0570
analogue output goes to a free ADC1 pin, provisionally the `A0` header on
`GPIO1`. The header labels on the YoloUNO silkscreen are not raw GPIO numbers,
and `A0` is not automatically `GPIO1`; the header labels are still open in
[`../hw/hardware_docs/pin_mapping/README.txt`](../hw/hardware_docs/pin_mapping/README.txt).

**The image presets the I2C pins.** [`../hw/tasmota/user_config_override.h`](../hw/tasmota/user_config_override.h)
defines `USER_BACKLOG "Gpio11 640; Gpio12 608"`:

| GPIO | Tasmota component | ID in the pinned tag |
|---|---|---|
| `GPIO11` | `I2C SDA` (bus 1) | `640` |
| `GPIO12` | `I2C SCL` (bus 1) | `608` |

Tasmota runs `USER_BACKLOG` only when it creates default settings: the first
boot after an erased flash (USB factory image), or `Reset 1`/`Reset 2`. Each
`Gpio` command restarts the board once, so a freshly flashed board reboots
before it opens the setup AP. An OTA update keeps the stored settings and does
not run it, so a board that already holds a pin map keeps that map. Check with
`Gpio11` and `Gpio12` in the console; each must name `I2C SDA1` or `I2C SCL1`.

If a board shows `None` on both pins (for example settings created by an older
image), send `Backlog Gpio11 640; Gpio12 608` in the console. Run `GPIOs` first
if the Tasmota tag changed: the IDs belong to the pinned tag. To wire the sensor
to other pins, change `USER_BACKLOG` before building, or use **Configuration →
Configure Module** on a running board.

The smoke pin is different: it is fixed at build time with `FIRE_ADC_GPIO` and
must stay unassigned in Tasmota. Do not assign it to `ADC Input` or to any other
component — the driver refuses to sample a pin that Tasmota already owns, and a
second `ADC Input` reader would sample the same channel. The pin must be ADC1
because ADC2 (GPIO11–GPIO20) cannot be read while Wi-Fi is on; the I2C pins are
inside that range but carry digital I2C, which is fine.

Do not assign GPIO0, GPIO3, GPIO19, GPIO20, GPIO45, GPIO46, GPIO26–GPIO32 or
GPIO35–GPIO37; the pin map explains why. Power down before changing any wiring,
and keep SEN0570 on 3.3 V with a common ground to the board, never 5 V.

## 6. `I2CScan` and `I2CDriver43`

Run `I2CScan` (command 3 in the setup file). The bus must show one device at
`0x38`.

Then open the web UI main page. If temperature and humidity appear, the driver
has bound the sensor and this step is done.

If `0x38` is found but the main page stays empty, another driver may have
claimed the address first. Enable the AHT2x driver explicitly with
`I2CDriver43 1` (command 4). Then confirm the running image is the custom one: the
web UI **Information** page must read `firealarm` as the image name. A stock
image has no driver 43 to enable.

Give the sensor a few seconds after a restart; the first read is slow.

## 7. MQTT and the 5 s cadence

Use the TLS listener and `node1` login from [gateway setup](../gateway/README.md).
If provisioned by the custom AP portal or the USB `FireProvision` command, skip the credential commands below and continue with the rule.
Otherwise follow step 5 in [setup-commands.txt](../hw/tasmota/setup-commands.txt) over
private USB serial. Disable forwarding, send `MqttUser node1` and
`MqttPassword2 <NODE1_MQTT_PASSWORD>` separately, then set the numeric laptop
IPv4, `MqttPort 8883`, topic, client ID and `TelePeriod 10`.
Each credential setter restarts the board; wait for it to boot before the next line.
Never send credentials in `Backlog`, which splits at `;`.

In the pinned Tasmota v16.0.0 source (`xdrv_02_9_mqtt.ino`, `CmndMqttPassword`),
`MqttPassword <value>` echoes the password in the console result and in the
MQTT command result if connected. `MqttPassword2 <value>` writes the same
setting but masks both results. It does **not** mask the serial input log:
disable forwarding as shown in step 5, provision privately, and do not save
the transcript.

`MqttClient lab_node1` fixes the fallback topic so a replacement board uses
the same ACL. With the pinned defaults for `FullTopic`, command prefix and
`GroupTopic`, the board subscribes to `cmnd/lab_node1/#`, `cmnd/tasmotas/#`
and `cmnd/lab_node1_fb/#`. Keep those settings (and no extra group topics)
when reusing a board. No demo account can publish to these command topics.

The firmware requests a `STATE` and `SENSOR` publish approximately every 5 s;
`TelePeriod 10` remains the fallback. A `SENSOR` message includes the smoke
`Fire` object even when the AHT is missing. On an already-provisioned board,
clear the old rule using two separate console lines to prevent double publishes:

```text
Rule1 0
Rule1 "
```

Confirm that `SENSOR` messages appear about every 5 s.

### Warm-up

The smoke channel is held invalid for five minutes after every boot. An empty
sampling batch (all ten reads failed or returned zero) reports
`"smokeFault":"invalid"` even during warm-up, and is treated as possible sensor
power loss: when the signal returns, the five-minute warm-up restarts from that
moment. Expect `"smokeFault":"warming"` and no `smoke` value while the window
runs; do not compare readings, thresholds or alarms against a baseline before
the window ends. A floating input does not restart the window: after a known
sensor power interruption, power-cycle the board once the sensor is restored
and let the full window run again. Rewire with the power off.

### TLS and reconnects

The pinned ESP32 BearSSL client uses TLS 1.2 on port 8883 and skips broker
certificate verification. MQTT can connect before the clock synchronizes.
Someone on the hotspot who impersonates the broker can read the board
passwords and the ESP-NOW pairing keys; passive sniffing sees only TLS. Keep
the hotspot isolated with a strong WPA2 password.
The firmware image can be reused after a broker certificate replacement or a
hotspot address change. After an address change, update the hotspot listener
per the [gateway setup](../gateway/README.md) and set `MqttHost <LAPTOP_IP>`
on the board.

Stored TLS-off, fingerprint and port settings cannot downgrade this image.
It forces port 8883 at startup and skips a connection if the configured port
differs, the host is anything other than a numeric IPv4 address, or the
`node1` login is missing or incomplete. Leave MQTT enabled (`SetOption3 1`).
Give the laptop a static or DHCP-reserved IPv4 on the hotspot.

Reconnects retry with a fixed `MQTT_RETRY_SECS` countdown (10 s). Timeouts
are a 1000 ms TCP connect timeout, a 2000 ms BearSSL loop timeout and a 1 s
MQTT socket timeout. These synchronous waits can introduce jitter. On hardware, measure time to first accepted frame, frame count and longest gap
while the broker is unreachable and again after it returns. Use the capture and
comparison rules in section 9 and the physical acceptance rows in section 10
before tuning timeouts.

### Enroll and verify the encrypted peer

Node 1 pairs directly with the production Node 2 over encrypted ESP-NOW. Use a
supervised acceptance setup with a fixed 2.4 GHz channel. Start the local broker
and gateway, provision Node 2 with its `node2` login
([setup guide step 10a](03-setup-guide.md#10a-ap-setup-no-serial)), and verify
both station MACs against the physical boards. Follow the
[gateway pairing runbook](../gateway/README.md#esp-now-pairing) and
[setup guide section 11](03-setup-guide.md#11-esp-now-pairing-and-hardware-acceptance) for the direct pairing. The hotspot
can be offline while the local broker is available. An empty sender logs
`FIR: unpaired` and sends no radio frames. Sensor reporting remains independent
of pairing.

From `gateway/`, run `python pairing.py status`. Check both recent stations,
then run `python pairing.py approve --channel N` with the actual AP channel
(1–13). Review the prompt locally. Approval applies to both roles. Wait for
both states to reach `active` and for both stations to report the approved
generation in fresh hellos. Check fresh, distinct v1 frames on Node 2, then run
`python pairing.py confirm`. An ACK alone cannot prove delivery.

Node 1 uses a clean MQTT session over TLS. It subscribes only to its own
`lab/pair/v1/node1/config` for enrollment and publishes non-retained QoS 0
`hello` and `ack` under that prefix. The existing command subscriptions are
separate. A fresh nonce goes out on connection and after 2, 4, 8, 16 and
then every 20 seconds, including while active. The advertised generation is
the active one, initially zero. The gateway sends compact JSON. The driver
consumes pairing traffic before logging, command dispatch and rules. Never
inspect config with a monitor, enable packet dumps or forward pairing data.

### Channel policy

- While associated, both boards use the AP's current channel. The sender
  registers the peer with channel 0 so the peer follows the station; never force
  a different channel while associated.
- Between bounded reconnect scans a disconnected sender returns to the approved
  fallback channel stored with the pair. Node 2 gives it 3 s of dwell on
  that channel. A changed AP channel is a separate test; it is not corrected by
  forcing the sender.
- The channel comes from gateway approval (`approve --channel N` / `rotate
  --channel N`), not from a console command. A missing AP and a stopped broker
  are different tests: the first changes the channel path, the second does not.

### Interruption, rotation and revocation

- Staging commits and reads back a single NVS blob in the `firepair` namespace.
  Activation promotes the staged pair and keeps the previous active pair only
  for same-peer rotation. On reboot only a valid active pair starts encrypted
  unicast when the station radio starts, even without association, time or MQTT.
  The radio follows the AP while joined and uses the approved channel between
  reconnect scans. No automatic rollback occurs.
- After interrupted staging or activation, restore MQTT over TLS and the original
  gateway journal. Allow fresh hellos to resume that generation. A split pair
  stays unconfirmed. `FIR: pairing storage fault` distinguishes open, read, write
  and readback failures from `FIR: unpaired`. After an uncertain flash write,
  reboot before retrying. If storage remains unreadable, isolate the board and
  reprovision from clean flash after preserving private setup information. Never restore stale
  keys from an old backup. For supervised rollback to trusted hardware, use a
  new approved generation and verify delivery again. For a lost gateway journal
  and a stranded staged generation, follow
  [gateway recovery](../gateway/README.md#esp-now-pairing).
- Before replacing a board, revoke its login, disconnect its broker session and
  isolate it. Issue fresh credentials, verify the replacement MAC and surviving
  station with `status`, then run `python pairing.py rotate --channel N`.
  Use rotation also after reset of an enrolled board or to change the fallback
  channel. Both radio keys change without rebuilding the survivor. Repeat the
  active-state and delivery checks before confirming. Verify that the retired
  peer fails.
- Broker revocation cannot erase an offline radio or its keys. Securely erase
  retired boards and old backups under operator control. A Tasmota settings
  dump excludes this journal, but physical flash access can expose current,
  staged and previous keys as well as Wi-Fi and MQTT credentials. Protect the
  boards and gateway journal. Do not rely on a settings reset to erase NVS.

Run the [host checks](../hw/tasmota/tests/fire-pair-test.cpp) from the repo root
with `c++ -std=c++17 hw/tasmota/tests/fire-pair-test.cpp -o /tmp/fire-pair-test && /tmp/fire-pair-test`.
These exercise the [parser and journal](../hw/tasmota/fire-pair.h) with an
anonymous file. The snapshot encoder and warm-up rules have their own host
check in `hw/tasmota/tests/fire-snapshot-test.cpp`; it includes the patched
`fire-snapshot.h`, so compile it with asserts enabled and
`-I "$TASMOTA_SRC/tasmota/tasmota_xx2c_global"` after applying the sender
patch. Test actual NVS power cuts, wrong credentials, recovery, offline boots
and Node 2 delivery separately on hardware.

## 8. Wire and MQTT contracts

The radio frame and the MQTT `SENSOR` object carry the same snapshot. Values
below illustrate the schema; they are not measurements.

### One snapshot, two transports

- The node captures a snapshot once per second: smoke average, latest valid AHT
  values, validity, measurement times and identifiers, taken together. Radio
  sends the latest snapshot every second even when a sensor is unavailable.
- `seq` advances once per snapshot capture, not per send attempt. A missed frame
  is replaced by the next snapshot, so the receiver sees gaps and MQTT can skip
  `seq` values. Never assume every `seq` reaches either transport.
- `ms` and `ahtMs` are the sender's monotonic milliseconds, not Unix time.
  `ahtMs` changes only when a conversion succeeds; a repeated `ahtMs` is not a
  new temperature. The AHT driver starts a conversion every 5 s and reads it on
  the next tick, so fresh values arrive at that cadence without a second reader.
  A short read or a busy result is a failed sample and does not refresh `ahtMs`;
  values hard-expire 30 s after the last success.
- `boot` is eight random lowercase hexadecimal digits generated at boot. A new
  boot resets history; late frames from the previous boot are rejected.

Radio frame (at most 250 bytes UTF-8, no terminating NUL):

```json
{"v":1,"boot":"7ab032cf","seq":42,"ms":42000,"smoke":420,"ahtMs":40000,"temperature":31.50,"humidity":55.00}
```

An unavailable smoke channel replaces `smoke` with `smokeFault` on both
transports. The radio frame may omit `ahtMs`, `temperature` and `humidity`.

### MQTT contract for the gateway

This is the contract the gateway must implement; it does not need to know how
the node is configured. See section 10 for the bench acceptance that exercises
it and [`../hw/hardware_docs/calibration/README.txt`](../hw/hardware_docs/calibration/README.txt)
for the threshold record.

- **Subscribe to `tele/lab_node1/SENSOR` exactly.** Do not subscribe to
  `tele/+/SENSOR`: the gateway expects measurements from this node only.
- **Subscribe to `tele/lab_node1/LWT`** for connection status. The payload is
  retained `Online` or `Offline`; `Offline` arrives when the broker detects an
  ungraceful disconnect.
- **Payload of `tele/lab_node1/SENSOR`** — capture the real one from hardware:

```text
TO CAPTURE ON HARDWARE

Record one complete SENSOR line from the authenticated subscription in section 9.
Expected shape: a Time field, a nested Fire object (below), and, while the AHT
sample is fresh, one sensor object whose key names the driver and address, that
object holding Temperature and Humidity, plus a TempUnit field. The sensor
object key for this driver is NOT verified, so do not rely on its name.
```

MQTT `Fire` object, appended to every `SENSOR` message:

```json
"Fire":{"v":1,"boot":"7ab032cf","seq":42,"ms":42000,"smoke":420,"ahtMs":40000}
```

- Smoke is sourced only from `Fire.smoke`, independently of AHT. The MQTT
  `Fire` object does not repeat temperature or humidity; the driver object
  carries them and must be aligned with the same `ahtMs` snapshot.
- `ahtMs` is omitted when no AHT sample is fresh. `smoke` is omitted and one of
  `"smokeFault":"warming"`, `"invalid"` or `"saturated"` is present instead.
  An over-range signal is a fault that needs attention, not an all-clear, and a
  detected fault is not the same condition as loss of radio contact.
- **SENSOR keeps publishing without AHT.** The `Fire` object is appended
  during normal sensor serialization, so a message arrives roughly every 5 s
  even when the AHT is unplugged or stale. Tasmota does not stop `SENSOR`
  because the temperature driver has nothing fresh to add. `STATE` and LWT
  traffic is unaffected. A message with no driver object does not mean the node
  is offline; it means no fresh temperature sample exists.
- **Fresh readings only.** `Temperature` and `Humidity` appear only for a
  complete sample taken within the last 30 s. After 30 s without a valid
  sample, the driver object disappears and the node keeps sending `Fire`
  alone. A repeated `ahtMs` is not a new measurement. `LWT` stays `Online`.
- **Parsing rule (gateway side).** Parse the JSON, then read `Temperature`
  and `Humidity` from the **first object other than `Global` that contains a
  `Temperature` member**. `Global` is a reserved object that Tasmota fills
  with its cached temperature, humidity and pressure when `SetOption2` is 1
  on a board; ignore it even if it is the only object with a `Temperature`,
  because its values can be up to five minutes old. Provisioning sets
  `SetOption2 0`, and 0 is the firmware default, but the gateway must not
  depend on it. Do not hard-code the sensor object key (`AHT2X`,
  `AHT2X-0x38` or another variant are all possible).
- **No `Temperature` for more than 30 s is a sensor fault.** When no
  `SENSOR` message carrying `Temperature` has arrived for more than 30 s,
  raise a temperature fault for the node. This covers both a missing driver
  object and a message that carries `Fire` alone. Do not repeat, interpolate
  or zero-fill the last value, and do not report it as a normal reading. A
  reading that returns ends the fault; nothing needs to be reset. Keep this
  separate from a smoke fault and from radio loss.
- `TempUnit` is `C` when present; treat a message with any other unit as
  malformed rather than converting it silently. A smoke-only message has no
  `TempUnit` and must still be accepted for its `Fire` object.

## 9. Verification from the laptop

Use the TLS monitor command in the [gateway setup](../gateway/README.md).
Set `LOCAL_MQTT_HOST` to the laptop Wi-Fi IPv4 and use port 8883. To capture
both `tele/lab_node1/SENSOR` and `tele/lab_node1/LWT`, pass
`[("tele/lab_node1/SENSOR", 0), ("tele/lab_node1/LWT", 0)]` as the argument
to `c.subscribe`. Keep the password out of command-line arguments and shell
history. A loopback-only listener supports local client checks at `127.0.0.1`
and excludes board traffic.

Expected:

- one retained `tele/lab_node1/LWT Online` right after subscribing, then no
  `Offline` while the board stays powered;
- a `tele/lab_node1/SENSOR` message every 5 s; in steady state the interval
  stays inside the current T12 window of 4–7 s, and a gap of 5 s or more is
  recorded as a missed tick;
- plausible room values, about 20–35 °C; the five-minute warm-up gates only the
  smoke channel, not temperature or humidity;
- a `Fire` object with an integer `smoke` value in mV, or a `smokeFault`,
  never a zero or last-known substitute.

Access control is part of the acceptance run, not an optional hardening:
an MQTT subscription without credentials must be refused, and the `monitor` login
must fail to publish to any node topic (its ACL grants reads only). These are
checks to perform on the real broker with the real hotspots, not claims about
the shipped configuration.

**Do not log or commit `tele/lab_node1/STATE`.** That message carries the
hotspot SSID and BSSID, and this repository is public. If you need to watch it
while debugging, do it on screen only, and never redirect it to a file under
the repository. Note also that `*.log` is gitignored while plain `.txt` is not;
keep captured evidence out of both unless it is sanitized.

Keep a timestamped capture of that output as evidence for the acceptance run.
Capture Node 2's sanitized receiver records from its serial output at the same
time. Compare the two by `(boot, seq)` with
`python3 hw/firmware/tools/compare_rx_mqtt.py --rx <node2-records.ndjson> --mqtt <sensor.ndjson>`,
and read the result with these rules:

- The radio sends every second and MQTT every five. The peer therefore has
  extra frames by design. Match only snapshots that were actually published to
  MQTT, and count unmatched radio frames separately from missed publications.
- On the MQTT side, exclude `Global` and read smoke only from `Fire`; the
  receiver record's `ahtNew` marks a distinct conversion, and a repeated `ahtMs` does
  not.
- Smoke has no tolerance and is compared exactly. AHT is compared within half a
  display step. Acceptance needs three distinct AHT conversions across three
  healthy five-second publications on both sides, before and after a broker
  outage. During the outage, prove sampling only from Node 2's receiver
  records; missing MQTT traffic is not evidence of a stopped sensor.

`python3 hw/firmware/tools/compare_rx_mqtt.py --self-test` checks the
comparison itself and needs no hardware.

## 10. Bench acceptance

Use [Node 2's cumulative `stats` counters](03-setup-guide.md#11-esp-now-pairing-and-hardware-acceptance) for frame rates and gaps. Use individual `rx` lines only for matching payloads; a slow serial reader can lose lines.

These are supervised physical tests, not firmware image tests. Run them after
Node 1 and Node 2 are provisioned and paired directly as in
[setup guide section 11](03-setup-guide.md#11-esp-now-pairing-and-hardware-acceptance), with the laptop broker up. Node 1
carries both sensors; Node 2 drives only the buzzer and LED. Power down before
rewiring and restore the previous wiring before either board returns to service.
No row is a pass until it is recorded here.

Record the identity of the build that is actually flashed before starting:

| Item | Value |
|---|---|
| Board #1 revision and verified header labels | NOT RECORDED |
| `tasmota32s3.factory.bin` SHA-256 | NOT RECORDED |
| `aht2x-fresh-sample.patch` SHA-256 | NOT RECORDED |
| `firealarm-node.patch` SHA-256 | NOT RECORDED |
| `mqtt-tls.patch` SHA-256 | NOT RECORDED |
| `FIRE_ADC_GPIO` used | NOT RECORDED |
| Calibration and threshold record | [`../hw/hardware_docs/calibration/README.txt`](../hw/hardware_docs/calibration/README.txt), no measurements yet |

Record a row as passed only when its required evidence is observed. Record
timestamps and outcomes here; never credentials, keys or private MAC material.
Repeat the radio rows with both sensors active. Check sampling during outages
from Node 2's receiver records, not from missing MQTT traffic.

| Test | Required evidence | Result |
|---|---|---|
| First frame after radio readiness | First accepted peer frame within 10 s of radio readiness (design checklist target); record the measured delay | NOT RUN |
| Healthy after warm-up, five minutes | `I2CScan` finds `0x38`; no resets; at least 57 accepted peer frames per 60 s and no gap of 5 s or longer in each minute; MQTT intervals inside 4–7 s; at least 10 snapshots matched across both transports | NOT RUN |
| AHT fails or is unplugged | No new `ahtMs`; stale temperature and humidity disappear by the first publication at or after 30 s; smoke stays live with no `TempUnit`; record whether reconnection needs a reboot | NOT RUN |
| ADC invalid, warming or saturated | No false zero or stale mV; AHT continues; a valid fresh sample returns after recovery and five-minute warm-up; `smokeFault` names the condition | NOT RUN |
| Broker stopped, laptop powered off, hotspot up | Peer delivery continues for 60 s; restore the broker, observe fresh MQTT and no replay burst | NOT RUN |
| AP off, cold start without AP, AP returns on another channel | Steady-state targets met; maximum gaps, fault indications and reacquisition times logged; both paths recover within 30 s of AP and broker availability without reboot | NOT RUN |
| Sender reset, peer off, incorrect key | New boot identity after reset, no stale readings during warm-up; a dead peer does not block MQTT; wrong-key frames never reach the application | NOT RUN |
| Cold boot on an offline hotspot with the broker stopped | Paired boards load their pairing from flash and keep encrypted radio running. Telemetry resumes over TLS on port 8883 when the broker returns, even before clock synchronization | NOT RUN |

### Threshold evidence

Record the smoke threshold in the calibration file, not here. It must be a
measured mV value agreed with the Arduino firmware and the T12 rule chain;
`400 mV` in `hw/firmware/include/config.h` and
`CoreIOT/fire_alarm_detection.json` is provisional and must not be described as
measured. The driver reports the average of up to ten valid readings, excludes
failed and zero reads, and flags saturation at raw `4095` or about `3100 mV` at
12 dB attenuation (`ADC_ATTEN_DB_12` in the Tasmota driver, `ADC_11db` in the
Arduino core, which is the same setting). Do not convert to ppm and do not
treat clipping as clean air. A bench voltage injection proves the electronics
only; sensor sensitivity needs an approved stimulus.

### Evidence gaps

These are open at this revision; none is a pass:

- Header labels and GPIO numbers are still "TO VERIFY" in the pin map.
- No verified `FIRE_ADC_GPIO`; the accepted build was exercised with a
  disposable compile-only pin, not a board measurement.
- The AHT sensor object key in `SENSOR` is still unverified.
- No calibration baseline, controlled readings, peak, recovery or clipping
  measurement exists.
- No flashed-image hash or capture pair has been recorded.
- All rows above, and Node 2's pairing, cold-boot, rotation and
  replacement checks, remain unrun on hardware.
- A disconnected analogue input can float into a plausible range. Until a
  hardware diagnostic distinguishes that from a real signal, do not claim
  cable-fault detection.
- T12 still applies the provisional threshold and the current chain's
  partial-record behaviour is pending; no cloud threshold is verified.

### Outage and recovery checks

Stop the broker and power the laptop off while the hotspot stays up: Node 2
must keep recording accepted frames for 60 s, and new AHT conversions
must appear on Node 2 alone. Restore the broker: fresh MQTT data arrives with
no backlog burst, because the node has no replay queue. With the AP off, cold
boot both boards: the encrypted pair loads from flash, and both paths must
recover within 30 s of the AP and broker returning without a reboot. MQTT
reconnects over TLS on port 8883. A missing AP and a stopped broker are different
tests and must be recorded separately.

### Rollback

If any row fails, stop the demonstration. Power down and do not put either board
into service. Restore the previous known-good wiring and a matched firmware,
configuration and gateway set. Keep the broker on TLS port 8883 and never mix an
old smoke-on-Node-2 layout or plaintext MQTT with this build. For a failed pair,
use the [gateway pairing recovery](../gateway/README.md#esp-now-pairing); never
restore old keys. Verify fresh smoke, temperature and the local fallback before
resuming. Never report an untested fallback as operational.

## 11. Optional serial provisioning for private settings

The primary provisioning path is the custom `FireAlarm-Node1-xxxxxx` AP portal
in section 4, following [setup guide step 10a](03-setup-guide.md#10a-ap-setup-no-serial).
Do not use a stock Tasmota AP flow. The serial console is optional when you
prefer private USB provisioning or need settings the portal does not cover.

Serial provisioning keeps the password off the air, but not out of sight:
Tasmota logs every command typed into the serial console at INFO level before
it runs the command, so the USB terminal shows the password line in clear text
and no log setting switches that off. If you choose the serial route, use USB
on a laptop that only you can see.

Open the USB serial console at 115200 baud and send command 1 in
[`../hw/tasmota/setup-commands.txt`](../hw/tasmota/setup-commands.txt), one
line at a time. A board that is already on Wi-Fi or MQTT needs the first line,
because its web console log shows the same serial input (it is on at INFO by
default, with no web password), and an enabled MQTT log or remote syslog
forwards it. Level 0 turns a log off; the setting is saved and stays off across
the restart.

```text
Backlog WebLog 0; MqttLog 0; SysLog 0    (only on a board that is already connected)
SSID1 <SSID>
Password3 <PASSWORD>
WebLog 2                                 (after the restart, only if you sent the first line)
```

Two separate lines, not one `Backlog`: `Backlog` splits on `;` and would cut a
password that contains one. `Password3` writes Wi-Fi slot 1 exactly like
`Password1`, but the reply is `{"Password1":"****"}`; `Password1` echoes the
password, and on a board that is already connected Tasmota publishes every
command result on `stat/<topic>/RESULT`, serial commands included, so the
plaintext would reach the broker. A password of four characters or fewer is not
stored at all (`CmndPassword` needs more than four bytes); if the board stays on
the AP after the restart, check that length first.

**The board may restart after either Wi-Fi line.** `SSID1` and `Password3`
each set the restart flag, and the board saves its settings and restarts a
moment later. When the console stops answering after `SSID1`, wait a few
seconds for the board to boot, open the USB serial console again at 115200
baud (reconnect the port if it disappeared), and send `Password3`. After
`Password3` the board restarts and joins the network.

Section 4's open access point is the primary route and works without a serial
cable. The deploy script instead sends the settings as a single
`FireProvision {json}` line on the USB or serial console; it writes Wi-Fi,
broker host, login and password together and restarts into production mode.
A rejected or refused command changes nothing, and MQTT, the web console and
rules get `refused`. The maximum line length, replies and the `SerialSend`
warning are in the [FireProvision contract](../hw/firmware/README.md#fireprovision-contract).
Either route stores the credentials in the device's flash. Never put
them in a tracked file, and never commit a Tasmota config backup (`.dmp`),
which contains credentials. A hotspot that is 2.4 GHz only is fine; the
ESP32-S3 has no 5 GHz radio.

## 12. Troubleshooting and fallback routes

| Symptom | Response |
|---|---|
| `build.sh` refuses with "has local changes" | The cached checkout is no longer the pinned tree: a file other than the patched driver was edited, or an untracked file was left in it. Delete both caches (section 2) and build again; do not keep local edits in the cache. The script reverses the kit patches first. |
| `build.sh` refuses with "git-ignored files that change the build" | A configuration file that this script does not write is in the cache, for example an edited `platformio_tasmota_cenv.ini` or a stray root `*.ini`. Remove the files the script names, or replace `platformio_tasmota_cenv.ini` with the pinned `platformio_tasmota_cenv_sample.ini`, and build again. |
| Build fails or board boot-loops | Check the pinned checkout and PlatformIO build log. Keep the verified kit image and do not provision credentials on a stock image. |
| `I2CScan` answers `Error`, every GPIO is `None` | Settings were created without the I2C pins. Send `Backlog Gpio11 640; Gpio12 608` (section 5) and wait for the restart. |
| `0x38` found, main page empty | `I2CDriver43 1`, and confirm the Information page reads `firealarm`. If the reading is implausible, check the wiring: GND first, then 3.3 V, then SDA/SCL, with SDA and SCL not swapped. |
| `LWT Offline` and MQTT reconnect logs after the laptop moves | The hotspot gave the laptop a new address. Update the listener binding and `MqttHost` as described in section 7. |
| No `SENSOR` at all, console shows `MQT: ... failed` | Check that the broker is running with [`../gateway/mosquitto.conf`](../gateway/mosquitto.conf), `MqttPort` is `8883`, and the board has the `node1` login. Do not re-enter the password with the unmasked command. If there is no console line at all, Node 1 skipped the attempt silently: check that `MqttHost` is a numeric IPv4 address, `MqttPort` is `8883`, `MqttUser` is `node1` and the password is not empty. |
| Messages at 10 s, not 5 s | Verify the board is running the current custom firmware and MQTT is connected; check for loop delays and confirm `TelePeriod` is not disabled. |

## 13. Security notes

- Node 1's Tasmota web page has no password, by decision; anyone on the hotspot
  can change its Wi-Fi and broker settings there. See
  [section 4](#4-wi-fi-setup-via-the-ap-portal) and keep the hotspot private
  with a strong password.
- TLS encrypts traffic against passive capture. A device on the hotspot can
  impersonate the broker and read the board passwords and ESP-NOW pairing
  keys. Keep the hotspot isolated and use a strong WPA2 password.
- MQTT TLS does not protect the HTTP web console. Restrict management access
  on the hotspot and use private USB for provisioning. Keep the broker bound
  only to the intended interfaces per [gateway setup](../gateway/README.md).
- Do not commit `STATE` captures, config backups (`.dmp`), Wi-Fi or MQTT
  credentials, or the real `<LAPTOP_IP>`.
- The image SHA-256 is a build fingerprint, not a signature. Record it so a
  flashed binary can be matched to a build log; it does not prove provenance,
  because Tasmota does not sign the factory image.
