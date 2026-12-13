# Temperature node: custom Tasmota build and MQTT contract

Board #1 publishes room temperature and humidity to the laptop broker every 5 s.
This guide covers the build, the flash, the on-device configuration, and the MQTT
contract that the gateway depends on.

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

The build clones Tasmota into a cache outside this repository (`$HOME/.cache/firealarm-tasmota`,
override with `TASMOTA_SRC`), checks the checkout, and builds one environment.

| Item | Value |
|---|---|
| Tasmota release tag | `v16.0.0` |
| Pinned commit SHA | `1c2173927cdf1be61759bcc3b064b9511a18e5d7` |
| Environment | `tasmota32s3` |
| Output | `hw/tasmota/dist/tasmota32s3.factory.bin` (created by the build; `dist/` is gitignored) |

Run from the repository root:

```sh
./hw/tasmota/build.sh
```

Two caches, both outside this repository:

| Directory | Default | Contents |
|---|---|---|
| `TASMOTA_SRC` | `$HOME/.cache/firealarm-tasmota` | Git checkout at the pinned tag |
| `TASMOTA_PIO_CORE` | `$HOME/.cache/firealarm-tasmota-pio-core` | PlatformIO core and the ESP32 toolchain (several GB) |

The first run downloads the toolchain into `TASMOTA_PIO_CORE` and takes several
minutes; later runs reuse it. The core lives outside the checkout so that a stale
or edited tool package never shows up as part of the pinned Tasmota tree. Runs
that still have the old `$TASMOTA_SRC/.pio-core` are moved to the new directory
once instead of downloading again.

The script refuses to build, and prints what to delete, when:

- the checkout is not at the pinned SHA — `rm -rf "$HOME/.cache/firealarm-tasmota"`;
- after the driver patch (below) is reversed, `git -C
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

One tracked file differs from the pinned tree on purpose: the build applies
[`../hw/tasmota/patches/aht2x-fresh-sample.patch`](../hw/tasmota/patches/aht2x-fresh-sample.patch)
to the AHT2x driver (`xsns_63_aht1x.ino`) after the clean-tree check. The
patch makes the driver accept a measurement only when all six I²C bytes arrive,
the sensor reports the conversion as complete and the values are plausible, and
publish `Temperature` and `Humidity` only while the last valid sample is
younger than 30 s (`AHT1X_FRESH_WINDOW`). The patch stays applied in the cache after the
build, so `git status` there shows that one file as modified; the next run
reverses it, checks the tree is otherwise pristine and applies it again.

Confirm in the build log that the override was compiled in. A line containing
this text must appear:

```text
firealarm build: AHT2x driver enabled, image string "firealarm"
```

On success the script prints the path, the SHA-256 of the image and of the
patch that went into it:

```text
firmware: .../hw/tasmota/dist/tasmota32s3.factory.bin
sha256:   <HASH>
patch:    .../hw/tasmota/patches/aht2x-fresh-sample.patch
sha256:   <PATCH_HASH>
```

Tasmota embeds its build time, so **the factory image SHA-256 changes on every
rebuild**. Record the hash printed by the build you actually flash, not one from
another run:

| Built at (date) | SHA-256 of `tasmota32s3.factory.bin` |
|---|---|
| TO RECORD AFTER BUILD | TO RECORD AFTER BUILD |

If the build fails, follow section 11 before changing anything.

## 3. Flash over native USB

Connect the board's native USB port (not a UART adapter), then flash the
factory image at offset `0x0`:

```sh
python3 -m esptool --chip esp32s3 --port <PORT> write_flash 0x0 \
  hw/tasmota/dist/tasmota32s3.factory.bin
```

`<PORT>` is `/dev/cu.usbmodem*` on macOS and `COM*` on Windows. Use an esptool
new enough to know the ESP32-S3.

Alternatives, both documented by Tasmota: the web installer, or
`pio run -t upload -e tasmota32s3` from inside the Tasmota checkout (the tree
already has the override files copied in).

If no port appears, unplug the board, **hold the BOOT button**, plug the USB
cable back in, and release it once the port shows up. Keep holding BOOT through
the whole upload only if the connection drops.

After flashing, power-cycle the board. The first boot has no Wi-Fi configured
and starts its own access point.

## 4. Wi-Fi setup via the AP portal

On first boot the board raises an open access point named `tasmota-XXXXXX`.
Join it, open `http://192.168.4.1`, select the hotspot, and enter its password.
The board reboots and joins the network.

