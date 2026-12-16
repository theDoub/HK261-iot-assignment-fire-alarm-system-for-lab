# Real-board setup and verification

## 1. What you are building

Node 1 reads temperature, humidity and smoke, sends encrypted ESP-NOW snapshots to Node 2, and publishes through MQTT TLS to the laptop broker. Node 2 controls a buzzer and a red LED; the gateway sends data to CoreIOT and serves the LAN dashboard. See the [system design](../firealarm-docs/HK261_IoT_System_Design_and_Plan.md). This is a course prototype, not a certified fire alarm; hardware acceptance and calibration are still open.

## 2. What you need

- Two YoloUNO ESP32-S3 boards, USB data cables and the sensors, outputs and wiring in the [bill of materials](../hw/hardware_docs/bill_of_materials/README.txt).
- An isolated 2.4 GHz hotspot and a laptop with Git, Bash, Mosquitto 2.x including `mosquitto_passwd`, Python 3.11+, OpenSSL 3+, PlatformIO, Node.js, npm and esptool with ESP32-S3 support. Docker is needed for the ACL acceptance test. Internet access is needed for downloads and CoreIOT.
- A CoreIOT tenant where you can create a gateway, import a rule chain and dashboard, and configure notifications.

Clone this repository and open a terminal at its root. Commands start there unless a step says otherwise. Keep each long-running process in a separate terminal.

## 2a. Automated setup

`./deploy.sh` at the repository root opens an interactive menu that performs steps 3–11 for you. Run it again at any time; every step checks before it changes anything, and stopping at any point leaves the previous installation restorable. Wiring (step 8), calibration (step 11), the CoreIOT rule chain and dashboard import (step 6) and the acceptance checklist (steps 11–12) stay manual. Steps 3–11 below remain the manual path.

**Prerequisites:** macOS or Linux, Bash, Git, Python 3.11 or newer (or run with `PYTHON=python3.13 ./deploy.sh`), OpenSSL 3+, Node.js and npm, PlatformIO (the script offers to install it), Mosquitto 2.x with `mosquitto_passwd` (the script offers `brew install mosquitto` on macOS), and two YoloUNO boards on USB data cables. Run it from the repository root. Internet is needed before joining the hotspot: `deploy.sh` creates `gateway/.venv` and installs its packages, dashboard packages are installed with pnpm from the lockfile, and the first firmware build clones Tasmota and downloads the toolchain. `esptool` is installed into `gateway/.venv`.

```text
 1) Fresh all-in-one   rebuild, new TLS certificate, erase + flash + set up both boards, optional pairing
 2) Build firmware
 3) Deploy local gateway
 4) Flash and set up boards
 5) Pair boards
 6) Status
 7) Stop local gateway
 q) Quit                                  Steps can be combined: "2,4"
```

Steps can be combined in the menu, for example `2,4`. The same names work as arguments without the menu: `./deploy.sh fresh`, `./deploy.sh status`, `./deploy.sh stop`, `./deploy.sh 2,4`. `fresh` cannot be combined with another step. `status` and `stop` also work when stdin is not a terminal.

The run asks only for what the chosen steps need: the smoke ADC GPIO (1–10), the Node 2 smoke threshold in mV, the CoreIOT gateway token and dashboard access token (hidden), the board logins' broker passwords if you choose not to generate them automatically (default yes), the hotspot SSID and Wi-Fi password, the I2C SDA and SCL GPIOs, and whether to pair the boards at the end. Secrets stay in memory; the summary shows only `set`, `kept`, `generated` or `empty`. Answer `yes` to `Continue? [yes/no] (default no):` to proceed. Dashboard packages and firmware are built next; only then does the script ask you to join the hotspot and enter the laptop's IPv4 address on it.

