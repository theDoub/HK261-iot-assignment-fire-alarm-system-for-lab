# Node 1 — Fire Alarm Sensor Firmware (Custom Tasmota / ESP32-S3)

Build kit and patches for **Node 1 (Sensor Node)** on YoloUNO (ESP32-S3), based on pinned **Tasmota `v16.0.0`** (`1c2173927cdf1be61759bcc3b064b9511a18e5d7`).

Node 1 reads temperature and humidity from an **AM2301B (AHT2x)** over I2C and smoke voltage from a **SEN0570** over ADC1. It streams encrypted **ESP-NOW** snapshots to Node 2 every second and publishes MQTT TLS telemetry to the local Mosquitto broker every ~5 seconds.

---

## What the Custom Build Includes

Stock Tasmota binaries do not include the AHT2x driver or the fire-alarm radio/provisioning logic. [build.sh](build.sh) applies [user_config_override.h](user_config_override.h), [platformio_override.ini](platformio_override.ini), and four patches in `patches/`:

| Patch / Config | Purpose |
|---|---|
| `user_config_override.h` | Enables `USE_AHT2x` and `USE_FIREALARM_NODE`, presets `GPIO11` (SDA) and `GPIO12` (SCL) via `USER_BACKLOG`, locks `MQTT_PORT 8883`, disables unused drivers (including `ADE7953`, which shares I2C `0x38`), and sets image name `firealarm`. |
| `patches/aht2x-fresh-sample.patch` | Triggers AHT2x conversion every 5 s and expires temperature/humidity after 30 s on read failure instead of republishing stale values. |
| `patches/firealarm-node.patch` | Samples the SEN0570 on dedicated ADC1 GPIO (`FIRE_ADC_GPIO`), emits encrypted ESP-NOW v1 snapshots every 1 s, requests MQTT `SENSOR` publishes every ~5 s, and handles `lab/pair/v1/node1/*` enrollment. |
| `patches/mqtt-tls.patch` | Enforces MQTT TLS on port `8883` without broker certificate verification or an NTP time source. |
| `patches/ap-setup.patch` | Adds the `FireAlarm-Node1-xxxxxx` Setup AP portal (`http://192.168.4.1`) and USB serial `FireProvision` command. |

---

## Hardware Wiring

Power off the board before wiring and use a common ground.

| Component | Signal | GPIO | Notes |
|---|---|---|---|
| **AM2301B (AHT2x)** | SDA / SCL | `GPIO11` / `GPIO12` | 3.3 V, I2C address `0x38` (auto-configured on first boot after erase) |
| **SEN0570 Smoke Sensor** | Analog Out | `GPIO1` (default) | **3.3 V only** (never 5 V); compiled via `FIRE_ADC_GPIO` (`1`–`10`). Leave unassigned in Tasmota. |

---

## Build and Flash

Run from the repository root (requires PlatformIO, Git, and Python 3; `./deploy.sh` automates this step):

```bash
# Build with default smoke ADC pin (GPIO1)
./hw/tasmota/build.sh

# Or override the ADC1 pin (1-10)
FIRE_ADC_GPIO=4 ./hw/tasmota/build.sh
```

The factory image is written to `hw/tasmota/dist/tasmota32s3.factory.bin` (gitignored).

Build caches are kept outside the repository:
- `TASMOTA_SRC` (default `$HOME/.cache/firealarm-tasmota`) — shallow checkout of Tasmota `v16.0.0`
- `TASMOTA_PIO_CORE` (default `$HOME/.cache/firealarm-tasmota-pio-core`) — isolated PlatformIO core and ESP32 toolchain

Flash over USB (substitute your serial port):

```bash
# Optional clean erase before first flash
python3 -m esptool --chip esp32s3 --port <NODE1_PORT> erase_flash

# Write factory image
python3 -m esptool --chip esp32s3 --port <NODE1_PORT> write_flash 0x0 hw/tasmota/dist/tasmota32s3.factory.bin
```

---

## Provisioning Wi-Fi & MQTT

### Option A — Automated USB Setup (`./deploy.sh` or `FireProvision`)

Running `./deploy.sh` from the repository root sends a single `FireProvision` line over USB serial (115200 baud):

```text
FireProvision {"ssid":"<SSID>","wpass":"<PASSWORD>","host":"<LAPTOP_IP>","user":"node1","mpass":"<NODE1_MQTT_PASSWORD>"}
```

Node 1 accepts `FireProvision` **only** over the physical USB/serial console (requests from MQTT, HTTP web console, rules, or `Backlog` return `{"FireProvision":"refused"}`). Valid input saves settings, sets topic/client `lab_node1`, and restarts into Production mode.

### Option B — Setup Wi-Fi Portal (`http://192.168.4.1`)

1. Power an unprovisioned board (or select **Reconfigure (AP mode)** on the board's web page).
2. Join `FireAlarm-Node1-<last 3 MAC bytes hex>` (or run `python setup_boards.py` inside `gateway/`).
3. Open `http://192.168.4.1`, enter the hotspot SSID/password, laptop `<HOTSPOT_IP>`, MQTT username (`node1`), and password, click **Save & Test Wi-Fi**, then click **Switch to Production**.

### Option C — Manual Tasmota Serial Console

See [setup-commands.txt](setup-commands.txt) for step-by-step Tasmota console commands (`SSID1`, `Password3`, `MqttUser`, `MqttPassword2`, `MqttHost`, `Topic lab_node1`, `MqttClient lab_node1`, `SetOption2 0`).

---

## Telemetry, Warm-Up, and ESP-NOW Contract

- **MQTT Topics (TLS port `8883`):**
  - `tele/lab_node1/SENSOR` (~5 s, non-retained): includes AHT2x `Temperature` / `Humidity` (only while younger than 30 s) and a nested `Fire` object with either integer `smoke` (mV, `0 < smoke < 3100`) or `smokeFault`:
    - `warming` — first **5 minutes** after power-up (expected; do not calibrate during warm-up)
    - `invalid` — empty or failed ADC batch
    - `saturated` — ADC clipped (`raw 4095` or `>= 3100 mV`)
  - `tele/lab_node1/LWT` (retained): `Online` / `Offline`
  - `lab/pair/v1/node1/{hello,ack,config}`: ESP-NOW key enrollment managed by the gateway
- **ESP-NOW:** Once paired via `gateway/pairing.py` or the web dashboard, Node 1 sends encrypted v1 smoke snapshots directly to Node 2 every 1 s so Node 2's local fallback works even if Wi-Fi or the laptop broker drops.

---

## Diagnostics & Security Notes

- **Verify I2C:** Open the Tasmota console and run `I2CScan` — the AM2301B should appear at `0x38`. If `GPIO11`/`GPIO12` were not preset (e.g., upgraded without erasing flash), run `Backlog Gpio11 640; Gpio12 608`. If `0x38` is detected but no temperature appears, run `I2CDriver43 1`.
- **Keep `SetOption2 0`:** Prevents Tasmota from caching stale global sensor readings for up to 5 minutes.
- **Network isolation:** Node 1's Tasmota web UI has no password, and local MQTT TLS skips broker certificate verification. Always run on an isolated 2.4 GHz hotspot with a strong WPA2 password.