Do this where nobody else is watching: the access point is unencrypted, and
anyone can connect while it is up. Section 10 gives the better route.

## 5. I2C pin assignment

The design candidate is SDA on `GPIO11` and SCL on `GPIO12`. The header labels
on the YoloUNO silkscreen are not raw GPIO numbers, so confirm them first:
[`../hw/hardware_docs/pin_mapping/README.txt`](../hw/hardware_docs/pin_mapping/README.txt) lists the candidates and the
"TO VERIFY" lines that must be filled in from the board.

Web UI route: **Configuration → Configure Module**, set the SDA GPIO to
`I2C SDA` and the SCL GPIO to `I2C SCL`, then save. The board restarts.

Console route: run `GPIOs` to see the component names and their numeric IDs,
then send command 2 in [`../hw/tasmota/setup-commands.txt`](../hw/tasmota/setup-commands.txt) with those numbers.

Do not assign GPIO0, GPIO3, GPIO19, GPIO20, GPIO45, GPIO46, GPIO26–GPIO32 or
GPIO35–GPIO37; the pin map explains why.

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

## 7. MQTT and the 5 s rule

Create the `node1` login as described in [`../gateway/mosquitto.conf`](../gateway/mosquitto.conf).
Before starting or switching the broker to authenticated mode, send step 5 in
[`../hw/tasmota/setup-commands.txt`](../hw/tasmota/setup-commands.txt) over private USB serial:
disable log forwarding, send `MqttUser node1` and `MqttPassword2 <NODE1_MQTT_PASSWORD>` on
separate lines, then set the host, port, topic, client ID and `TelePeriod 10`.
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

`TelePeriod` accepts 10–3600 s, so it cannot be set to 5 s. Instead, a rule
re-arms its own 5 s timer, and on every tick it sends a bare `TelePeriod`, which
forces a `STATE` and `SENSOR` publish immediately:

```text
Rule1 ON System#Boot DO RuleTimer1 5 ENDON ON Rules#Timer=1 DO Backlog TelePeriod; RuleTimer1 5 ENDON
```

Send it, then `Rule1 1` to enable it, then **reboot or power-cycle the board**.
Enabling the rule does not start its timer: only the `System#Boot` trigger does,
and that fires at boot. Until the reboot, the node publishes at the 10 s
`TelePeriod` fallback. `TelePeriod 10` stays as the fallback cadence if the rule
is lost. After the reboot, confirm on the console that `SENSOR` messages appear
about every 5 s.

The broker address is the laptop's hotspot address and can change. When it
does, update it with `MqttHost <LAPTOP_IP>` over the console. That is a device
setting, not a firmware change; nothing in this repository patches a board's
host or credentials at run time.

## 8. MQTT contract for the gateway

This is the contract the gateway must implement; it does not need to know how
the node is configured.

- **Subscribe to `tele/lab_node1/SENSOR` exactly.** Do not subscribe to
  `tele/+/SENSOR`: the gateway expects measurements from this node only.
- **Subscribe to `tele/lab_node1/LWT`** for connection status. The payload is
  retained `Online` or `Offline`; `Offline` arrives when the broker detects an
  ungraceful disconnect.
- **Payload of `tele/lab_node1/SENSOR`** — capture the real one from hardware:

```text
TO CAPTURE ON HARDWARE

Record one complete SENSOR line from the authenticated subscription in section 9.

Expected shape: a Time field, exactly one sensor object whose key names the
driver and address, that object holding Temperature and Humidity, and a
TempUnit field. The sensor object key for this driver is NOT verified, so do
not rely on its name.
```

- **Fresh readings only.** The firmware publishes `Temperature` and
  `Humidity` only for a complete sample taken within the last 30 s. After 30 s
  without a valid sample, for example when the sensor is unplugged or its
  I²C bus fails, the node stops publishing `tele/lab_node1/SENSOR` entirely:
  Tasmota sends a `SENSOR` message only when a driver added sensor data, and
  this sensor is the only one. `STATE` messages and the `Online` LWT continue,
  so the node still looks online.
