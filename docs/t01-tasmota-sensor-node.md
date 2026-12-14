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

Before building, follow [gateway setup](../gateway/README.md) to provision
the lab CA, broker certificate and logins. For initial setup from the repository
root, run `bash gateway/create-tls.sh <HOTSPOT_IP>` with the laptop's numeric
Wi-Fi IPv4. This generates the certificates and `gateway/tls/hotspot.conf`.
Omitting the address gives loopback only. Leave `mosquitto.conf` unchanged.
If receiving `gateway/tls/ca.crt` from the trusted lab operator, verify its
SHA-256 out of band. The build reads
only that single public PEM root. Never copy a CA or broker private key to
the kit. The build needs no peer header, station address, radio key or channel.
Keep earlier images, caches and private headers protected until retired, since
manual-pairing builds embedded the keys. Use a fresh checkout path when
switching from an older patch set.

Install PlatformIO and Python with `cryptography>=42`. The script defaults to
the Python beside `pio`. To use a separate environment, set `CA_PYTHON` to its
Python executable. Run from the repository root.

```sh
./hw/tasmota/build.sh
```

[lab-ca.py](../hw/tasmota/lab-ca.py) checks the self-signature, CA constraint,
current validity and RSA-2048 key, then writes the subject and public key as
a BearSSL anchor in `$TASMOTA_PIO_CORE/firealarm-lab-ca.h` via the build script.
The build host needs an accurate clock. Root replacement or expiry requires
provisioning a new root, rebuilding and reflashing. BearSSL uses the compiled
anchor directly and does not recheck the root's expiry on the board.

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
the sensor reports the conversion as complete and the values are plausible, and
publish `Temperature` and `Humidity` only while the last valid sample is
younger than 30 s (`AHT1X_FRESH_WINDOW`). The [radio patch](../hw/tasmota/patches/firealarm-node.patch) adds the
ESP-NOW driver and Wi-Fi handling. The [MQTT patch](../hw/tasmota/patches/mqtt-tls.patch)
restricts the built-in MQTT client to verified TLS. The next run reverses all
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

Use the kit image for the enrollment driver and the lab trust anchor.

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

Use the TLS listener and `node1` login from [gateway setup](../gateway/README.md).
Follow step 5 in [setup-commands.txt](../hw/tasmota/setup-commands.txt) over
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

### Trust, time and reconnects

The pinned ESP32 BearSSL client uses TLS 1.2 with the lab CA as its only MQTT
anchor. It checks the broker chain and validity and passes the exact numeric
`MqttHost` to BearSSL for name verification. Issue an RSA leaf signed with
SHA-256 containing the laptop IPv4 as **both a DNS SAN and an IP SAN**.
BearSSL matches the numeric DNS name. Laptop clients use the IP SAN.
After a hotspot IP change, follow the gateway rotation procedure, regenerate
the listener and both SANs, and set `MqttHost <LAPTOP_IP>`. The creation script
generates a new CA and discards its signing key. Rebuild and reflash after
rotation, including broker certificate expiry.

Stored TLS-off, fingerprint and port settings cannot downgrade this image.
It forces port 8883 at startup and skips connections on a different runtime
port, missing credentials, wrong user or invalid time. Leave MQTT enabled
(`SetOption3 1`). Check `Time` after boot. Give the laptop a static or DHCP-reserved
IPv4 on the hotspot. For offline operation, set `NtpServer1`, `NtpServer2` and
`NtpServer3` to numeric addresses of trusted local NTP servers on UDP 123 (repeat
the IP if there is only one) so no public DNS or NTP is needed. Without NTP the
cold-boot refusal gate must run first; for supervised time recovery send
`Time <UTC_UNIX_SECONDS>` privately over USB using current UTC from a trusted clock.
Send `Time 0` to resume NTP. BearSSL uses the later of UTC and the saved configuration
timestamp. Correct a future clock and save settings before retrying.