**Option 1 (fresh all-in-one)** rebuilds both firmware images, erases both boards completely (saved Wi-Fi, broker logins and pairing keys), issues a new TLS key and certificate for the broker, creates new gateway and board broker passwords, and restarts the gateway processes. It keeps unrelated broker logins, every other `gateway/.env` value including the CoreIOT token, and the pairing journal. **Single steps** (options 2–5) never erase a board that already has its role and never replace an existing certificate; settings and pairing survive a non-fresh flash. Option 3 changes the `gateway` broker password on each run. Option 4 changes only the broker login of the board it has just accepted.

**Declining pairing** leaves the deployment working, but Node 2 reports a link fault and cannot raise a local smoke alarm until option 5 is run. Run option 5 later to pair.

**Nothing starts at login or after a reboot.** The gateway processes run in the background and keep running when the terminal closes. They log to `gateway/.run/mosquitto.log`, `gateway/.run/gateway.log` and `gateway/.run/dashboard.log`. Option 6 (`./deploy.sh status`) prints one line per process with PID, address and log path, then broker, node and CoreIOT health. Option 7 (`./deploy.sh stop`) stops only the processes the script started and frees ports 8883, 8000 and 5173. After a reboot, start the hotspot and run option 3 again.

**Node 1's Tasmota web page has no password, by decision.** Anyone on the hotspot can open it and change Node 1's Wi-Fi and broker settings there, and could point it at another broker and capture its login. Keep the hotspot private with a strong password. The USB settings command is described in the [FireProvision contract](../hw/firmware/README.md#fireprovision-contract).

## 3. Laptop and hotspot

Configure an isolated 2.4 GHz hotspot with a fixed channel from 1 to 13 and a strong WPA2 password. Assign the laptop a static or DHCP-reserved IPv4 on that network. Record the SSID, password, channel and IP privately; use them for the placeholders below. Connect the laptop to the hotspot.

## 4. Broker

**Upgrading an existing installation:** stop Mosquitto first. Keep the password file and skip account creation for existing users. If the old receiver account exists, run `mosquitto_passwd -D gateway/mosquitto.passwd bench_node2`. Restart Mosquitto with the shipped ACL. No manual topic transfer is needed. Use the actuator image and `node2` credentials on Board 2; see step 11 for an existing pair.

**New installation:** from the repository root, substitute the recorded laptop address for `<HOTSPOT_IP>`. Only use `-c` for a new password file: it overwrites an existing one.

```sh
bash gateway/create-tls.sh <HOTSPOT_IP>
mosquitto_passwd -c gateway/mosquitto.passwd gateway
mosquitto_passwd gateway/mosquitto.passwd node1
mosquitto_passwd gateway/mosquitto.passwd node2
mosquitto_passwd gateway/mosquitto.passwd monitor
chmod 600 gateway/mosquitto.passwd
mosquitto -c gateway/mosquitto.conf -v
```

Enter a separate password for the gateway, sensor (`node1`), actuator (`node2`) and read-only monitor. Keep `gateway/mosquitto.passwd` and `gateway/tls/broker.key` private; the broker account must be able to read them.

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

- Node 1: AM2301B to 3.3 V, ground, SDA on GPIO11 and SCL on GPIO12. The firmware presets these I2C pins ([Node 1 guide](t01-tasmota-sensor-node.md#5-pin-assignment-i2c-and-the-smoke-adc)); the header labels that carry them are still **TO VERIFY**. Connect SEN0570 to 3.3 V, ground and a free ADC1 GPIO, never 5 V; leave it unassigned in Tasmota. The build defaults to GPIO1/A0, which is still **TO VERIFY** on the header; set `FIRE_ADC_GPIO` in step 9 if you wire another pin.
- Node 2: the current build uses a buzzer (GPIO5) and a single active-high red LED module (GPIO6), **not** the WS2812/GPIO7 proposal in the wiring record. Verify the pins, module supply voltages and buzzer polarity before powering on. Avoid boot, USB, flash and PSRAM pins.

For an existing installation, privately back up the matched firmware, wiring and settings and rehearse [rollback](t01-tasmota-sensor-node.md#rollback). With power off, move the SEN0570 to Node 1 before flashing. **Never run the actuator image on the old Node 2 smoke wiring.** Supervise testing: the buzzer and LED are active in Production.

## 9. Node 1: build, flash and provision

Flash the custom image below. **For AP setup, skip the serial commands**, flash Node 2 in step 10 and continue to [step 10a](#10a-ap-setup-no-serial).

From the repository root, substitute the serial port. The smoke ADC pin defaults to GPIO1 (header A0); prefix the build with `FIRE_ADC_GPIO=<ADC1_GPIO>` for another free GPIO1–GPIO10. Record the image and patch hashes printed by the build.

```sh
./hw/tasmota/build.sh
python3 -m esptool --chip esp32s3 --port <PORT> write_flash 0x0 hw/tasmota/dist/tasmota32s3.factory.bin
```

Use native USB, power-cycle the board and open a private USB serial console at 115200 baud. Do not save a transcript: serial input logs contain credentials. Paste each line separately. After each SSID, password or MQTT credential command wait for the reboot and reconnect the console if needed.

```text
Backlog WebLog 0; MqttLog 0; SysLog 0
SSID1 <SSID>
Password3 <PASSWORD>
WebLog 2
I2CScan
```

The image assigns I2C SDA to GPIO11 and I2C SCL to GPIO12 on its first boot after the erase, then restarts once. `I2CScan` should find `0x38`. If it answers `Error`, send `Backlog Gpio11 640; Gpio12 608` and wait for the restart; if the scan succeeds but the main page has no readings, send `I2CDriver43 1`. Continue in the private console:

```text
Backlog WebLog 0; MqttLog 0; SysLog 0
MqttUser node1
MqttPassword2 <NODE1_MQTT_PASSWORD>
WebLog 2
Backlog MqttHost <LAPTOP_IP>; MqttPort 8883; Topic lab_node1; MqttClient lab_node1; TelePeriod 10; SetOption2 0
Restart 1
```

The firmware publishes approximately every 5 s. On already-provisioned boards, clear the old rule to prevent double publishes by entering `Rule1 0` and `Rule1 "` as two separate console lines.

`<LAPTOP_IP>` is the recorded `<HOTSPOT_IP>`. After reboot, check `I2CScan`, the Tasmota temperature page and `tele/lab_node1/SENSOR` approximately every five seconds using the monitor command linked in step 4. It carries `Fire.smoke` or `Fire.smokeFault`. Remove the sensor's protective film and allow at least five minutes for warm-up. `warming` is expected during that time. See the [Node 1 guide](t01-tasmota-sensor-node.md) and [serial commands](../hw/tasmota/setup-commands.txt).

## 10. Node 2: build and flash the actuator

Set the verified `BUZZER_PIN`, `ALARM_LED_PIN` and `BUZZER_ACTIVE_HIGH` in `hw/firmware/include/config.h`. Use your calibrated `LOCAL_SMOKE_THRESHOLD_MV` if available. The 400 mV default is provisional, not a deployment threshold.

**AP setup (recommended):** no `secrets.h` is needed. Valid settings in NVS or compiled defaults start Production directly; use **Reconfigure (AP mode)** on the production page to change them.

**Optional compiled defaults:** copy `hw/firmware/include/secrets.example.h` to `hw/firmware/include/secrets.h`. Set `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST_DEFAULT` (numeric laptop IP), `MQTT_USERNAME` (`node2`) and `MQTT_PASSWORD`. Never commit this file. Saved settings take priority.

From the repository root, select the actuator's USB port:

```sh
pio run -d hw/firmware -e yolo_uno -t upload --upload-port <NODE2_PORT>
```

Continue to step 10a for each board needing configuration. If both already connect, proceed to step 11. A missing peer or heartbeat can cause a fault or fallback until pairing finishes. See the [actuator guide](../hw/firmware/README.md).

## 10a. AP setup (no serial)

**Maintenance only:** Node 1 stops sensor reporting and Node 2 stops receiving peer and MQTT alarms while in setup. Use a trusted location: both APs are open and HTTP does not encrypt passwords. After activation, verify MQTT and the alarm path before relying on the system.

Alternative to the serial commands in steps 9–10 once both images are built and flashed and the broker from step 4 is running. No `secrets.h` edit or reflash is needed to change Wi-Fi, the broker host or credentials.

From `gateway/` with the virtual environment active, run `python setup_boards.py` to perform steps 1–4 for both boards and check them on the hotspot. The browser steps below remain the manual fallback; complete step 5 afterward.

Repeat for each board, one at a time:

| Board | Setup Wi-Fi (suffix from MAC) | MQTT login | When the AP opens |
|---|---|---|---|
| Node 1, custom Tasmota | `FireAlarm-Node1-xxxxxx` | `node1` | Both Wi-Fi slots empty or reconfiguration requested |
| Node 2, actuator | `FireAlarm-Node2-xxxxxx` | `node2` | No valid saved or compiled settings, or reconfiguration requested |

1. Join the board's AP and open `http://192.168.4.1`. Stay connected even if your phone reports no Internet.
2. Enter the hotspot SSID and password, broker host `<HOTSPOT_IP>` and the board's login and password from step 4. TLS port `8883` is fixed.
3. Select **Save & Test Wi-Fi**. The AP may change channels; rejoin and reopen the same address if needed. Wait for **connected** and note the displayed IP. If the test fails or the connection drops, correct the settings and retry. This tests Wi-Fi, not MQTT.
4. Select **Switch to Production** while connected. Rebooting before this step returns to setup; re-enter the settings and test again. Rejoin the hotspot after activation.
5. **Node 1:** the firmware sets topic/client `lab_node1` and `TelePeriod 10`. Use the Tasmota console at the board IP to check `I2CScan` finds `0x38` (the I2C pins are preset) and send `SetOption2 0`. Verify `tele/lab_node1/SENSOR`. **Node 2:** check `http://<YOLOUNO_2_IP>/api/status`.

To change settings later, select **Reconfigure (AP mode)** on the board's production page before changing the hotspot. Wi-Fi loss alone does not open setup. Anyone with access to an unprotected production page can request a setup reboot; keep the LAN private.

## 11. ESP-NOW pairing and hardware acceptance

Use the same images from steps 9–10 throughout. Both boards must be in Production with MQTT connected. The shipped ACL lets `node1` and `node2` enroll directly. The gateway must be running; pairing does not require CoreIOT.

1. **Observe Node 2.** From the repository root, open `pio device monitor -d hw/firmware -e yolo_uno -p <NODE2_PORT> -b 115200`. Keep it open and draining: the actuator drops diagnostic output rather than delaying alarms. Each `rx` line records an accepted frame (`at` and `gapMs` in milliseconds). Repeat incomplete captures; never count missing log lines as proof of radio loss. Do not capture credentials or pairing payloads.
2. **Pair.** Use [Settings → ESP-NOW pairing](../gateway/README.md#esp-now-pairing) with `GATEWAY_API_TOKEN` configured, or run `python pairing.py status` from `gateway/` with the virtual environment active. Verify both station MACs against the physical boards. Both hellos must be at most 90 seconds old. Use the fixed hotspot channel (1–13). For the CLI, type `yes` only after checking both addresses in the prompt.

   - New pair: `python pairing.py approve --channel <CHANNEL>`
   - Existing pair migrating from the retired receiver or replacing a board: `python pairing.py rotate --channel <CHANNEL>`

   Keep the owner-only `~/.firealarm-pairing/` journal. Do not rotate to retry an interrupted exchange; follow [pairing recovery](../gateway/README.md#esp-now-pairing).
3. **Confirm delivery.** Use the dashboard or `python pairing.py status` to check both staged and active acknowledgments and fresh hellos with the same generation. Check fresh, distinct `rx` records on Node 2; ACKs alone are insufficient. Only then confirm in the dashboard or run:

   ```sh
   python pairing.py confirm
   python pairing.py status
   ```

4. **Measure the radio link.** Test normal operation, broker loss, hotspot loss and cold boot without the hotspot separately. Target the first frame within 10 seconds of radio readiness, at least 57 distinct frames per stable minute and no gap of five seconds or longer. Restore the hotspot on another channel and verify both paths recover within 30 seconds without rebooting, then restore the recorded channel.

   Use Node 2's `stats` records (every 10 seconds), not the number of printed `rx` lines. After the first acceptance, compare `firstAt` with the `radio ready` timestamp. Across a stable 60-second interval (`at`, milliseconds), require `n.accepted` to increase by at least 57, `n.gaps` to remain unchanged and `peerAgeMs` to stay below 5000. Restart the measurement after a reboot or pairing generation change. Use `rx` for individual MQTT comparisons.
5. **Calibrate and compare.** Remove the protective film, allow at least five minutes of warm-up and follow the [calibration procedure](../hw/hardware_docs/calibration/README.txt). Set `LOCAL_SMOKE_THRESHOLD_MV` and the cloud `SMOKE_THRESHOLD` to the same measured value. Rebuild and upload Node 2 if the compiled value changed; re-import the rule chain if changed. Validate the temperature threshold separately. Capture five healthy minutes, check MQTT intervals of 4–7 seconds and [compare](../hw/firmware/tools/compare_rx_mqtt.py) at least ten matching radio/MQTT snapshots. Verify three distinct AHT conversions before and after a broker outage and continued radio samples during it.
6. **Record acceptance.** Complete the fault, restart, replacement and recovery checks in the [deployment checklist](../firealarm-docs/HK261_IoT_System_Design_and_Plan.md#4-deployment-and-acceptance-checklist). Record [hardware results](t01-tasmota-sensor-node.md#10-bench-acceptance). If a check fails, stop and follow [rollback](t01-tasmota-sensor-node.md#rollback). Never restore revoked keys.

To check the shipped broker permissions separately, from `gateway/` with Docker running and the virtual environment active, run `python -m pip install -r requirements-dev.txt` then `PAIRING_DOCKER_TEST=1 python -m pytest -q tests/test_pairing.py`. This uses a disposable broker, not your live password file.

## 12. End-to-end checks

1. After five minutes warm-up, compare live temperature, humidity and valid smoke in the local dashboard and CoreIOT `Fire_Sensor_Test`; check actuator state in `Fire_Actuator_Test` and at `http://<YOLOUNO_2_IP>/api/status`. Invalid smoke is a fault, not zero. Set the measured smoke threshold in both the rule chain and firmware and re-import/reflash as needed.
2. Use the approved controlled stimulus from [calibration](../hw/hardware_docs/calibration/README.txt). One high window followed by recovery must not create an alarm. Three consecutive highs should create one incident and one notification, with buzzer and LED on. Click **Mute Buzzer** and verify the physical buzzer and fresh board state turn off while the LED remains on. Three consecutive normal windows on all triggering channels clear the incident. Check local dashboard acknowledgement and mute feedback.
3. With three high smoke windows already counted, stop cloud heartbeats by stopping the gateway and measure `LOCAL_ALARM` at 15–16 seconds; verify buzzer and LED. Drop the peer during the alarm and confirm no false clear. Restart the gateway and verify recovery without unintended unmuting. Also test self-test, power stability and HTTP response under 300 ms.

## 13. Daily operation

Start the hotspot on the recorded channel, then Mosquitto from the repository root, the gateway from `gateway/` with its virtual environment active, and the dashboard from `fe/fire-smoke-figma/` using the commands above. Power both paired boards and allow warm-up. Check health, readings and outputs. Stop each process with Ctrl-C and power off the boards when finished.

With the script, start the hotspot and run `./deploy.sh 3` (option 3). `./deploy.sh status` (option 6) shows the three processes and health, and `./deploy.sh stop` (option 7) stops them and frees ports 8883, 8000 and 5173. Nothing starts at login or after a reboot, and closing the terminal does not stop them; logs are in `gateway/.run/`.

Before changing Wi-Fi or the laptop IP, select **Reconfigure (AP mode)** on both production pages, or send `FireProvision` over USB ([contract](../hw/firmware/README.md#fireprovision-contract)). For a new laptop IP, stop Mosquitto, run `bash gateway/create-tls.sh <NEW_HOTSPOT_IP>` and restart it (`./deploy.sh 3` creates the listener for the current laptop address and keeps the existing certificate). Repeat [step 10a](#10a-ap-setup-no-serial) or USB setup without reflashing. If the channel changes, rotate to store the new fallback channel and repeat recovery checks. Rotate exposed credentials and restart the broker to disconnect retired clients. For replacement, revoke the retired login, verify both addresses and follow [gateway pairing](../gateway/README.md#esp-now-pairing).

## 14. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Node 1 build stops | `FIRE_ADC_GPIO` outside ADC1 | Unset it for the GPIO1 default or use a free GPIO1–GPIO10, and rebuild using step 9. |
| Node 2 stays in setup AP | Unprovisioned board (no valid NVS or `secrets.h` config) or `force` flag set | Join `FireAlarm-Node2-xxxxxx`, complete [step 10a](#10a-ap-setup-no-serial), then **Switch to Production**. |
| Node 1 or 2 cannot reach MQTT | Wrong login, password, host or port | Confirm the `node1`/`node2` broker logins and `<HOTSPOT_IP>`; reconfigure over the setup AP ([step 10a](#10a-ap-setup-no-serial)), the Tasmota web UI, or the USB [FireProvision contract](../hw/firmware/README.md#fireprovision-contract). |
| Port in use | Another program holds one of ports 8883, 8000 or 5173 (`Port <port> on <host> is busy: PID ...`) | The script never kills it. Stop that program, for example a broker started by hand from step 4, and run again. Check with `lsof -nP -iTCP:<port> -sTCP:LISTEN`; `./deploy.sh stop` stops only script-started processes. |
| Board not detected | `No Espressif USB board found.`, `did not answer FireProvision`, `Board <MAC> did not return over USB.` or `Cannot safely identify the board on ...` | Use a USB data cable and press reset or replug the board. If the connection fails, unplug it, hold BOOT, plug USB back in, and release BOOT once the port appears; keep holding BOOT through the upload only if the connection drops. For an unknown board or a role conflict, unplug all but one and rescan. |
| Board cannot reach the broker | `did not reach the broker`, `The local broker is not running or healthy. Add option 3.` or `The board address differs from the running broker configuration. Add option 3.` | Check the macOS firewall and hotspot client isolation. If the laptop address changed, run option 3. Check the broker with `./deploy.sh status`. |
| MQTT refused | Wrong login, password or listener port | Check private credentials, ACL and port 8883; see the [broker guide](../gateway/README.md#broker-authentication-and-listener). |
| Smoke unavailable | `smokeFault` is `warming`, `invalid` or `saturated` | Allow warm-up, inspect wiring and supply, or address clipping; follow [calibration](../hw/hardware_docs/calibration/README.txt). |
| Node 2 stays in local fallback | No token or unhealthy cloud connection means no heartbeat | Set the token privately and check CoreIOT connectivity. |
| Pairing refuses approval | A hello is older than 90 seconds | Restore broker connectivity and wait for fresh hellos. |
| `I2CScan` answers `Error` | No I2C pins in the stored settings | Send `Backlog Gpio11 640; Gpio12 608` in the Tasmota console. |
| `0x38` found but no temperature | AHT2x driver missing or another driver claimed the address | Confirm the custom image and use `I2CDriver43 1`. |

## 15. Optional paths

Use the [no-board quick start](../README.md#quick-start-without-boards) for the simulator. The [mobile app](../fe/README.md) and [backend bridge](../be/) are optional and separate.