- **Parsing rule (gateway side).** Parse the JSON, then read `Temperature`
  and `Humidity` from the **first object other than `Global` that contains a
  `Temperature` member**. `Global` is a reserved object that Tasmota fills
  with its cached temperature, humidity and pressure when `SetOption2` is 1
  on a board; ignore it even if it is the only object with a `Temperature`,
  because its values can be up to five minutes old. Provisioning sets
  `SetOption2 0`, and 0 is the firmware default, but the gateway must not
  depend on it. Do not hard-code the sensor object key (`AHT2X`,
  `AHT2X-0x38` or another variant are all possible). A `SENSOR` message with
  no such object carries no reading; apply the timeout rule below to it.
- **No `Temperature` for more than 30 s is a sensor fault.** When no
  `SENSOR` message carrying `Temperature` has arrived for more than 30 s,
  raise a sensor fault for the node. This covers both a missing `SENSOR`
  message and a `SENSOR` message without a `Temperature`. Do not repeat,
  interpolate or zero-fill the last value, and do not report it as a normal
  reading. A reading that returns ends the fault; nothing needs to be reset.
- `TempUnit` is `C`; treat a message with any other unit as malformed rather
  than converting it silently.

## 9. Verification from the laptop

Using the `gateway` login (or optional read-only `monitor` login), subscribe
to the two topics the contract uses and to nothing else. Put the credentials
in the private `mosquitto_sub` client config (`-u` and `-P`, one option per
line, mode `600`, outside the repo) to keep the password out of process arguments.

```sh
mosquitto_sub -h <HOTSPOT_IP> -t tele/lab_node1/SENSOR -t tele/lab_node1/LWT -v
```

`<HOTSPOT_IP>` is the laptop's own Wi-Fi address on the phone hotspot (step 1
below), and the command runs after the trusted hotspot listener is enabled as
described there. The shipped config listens on loopback only, and a listener
bound to one address does not answer on another: before the hotspot listener
exists, use `-h 127.0.0.1`.

Expected:

- one retained `tele/lab_node1/LWT Online` right after subscribing, then no
  `Offline` while the board stays powered;
- a `tele/lab_node1/SENSOR` message roughly every 5 s, never more than 10 s
  apart;
- plausible room values, about 20–35 °C.

Access control is part of the acceptance run, not an optional hardening:
`mosquitto_sub` without credentials must be refused, and the `monitor` login
must fail to publish to any node topic (its ACL grants reads only). These are
checks to perform on the real broker with the real hotspots, not claims about
the shipped configuration.

### Broker listener: keep port 1883 on the hotspot

[`../gateway/mosquitto.conf`](../gateway/mosquitto.conf) ships with a default
listener on `127.0.0.1:1883`, password authentication and per-user ACLs. MQTT
here has no TLS. The boards reach the broker through a second listener that
must name the hotspot address; by default that line is commented, so port 1883
is reachable from no other host.

The laptop joins a phone hotspot, so its hotspot address is the address of its
Wi-Fi adapter, not of an adapter the laptop publishes itself.

1. Find the laptop's Wi-Fi IPv4 address on the hotspot.
   - macOS: **Wi-Fi** menu → **Wi-Fi Settings…** → **Details…** of the
     connected network → **TCP/IP** → **IP Address**. Shortcut:
     `ipconfig getifaddr en0`, when Wi-Fi is `en0`.
   - Windows: run `ipconfig` and read the **IPv4 Address** of the **Wi-Fi**
     adapter.
2. In `gateway/mosquitto.conf`, uncomment `listener 1883 <HOTSPOT_IP>` and
   fill in the address, keeping the loopback listener above it. The
   `allow_anonymous false`, `password_file` and `acl_file` options are global,
   so both listeners require the same logins and ACL; if `per_listener_settings`
   is ever set to `true`, those three options must follow every listener.
3. Restart the broker and confirm:
   `lsof -nP -iTCP:1883 -sTCP:LISTEN` shows `127.0.0.1:1883` and
   `<HOTSPOT_IP>:1883`, a client on the other network cannot connect, and a
   client on the hotspot without credentials is refused.
4. Use `-h <HOTSPOT_IP>` in every `mosquitto_sub` and `mosquitto_pub` on the
   laptop, section 9 included: a listener bound to one address does not answer
   on `127.0.0.1`.

