# Real-board setup and verification

## 1. What you are building

Node 1 reads temperature, humidity and smoke, sends encrypted ESP-NOW snapshots to Node 2, and publishes through MQTT TLS to the laptop broker. Node 2 controls a buzzer and LED ring; the gateway sends data to CoreIOT and serves the LAN dashboard. See the [system design](../firealarm-docs/HK261_IoT_System_Design_and_Plan.md). This is a course prototype, not a certified fire alarm; hardware acceptance and calibration are still open.

## 2. What you need

- Two YoloUNO ESP32-S3 boards, USB data cables and the sensors, outputs and wiring in the [bill of materials](../hw/hardware_docs/bill_of_materials/README.txt).
- An isolated 2.4 GHz hotspot and a laptop with Git, Bash, Mosquitto 2.x including `mosquitto_passwd`, Python 3.11+, OpenSSL 3+, PlatformIO, Node.js, npm and esptool with ESP32-S3 support. Docker is needed for the ACL acceptance test. Internet access is needed for downloads and CoreIOT.
- A CoreIOT tenant where you can create a gateway, import a rule chain and dashboard, and configure notifications.

Clone this repository and open a terminal at its root. Commands start there unless a step says otherwise. Keep each long-running process in a separate terminal.

## 3. Laptop and hotspot

Configure an isolated 2.4 GHz hotspot with a fixed channel from 1 to 13 and a strong WPA2 password. Assign the laptop a static or DHCP-reserved IPv4 on that network. Record the SSID, password, channel and IP privately; use them for the placeholders below. Connect the laptop to the hotspot.

## 4. Broker

From the repository root, substitute the recorded laptop address for `<HOTSPOT_IP>`:

```sh
bash gateway/create-tls.sh <HOTSPOT_IP>
mosquitto_passwd -c gateway/mosquitto.passwd gateway
mosquitto_passwd gateway/mosquitto.passwd node1
mosquitto_passwd gateway/mosquitto.passwd node2
mosquitto_passwd gateway/mosquitto.passwd bench_node2
mosquitto_passwd gateway/mosquitto.passwd monitor
chmod 600 gateway/mosquitto.passwd
mosquitto -c gateway/mosquitto.conf -v
```

Enter a separate password at each prompt. The `gateway`, `node1`, `bench_node2`, `node2` and `monitor` accounts serve the gateway, sensor, bench receiver, actuator and read-only check respectively. Use `-c` only for a new password file: it overwrites an existing one. Keep `gateway/mosquitto.passwd` and `gateway/tls/broker.key` private; the broker account must be able to read them.