The node returns to the scheduler while waiting for time. Reconnects use
Tasmota backoff with a 300 ms TCP connect timeout, a 600 ms BearSSL loop
timeout and a 1 s MQTT socket timeout. These synchronous waits can introduce
jitter; none is an end-to-end outage bound. On hardware, measure time to first
valid frame, frame count and longest gap with time unavailable, broker unreachable,
wrong CA and name mismatch, then measure recovery with a valid broker. Use the
[Phase 1 radio gate](../plans/261214-0351-t01-tasmota-espnow-mqtt/phase-01-start.md#exit-gate)
before tuning timeouts. No failed check should lead to plaintext or fingerprint enrollment.

### Enroll and verify the encrypted peer

Keep smoke on Board #2 throughout the bench gate. Use an isolated supervised
bench with a fixed 2.4 GHz channel. Start the local broker and gateway, provision
the receiver with its own `bench_node2` login, and verify both station MACs
against the physical boards. The hotspot can be offline if local time and the
broker are available. An empty sender logs `FIR: unpaired` and sends no radio frames.
Sensor reporting remains independent of pairing.

From `gateway/`, run `python pairing.py status`. Check both recent stations,
then run `python pairing.py approve --channel N` with the actual AP channel
(1–13). Review the prompt locally. Approval applies to both roles. Wait for
both states to reach `active` and for both stations to report the approved
generation in fresh hellos. Check fresh, distinct v1 frames at the receiver,
then run `python pairing.py confirm`. An ACK alone cannot prove delivery.

Node1 uses a clean verified MQTT session. It subscribes only to its own
`lab/pair/v1/node1/config` for enrollment and publishes non-retained QoS 0
`hello` and `ack` under that prefix. The existing command subscriptions are
separate. A fresh nonce goes out on connection and after 2, 4, 8, 16 and
then every 20 seconds, including while active. The advertised generation is
the active one, initially zero. The gateway sends compact JSON. The driver
consumes pairing traffic before logging, command dispatch and rules. Never
inspect config with a monitor, enable packet dumps or forward pairing data.

### Interruption, rotation and revocation

- Staging commits and reads back a single NVS blob in the `firepair` namespace.
  Activation promotes the staged pair and keeps the previous active pair only
  for same-peer rotation. On reboot only a valid active pair starts encrypted
  unicast when the station radio starts, even without association, time or MQTT.
  The radio follows the AP while joined and uses the approved channel between
  reconnect scans. No automatic rollback occurs.
- After interrupted staging or activation, restore verified MQTT and the original
  gateway journal. Allow fresh hellos to resume that generation. A split pair
  stays unconfirmed. `FIR: pairing storage fault` distinguishes open, read, write
  and readback failures from `FIR: unpaired`. After an uncertain flash write,
  reboot before retrying. If storage remains unreadable, isolate the board and
  reprovision from clean flash after preserving private setup information. Never restore stale
  keys from an old backup. For supervised rollback to trusted hardware, use a
  new approved generation and verify delivery again. For a lost gateway journal
  and a stranded staged generation, follow [gateway recovery](../gateway/README.md#esp-now-bench-pairing-phase-15).
- Before replacing a board, revoke its login, disconnect its broker session and
  isolate it. Issue fresh credentials, verify the replacement MAC and surviving
  station with `status`, then run `python pairing.py rotate --channel N`.
  Use rotation also after reset of an enrolled board or to change the fallback
  channel. Both radio keys change without rebuilding the survivor. Repeat the
  active-state and receiver checks before confirming. Verify that the retired
  peer fails and revoke `bench_node2` at cutover.
- Broker revocation cannot erase an offline radio or its keys. Securely erase
  retired boards and old backups under operator control. A Tasmota settings
  dump excludes this journal, but physical flash access can expose current,
  staged and previous keys as well as Wi-Fi and MQTT credentials. Protect the
  boards and gateway journal. Do not rely on a settings reset to erase NVS.

Run the [host checks](../hw/tasmota/tests/fire-pair-test.cpp) from the repo root
with `c++ -std=c++17 hw/tasmota/tests/fire-pair-test.cpp -o /tmp/fire-pair-test && /tmp/fire-pair-test`.
These exercise the [parser and journal](../hw/tasmota/fire-pair.h) with an
anonymous file. Test actual NVS power cuts, wrong credentials, recovery,
offline boots and receiver delivery separately on hardware.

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
# From the repository root, replace <HOTSPOT_IP> first.
mosquitto_sub -p 8883 --cafile gateway/tls/ca.crt -h <HOTSPOT_IP> -t tele/lab_node1/SENSOR -t tele/lab_node1/LWT -v
```

Use the laptop Wi-Fi IPv4 bound by the broker on the trusted hotspot.
Follow [gateway setup](../gateway/README.md) for listener binding and certificate
issuance. A loopback-only listener supports local checks with `-h 127.0.0.1`
but cannot receive board traffic.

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
| `build.sh` refuses with "has local changes" | The cached checkout is no longer the pinned tree: a file other than the patched driver was edited, or an untracked file was left in it. Delete both caches (section 2) and build again; do not keep local edits in the cache. The script reverses the kit patches first. |
| `build.sh` refuses with "git-ignored files that change the build" | A configuration file that this script does not write is in the cache, for example an edited `platformio_tasmota_cenv.ini` or a stray root `*.ini`. Remove the files the script names, or replace `platformio_tasmota_cenv.ini` with the pinned `platformio_tasmota_cenv_sample.ini`, and build again. |
| Build fails or board boot-loops | Check the pinned checkout, Python dependency and public CA. Keep the verified kit image and do not provision credentials on a stock image. |
| `0x38` found, main page empty | `I2CDriver43 1`, and confirm the Information page reads `firealarm`. If the reading is implausible, check the wiring: GND first, then 3.3 V, then SDA/SCL, with SDA and SCL not swapped. |
| `LWT Offline` and MQTT reconnect logs after the laptop moves | The hotspot gave the laptop a new address. Follow section 7 for certificate rotation, reflashing on CA change and updating `MqttHost`. |
| No `SENSOR` at all, console shows `MQT: ... failed` | Check that the broker is running with [`../gateway/mosquitto.conf`](../gateway/mosquitto.conf), time and both SANs are correct, `MqttPort` is `8883`, and the board has the `node1` login. Do not re-enter the password with the unmasked command. |
| Messages at 10 s, not 5 s | The rule is disabled, was lost, or was enabled without a reboot. Send `Rule1 1`, reboot the board so `System#Boot` arms the timer, then check that `Rule1` prints the rule back. |

## 12. Security notes

- MQTT TLS does not protect the HTTP web console. Restrict management access
  on the hotspot and use private USB for provisioning. Keep the broker bound
  only to the intended interfaces per [gateway setup](../gateway/README.md).
- Do not commit `STATE` captures, config backups (`.dmp`), Wi-Fi or MQTT
  credentials, or the real `<LAPTOP_IP>`.
- The image SHA-256 is a build fingerprint, not a signature. Record it so a
  flashed binary can be matched to a build log; it does not prove provenance,
  because Tasmota does not sign the factory image.