The boards reach the broker through `MqttHost <LAPTOP_IP>`, so the hotspot
address is the one that has to be stable, not the laptop's address on other
networks.

**Do not log or commit `tele/lab_node1/STATE`.** That message carries the
hotspot SSID and BSSID, and this repository is public. If you need to watch it
while debugging, do it on screen only, and never redirect it to a file under
the repository. Note also that `*.log` is gitignored while plain `.txt` is not;
keep captured evidence out of both unless it is sanitized.

Keep a timestamped capture of that output as evidence for the acceptance run.

## 10. Wi-Fi provisioning: prefer the serial console

The serial console keeps the password off the air, but not out of sight:
Tasmota logs every command typed into the serial console at INFO level before
it runs the command, so the USB terminal shows the password line in clear text
and no log setting switches that off. Provision over USB on a laptop that only
you can see, and preferably before the board has any network connection.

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

The open access point in section 4 is the alternative when the serial console is
not available. It is equally functional and less private.

Either way the credentials stay in the device's flash. Never put them in a
tracked file, and never commit a Tasmota config backup (`.dmp`), which contains
credentials. A hotspot that is 2.4 GHz only is fine; the
ESP32-S3 has no 5 GHz radio.

## 11. Troubleshooting and fallback routes

| Symptom | Response |
|---|---|
| `build.sh` refuses with "has local changes" | The cached checkout is no longer the pinned tree: a file other than the patched driver was edited, or an untracked file was left in it. Delete both caches (section 2) and build again; do not keep local edits in the cache. The driver patch alone does not trip this check, because the script reverses it first. |
| `build.sh` refuses with "git-ignored files that change the build" | A configuration file that this script does not write is in the cache, for example an edited `platformio_tasmota_cenv.ini` or a stray root `*.ini`. Remove the files the script names, or replace `platformio_tasmota_cenv.ini` with the pinned `platformio_tasmota_cenv_sample.ini`, and build again. |
| `build.sh` exits non-zero (toolchain download, disk space, broken tag) | Retry on the previous stable tag: edit `TASMOTA_TAG` and `TASMOTA_SHA` together. If that also fails, build with TasmoCompiler (Docker, image pinned by digest) with "AHT2x" ticked. Last resort: a small Berry I2C driver for AHT20 on the stock `tasmota32s3` image, using the `wire` API and `json_append`. Record which route was used. |
| Build succeeds but the board boot-loops on USB | `python3 -m esptool --chip esp32s3 --port <PORT> erase_flash`, then reflash. If it persists, flash the stock ESP32-S3 image from the Tasmota web installer to tell a board fault from a build fault, then build the `qio_opi` S3 variant. |
| `0x38` found, main page empty | `I2CDriver43 1`, and confirm the Information page reads `firealarm`. If the reading is implausible, check the wiring: GND first, then 3.3 V, then SDA/SCL, with SDA and SCL not swapped. |
| `LWT Offline` and MQTT reconnect logs after the laptop moves | The hotspot gave the laptop a new address. Send `MqttHost <LAPTOP_IP>`. |
| No `SENSOR` at all, console shows `MQT: ... failed` | Check that the broker is running with [`../gateway/mosquitto.conf`](../gateway/mosquitto.conf), `MqttPort` is `1883`, and the board has the `node1` login. Do not re-enter the password with the unmasked command. |
| Messages at 10 s, not 5 s | The rule is disabled, was lost, or was enabled without a reboot. Send `Rule1 1`, reboot the board so `System#Boot` arms the timer, then check that `Rule1` prints the rule back. |

## 12. Security notes

- The Tasmota web UI is open on the hotspot. That is acceptable for the lab
  demo. Optionally set `WebPassword`, but keep the value out of the repository
  and out of any command transcript you commit.
- The broker authenticates each client and restricts topics. With no TLS, it
  is for the isolated hotspot only. When the laptop is also on another network,
  bind the listener to the hotspot address as the
  [broker subsection](#broker-listener-keep-port-1883-on-the-hotspot) of section 9
  describes.
- Do not commit `STATE` captures, config backups (`.dmp`), Wi-Fi or MQTT
  credentials, or the real `<LAPTOP_IP>`.
- The image SHA-256 is a build fingerprint, not a signature. Record it so a
  flashed binary can be matched to a build log; it does not prove provenance,
  because Tasmota does not sign the factory image.