In another terminal run `lsof -nP -iTCP:8883 -sTCP:LISTEN`, confirm no listener on 1883 and verify anonymous access is rejected. Once Node 1 publishes, use the read-only monitor command in the [broker guide](../gateway/README.md#broker-authentication-and-listener). Local TLS does not verify the broker certificate: a hotspot participant impersonating the broker could read passwords and pairing keys, although passive sniffing sees only TLS. Keep the hotspot isolated.

## 5. Gateway

In a new terminal at the repository root:

```sh
cd gateway
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

In `gateway/.env`, set `LOCAL_MQTT_USERNAME=gateway` and `LOCAL_MQTT_PASSWORD` to its password. Keep `LOCAL_MQTT_HOST=127.0.0.1`, `LOCAL_MQTT_PORT=8883`, the default child names and `ENABLE_BACKEND_BRIDGE=false`. Add the cloud token in the next step. Keep the API on loopback for the laptop dashboard; optionally set `GATEWAY_API_TOKEN` for POST requests. Keep this file private and out of git.

```sh
python main.py
```

Open `http://127.0.0.1:8000/api/health`. The API should respond, although the boards and cloud may be offline.

## 6. CoreIOT

Create a CoreIOT device with **Is gateway** enabled and obtain its token privately. Stop the gateway with Ctrl-C, set `COREIOT_GATEWAY_TOKEN` in `gateway/.env`, and restart `python main.py` from `gateway/`. The gateway creates child devices `Fire_Sensor_Test` and `Fire_Actuator_Test`; do not pre-create standalone devices with those names.

Create the notification template and target in the [CoreIOT guide](../CoreIOT/README.md#1-configure-coreiot). Import `CoreIOT/fire_alarm_detection.json` under **Rule chains**, select the template and target in `Notify Fire Alarm`, and save. In the existing Root Rule Chain add a Rule Chain node pointing to `Fire Alarm Detection`, connected from **Save Timeseries** `Success`; do not replace the root chain. Import `CoreIOT/lab_fire_alarm_system.json` under **Dashboards**. Its aliases use the child names above.

Without a token there is no cloud sync or cloud heartbeat, so Node 2 stays in local fallback. Cloud heartbeats also require a healthy connection. Never commit tokens.

## 7. LAN dashboard

In a new terminal at the repository root:

```sh
cd fe/fire-smoke-figma
npm install
npm run dev
```

Open `http://localhost:5173`. In **Settings**, set the API origin to `http://127.0.0.1:8000` and enter `GATEWAY_API_TOKEN` in **X-Gateway-Token** if configured. Boards may show offline until provisioned. For another device, follow the [dashboard guide](../fe/fire-smoke-figma/README.md#setup) for API bind, origin and token restrictions; CORS is not authentication.

## 8. Wiring

Power off both boards before wiring. Read the [pin map](../hw/hardware_docs/pin_mapping/README.txt), [wiring record](../hw/hardware_docs/wiring_diagram/README.txt) and [calibration procedure](../hw/hardware_docs/calibration/README.txt). All entries marked **TO VERIFY**, including cable order and GPIO-to-header mappings, remain unverified until checked on the actual boards. Connect ground first; use a common ground for any external supply.

- Node 1: AM2301B to 3.3 V, ground and I2C SDA/SCL; GPIO11 and GPIO12 are unverified candidates. Connect SEN0570 to 3.3 V, ground and a verified free ADC1 GPIO, never 5 V. Record it as `<VERIFIED_ADC1_GPIO>` and leave it unassigned in Tasmota. GPIO1/A0 is **TO VERIFY**.
- Node 2: buzzer and WS2812 ring to 5 V and ground; GPIO5 for the buzzer and GPIO7 for ring data are **TO VERIFY**. Verify buzzer polarity and ring LED count; set matching values in `hw/firmware/include/config.h`. Keep ring brightness at 40. Avoid boot, USB, flash and PSRAM pins.

For an existing installation, privately back up the matched firmware, wiring and settings and rehearse [rollback](t01-tasmota-sensor-node.md#rollback). Initially leave its smoke sensor on the old board until the radio gate passes; connect it temporarily to Node 1 only after that gate. Bare boards have no previous wiring to restore. Older hardware records describe the pre-cutover layout; the current [design checklist](../firealarm-docs/HK261_IoT_System_Design_and_Plan.md#4-deployment-and-acceptance-checklist) governs cutover.

## 9. Node 1: build, flash and provision

This is the serial path. To provision without serial or `secrets.h`, use [step 10a](#10a-ap-setup-no-serial) after the build and flash below.

From the repository root, substitute the verified free ADC1 GPIO and serial port. Record the image and patch hashes printed by the build.

```sh
export FIRE_ADC_GPIO=<VERIFIED_ADC1_GPIO>
./hw/tasmota/build.sh
python3 -m esptool --chip esp32s3 --port <PORT> write_flash 0x0 hw/tasmota/dist/tasmota32s3.factory.bin
```

Use native USB, power-cycle the board and open a private USB serial console at 115200 baud. Do not save a transcript: serial input logs contain credentials. Paste each line separately. After each SSID, password or MQTT credential command wait for the reboot and reconnect the console if needed.

```text
Backlog WebLog 0; MqttLog 0; SysLog 0
SSID1 <SSID>
Password3 <PASSWORD>
WebLog 2
GPIOs
Backlog GPIO<SDA_GPIO> <I2C SDA id>; GPIO<SCL_GPIO> <I2C SCL id>
I2CScan
```

Use the verified GPIOs and component IDs returned by `GPIOs`. `I2CScan` should find `0x38`; if the scan succeeds but the main page has no readings, send `I2CDriver43 1`. Continue in the private console:

```text
Backlog WebLog 0; MqttLog 0; SysLog 0
MqttUser node1
MqttPassword2 <NODE1_MQTT_PASSWORD>
WebLog 2
Backlog MqttHost <LAPTOP_IP>; MqttPort 8883; Topic lab_node1; MqttClient lab_node1; TelePeriod 10; SetOption2 0
Rule1 ON System#Boot DO RuleTimer1 5 ENDON ON Rules#Timer=1 DO Backlog TelePeriod; RuleTimer1 5 ENDON
Rule1 1
Restart 1
```

`<LAPTOP_IP>` is the recorded `<HOTSPOT_IP>`. After reboot, check `I2CScan`, the Tasmota temperature page and `tele/lab_node1/SENSOR` approximately every five seconds using the monitor command linked in step 4. It carries `Fire.smoke` or `Fire.smokeFault`. After the radio gate, power down and connect the sensor; remove its protective film and allow at least five minutes warm-up. `warming` is expected during that time. See the [Node 1 guide](t01-tasmota-sensor-node.md) and [serial commands](../hw/tasmota/setup-commands.txt).

## 10. Node 2: prepare the actuator image

Prepare the actuator now, but flash it only after bench acceptance. This is the serial/secrets.h path; to provision without serial or `secrets.h`, use [step 10a](#10a-ap-setup-no-serial) after the build below. From the repository root:

```sh
cd hw/firmware
cp include/secrets.example.h include/secrets.h
```

Edit `hw/firmware/include/secrets.h`: set `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST_DEFAULT` to the recorded numeric laptop IP, `MQTT_USERNAME` to `node2`, and `MQTT_PASSWORD` to its broker password. The broker port is fixed at 8883 in firmware. Never commit this gitignored file. Set the verified `BUZZER_PIN`, `LED_RING_PIN`, `NUM_LEDS` and `BUZZER_ACTIVE_HIGH` in `hw/firmware/include/config.h`. The 400 mV default is provisional; after the calibration in step 11, set `LOCAL_SMOKE_THRESHOLD_MV` and the cloud `SMOKE_THRESHOLD` to the same measured value, re-import the chain and rebuild before flashing. Validate the temperature threshold separately. From `hw/firmware`:

```sh
pio run -e yolo_uno
```

After the bench gate and ACL transfer in step 11, flash and monitor from `hw/firmware`:

```sh
pio run -e yolo_uno -t upload
pio device monitor -b 115200
```

The boot log reports pins, broker and the board IP when Wi-Fi connects. Open `http://<YOLOUNO_2_IP>/api/status`; a missing peer or heartbeat can cause a fault or fallback until pairing finishes. See the [actuator guide](../hw/firmware/README.md).

## 10a. AP setup (no serial)

**Maintenance only:** Node 1 stops sensor reporting and Node 2 stops receiving peer and MQTT alarms while in setup. Use a trusted location: both APs are open and HTTP does not encrypt passwords. After activation, verify MQTT and the alarm path before relying on the system.

Alternative to the serial commands in steps 9–10 once both images are built and flashed and the broker from step 4 is running. No `secrets.h` edit or reflash is needed to change Wi-Fi, the broker host or credentials.

Repeat for each board, one at a time:

| Board | Setup Wi-Fi (suffix from MAC) | MQTT login | When the AP opens |
|---|---|---|---|
| Node 1, custom Tasmota | `FireAlarm-Node1-xxxxxx` | `node1` | Both Wi-Fi slots empty or reconfiguration requested |
| Node 2, actuator | `FireAlarm-Node2-xxxxxx` | `node2` | No valid saved or compiled settings, or reconfiguration requested |

1. Join the board's AP and open `http://192.168.4.1`. Stay connected even if your phone reports no Internet.
2. Enter the hotspot SSID and password, broker host `<HOTSPOT_IP>` and the board's login and password from step 4. TLS port `8883` is fixed.
3. Select **Save & Test Wi-Fi**. The AP may change channels; rejoin and reopen the same address if needed. Wait for **connected** and note the displayed IP. If the test fails or the connection drops, correct the settings and retry. This tests Wi-Fi, not MQTT.
4. Select **Switch to Production** while connected. Rebooting before this step returns to setup; re-enter the settings and test again. Rejoin the hotspot after activation.
5. **Node 1:** the firmware sets topic/client `lab_node1` and `TelePeriod 10`. Use the Tasmota console at the board IP to complete step 9's GPIO/I2C, `SetOption2 0` and rule commands. Verify `tele/lab_node1/SENSOR`. **Node 2:** check `http://<YOLOUNO_2_IP>/api/status`.

To change settings later, select **Reconfigure (AP mode)** on the board's production page before changing the hotspot. Wi-Fi loss alone does not open setup. Anyone with access to an unprotected production page can request a setup reboot; keep the LAN private.

## 11. ESP-NOW bench acceptance and supervised cutover

1. From the repository root, prepare the bench receiver:

   ```sh
   cp hw/tasmota/bench/receiver/include/secrets.example.h hw/tasmota/bench/receiver/include/secrets.h
   ```

   In that private file set `RX_WIFI_SSID`, `RX_WIFI_PASS`, `RX_MQTT_HOST` to the laptop IP, `RX_MQTT_USERNAME` to `bench_node2`, `RX_MQTT_PASSWORD` to its password, `RX_MQTT_PORT` to 8883 and `RX_FALLBACK_CHANNEL` to the recorded channel. Do not commit it. Connect Board 2 by native USB and run from the repository root:

   ```sh
   pio run -d hw/tasmota/bench/receiver
   pio run -d hw/tasmota/bench/receiver -t upload
   pio device monitor -d hw/tasmota/bench/receiver
   ```

   This image does not drive alarms. Check that enrollment is ready. With both boards connected and the gateway running, open another terminal in `gateway/` and activate its virtual environment. Replace `<CHANNEL>` with the fixed channel:

   ```sh
   python pairing.py status
   python pairing.py approve --channel <CHANNEL>
   python pairing.py status
   ```

   Verify both station MACs against the physical boards, then type `yes`. Both hellos must be at most 90 seconds old. Wait for both staged and active acknowledgments and matching post-activation hellos. Observe fresh encrypted receiver frames, then:

   ```sh
   python pairing.py confirm
   python pairing.py status
   ```

   Confirm only after observing delivery; ACKs alone are insufficient. See [pairing recovery](../gateway/README.md#esp-now-bench-pairing-phase-15) if interrupted. Do not rotate merely to retry a dropped message.

2. Complete the [radio and sensor acceptance gates](../firealarm-docs/HK261_IoT_System_Design_and_Plan.md#4-deployment-and-acceptance-checklist). Measure normal operation, broker loss, AP loss and cold boot without AP separately: target the first frame within 10 seconds of radio readiness, at least 57 distinct frames per stable minute and no gap of five seconds or longer. Restore the AP on a different channel and verify both paths recover within 30 seconds without rebooting, then restore the recorded channel. After the radio gate, power off and connect SEN0570 to Node 1. Calibrate, capture five healthy minutes after warm-up, check MQTT intervals of 4–7 seconds, compare at least ten matching radio/MQTT snapshots, and verify three distinct AHT conversions before and after broker outage and continued conversions over radio during it. Test faults and restart as listed in the checklist. Record results in the [bench record](t01-tasmota-sensor-node.md#10-bench-acceptance).

3. Under supervision, stop Mosquitto. From the repository root revoke the bench login:

   ```sh
   mosquitto_passwd -D gateway/mosquitto.passwd bench_node2
   ```

   In `gateway/mosquitto.acl`, move the three `lab/pair/v1/node2/hello`, `ack` and `config` grants from `user bench_node2` to `user node2`, preserving their write/write/read directions and existing actuator grants. Restart Mosquitto using step 4. The design requires updating and rerunning `gateway/tests/test_pairing.py` with `PAIRING_DOCKER_TEST=1` and verifying the retired login fails. The existing test rehearses the move on a disposable copy of the original ACL; adapt it under supervision before claiming cutover passed.

4. Update both calibrated thresholds as described in step 10, rebuild and flash the actuator using that step. From `gateway/`, verify recent station MACs and issue a fresh generation for the existing pair:

   ```sh
   python pairing.py status
   python pairing.py rotate --channel <CHANNEL>
   python pairing.py status
   ```

   Type `yes` after verifying addresses and the revoked login. Wait for both active ACKs and matching fresh hellos, prove encrypted delivery on the actuator, then run `python pairing.py confirm` and `python pairing.py status`. Repeat replacement and radio checks with the actuator. Protect the owner-only `~/.firealarm-pairing/` journal and board backups; they contain keys. Never restore revoked keys. If a gate fails, stop and follow [rollback](t01-tasmota-sensor-node.md#rollback), restoring compatible wiring and software together without revoked keys or plaintext MQTT.

## 12. End-to-end checks

1. After five minutes warm-up, compare live temperature, humidity and valid smoke in the local dashboard and CoreIOT `Fire_Sensor_Test`; check actuator state in `Fire_Actuator_Test` and at `http://<YOLOUNO_2_IP>/api/status`. Invalid smoke is a fault, not zero. Set the measured smoke threshold in both the rule chain and firmware and re-import/reflash as needed.
2. Use the approved controlled stimulus from [calibration](../hw/hardware_docs/calibration/README.txt). One high window followed by recovery must not create an alarm. Three consecutive highs should create one incident and one notification, with buzzer and LED on. Click **Mute Buzzer** and verify the physical buzzer and fresh board state turn off while the LED remains on. Three consecutive normal windows on all triggering channels clear the incident. Check local dashboard acknowledgement and mute feedback.
3. With three high smoke windows already counted, stop cloud heartbeats by stopping the gateway and measure `LOCAL_ALARM` at 15–16 seconds; verify buzzer and LED. Drop the peer during the alarm and confirm no false clear. Restart the gateway and verify recovery without unintended unmuting. Also test self-test, power stability and HTTP response under 300 ms.

## 13. Daily operation

Start the hotspot on the recorded channel, then Mosquitto from the repository root, the gateway from `gateway/` with its virtual environment active, and the dashboard from `fe/fire-smoke-figma/` using the commands above. Power both paired boards and allow warm-up. Check health, readings and outputs. Stop each process with Ctrl-C and power off the boards when finished.

If the hotspot IP or Wi-Fi changes, stop Mosquitto, run `bash gateway/create-tls.sh <NEW_HOTSPOT_IP>`, restart the broker, then update both boards without reflashing. Node 1: change Wi-Fi in its web UI or `MqttHost`/settings in **Configuration → Configure MQTT** (or `MqttHost <LAPTOP_IP>` over serial). Node 2: select **Reconfigure (AP mode)** on its production page, join its setup AP, enter the new Wi-Fi and MQTT host, **Save & Test Wi-Fi**, wait for `ok`, then **Switch to Production**. The certificate is reused. If the channel changes, use the new channel for supervised pairing or rotation and repeat channel recovery checks; the installed pair stores its channel. Rotate exposed broker credentials, re-provision affected boards (same flow, or step 9–10 serial path) and restart the broker to disconnect retired clients. For replacement, revoke the retired login, verify both addresses and run `python pairing.py rotate --channel <CHANNEL>`. See [gateway pairing](../gateway/README.md#esp-now-bench-pairing-phase-15).

## 14. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Node 1 build stops | `FIRE_ADC_GPIO` missing or outside ADC1 | Verify a free GPIO1–GPIO10 and rebuild using step 9. |
| Node 2 stays in setup AP | Unprovisioned board (no valid NVS or `secrets.h` config) or `force` flag set | Join `FireAlarm-Node2-xxxxxx`, complete [step 10a](#10a-ap-setup-no-serial), then **Switch to Production**. |
| Node 1 or 2 cannot reach MQTT | Wrong login, password, host or port | Confirm the `node1`/`node2` broker logins and `<HOTSPOT_IP>`; reconfigure over the setup AP ([step 10a](#10a-ap-setup-no-serial)) or the Tasmota web UI. |
| MQTT refused | Wrong login, password or listener port | Check private credentials, ACL and port 8883; see the [broker guide](../gateway/README.md#broker-authentication-and-listener). |
| Smoke unavailable | `smokeFault` is `warming`, `invalid` or `saturated` | Allow warm-up, inspect wiring and supply, or address clipping; follow [calibration](../hw/hardware_docs/calibration/README.txt). |
| Node 2 stays in local fallback | No token or unhealthy cloud connection means no heartbeat | Set the token privately and check CoreIOT connectivity. |
| Pairing refuses approval | A hello is older than 90 seconds | Restore broker connectivity and wait for fresh hellos. |
| `0x38` found but no temperature | AHT2x driver missing or another driver claimed the address | Confirm the custom image and use `I2CDriver43 1`. |

## 15. Optional paths

Use the [no-board quick start](../README.md#quick-start-without-boards) for the simulator. The [mobile app](../fe/README.md) and [backend bridge](../be/) are optional and separate.
