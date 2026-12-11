# 2. System Analysis

**Topic:** Smart Fire Alarm System for Laboratory / Practice Room (*Lab Fire Alarm System*)  
**Required Platform:** CoreIOT Server + 2× OhStem YoloUNO (ESP32-S3) + Local IoT Gateway (Laptop)  
**Connectivity Model:** **IoT Gateway Model** (with a *local fail-safe fallback* mechanism when network or Gateway connectivity is lost)

---

## 2.1. Functional Decomposition

The laboratory fire alarm system is decomposed into **5 main functional groups** to ensure early fire detection, false-alarm suppression (filtering transient spikes in the lab), fail-safe operation during network outages, and bidirectional synchronization between local and remote controls:

```mermaid
flowchart TD
    Root["Laboratory Fire Alarm System"]

    Root --> F1["1. Environmental Data Acquisition"]
    F1 --> F1a["Read temperature & humidity via I2C<br/>(Node 1: AM2301B on Tasmota, 5s interval)"]
    F1 --> F1b["Read analog smoke level via ADC1<br/>(Node 2: SEN0570 on YoloUNO, 1s sample, 5s cycle)"]
    F1 --> F1c["Monitor device health & sensor faults<br/>(LWT Online/Offline, 30s timeout, smoke = -1)"]

    Root --> F2["2. Local Gateway Aggregation & Routing"]
    F2 --> F2a["Multi-node data aggregation<br/>Temperature (Node 1) + Smoke (Node 2)"]
    F2 --> F2b["Synchronize 2 child devices to CoreIOT<br/>via CoreIOT Gateway MQTT API"]
    F2 --> F2c["Bidirectional RPC routing & state replay<br/>upon Node 2 reconnection/reboot"]
    F2 --> F2d["Publish 5s heartbeat to Node 2<br/>only while Cloud session is alive"]

    Root --> F3["3. Smart Processing & Deduplicated Alerting"]
    F3 --> F3a["Time-series noise filtering (RuleChain)<br/>3 consecutive abnormal cycles (T >= 40°C or Smoke >= 400 mV)"]
    F3 --> F3b["Automatic alarm activation / clearing<br/>RPC setAlarm(true/false)"]
    F3 --> F3c["Send 1 notification per overheat episode<br/>anti-spam via Alarm 'Created' branch"]

    Root --> F4["4. Local Alarm & Fail-Safe Control"]
    F4 --> F4a["Drive MKE-M03 buzzer & WS2812 LED ring<br/>on high-priority FreeRTOS task (Priority 2)"]
    F4 --> F4b["Local fallback mode<br/>self-trigger alarm via smoke rule if Gateway lost > 15s"]
    F4 --> F4c["On-device Web Server on YoloUNO (Port 80)<br/>view status, local mute, 2s self-test"]

    Root --> F5["5. Multi-Channel Monitoring & Management"]
    F5 --> F5a["Local Gateway UI (LAN)<br/>monitor temp/smoke & acknowledge alerts locally"]
    F5 --> F5b["CoreIOT Dashboard (Cloud)<br/>historical charts, fire status & remote mute"]
    F5 --> F5c["Mobile App (Extended - N05)<br/>lab alerts, remote mute, lab maintenance mode"]
```

---

## 2.2. Feature Layering (System Architecture)

The system is structured into **4 distinct architectural layers** following the IoT Gateway model:

```mermaid
flowchart LR
    subgraph L1["Layer 1: Sensors & Actuators"]
        N1["Node 1 — YoloUNO #1 (T01)<br/>Custom Tasmota v16.0.0<br/>AM2301B (I2C 0x38)<br/>Temperature (°C) & Humidity (%)"]
        N2["Node 2 — YoloUNO #2 (T07)<br/>FreeRTOS Firmware + WebServer :80<br/>SEN0570 (Smoke ADC1) + MKE-M03 (Buzzer)<br/>+ WS2812 (LED Ring) + Local Fallback"]
    end

    subgraph L2["Layer 2: Local Communication & Local IoT Gateway (Laptop)"]
        BR["Local MQTT Broker<br/>Mosquitto (:1883)"]
        GW["Local IoT Gateway Service (T08)<br/>Python (paho-mqtt + FastAPI)<br/>Aggregator + RPC Router + Heartbeat + Replay"]
        LUI["Local Gateway UI (T10)<br/>LAN Monitoring & Alert Acknowledgment"]
    end

    subgraph L3["Layer 3: CoreIOT Cloud Platform"]
        CGW["CoreIOT Gateway Device (T15)<br/>2 synchronized child devices:<br/>Fire_Sensor_Test & Fire_Actuator_Test"]
        RC["RuleChain: Fire Alarm Detection (T12)<br/>3 consecutive abnormal readings -> FIRE_ALARM"]
        DASH["CoreIOT Dashboard (T11)<br/>Temp/Smoke Charts, Status & Mute RPC"]
        NOTI["Alert Notification (T13)<br/>'Created' branch -> Telegram / Webhook<br/>(Once per overheat episode)"]
    end

    subgraph L4["Layer 4: Extended Application (Reused & Adapted)"]
        BE["Spring Boot REST API + PostgreSQL<br/>(be/) Long-term History & Lab Management"]
        FE["Mobile App React Native / Expo<br/>(fe/ - Bonus N05) For Lab Operators"]
    end

    N1 -- "MQTT: tele/lab_node1/SENSOR & LWT" --> BR
    N2 <-- "MQTT: lab/node2/state, ack, status<br/>lab/actuator/cmd, lab/gateway/heartbeat" --> BR
    BR <--> GW
    GW <--> LUI
    GW <-- "CoreIOT Gateway MQTT API<br/>v1/gateway/connect, telemetry, attributes, rpc" --> CGW
    CGW --> RC
    RC --> DASH
    RC -- "RPC: setAlarm / setBuzzer" --> CGW
    RC -- "Alarm Created (once/episode)" --> NOTI
    NOTI -- "Webhook" --> BE
    GW -. "Sync telemetry & remote mute" .-> BE
    BE <--> FE
```

### Layer Breakdown

| Layer | Core Components | Primary Responsibilities |
| :--- | :--- | :--- |
| **Layer 1 — Sensors & Actuators** | **Node 1** (YoloUNO + Tasmota + AM2301B), **Node 2** (YoloUNO + SEN0570 + MKE-M03 + WS2812) | Acquire physical measurements (temperature, humidity, smoke), indicate status via the LED ring, sound the buzzer, host an on-device Web Server (`:80`), and execute local fallback (`LOCAL_ALARM`) when Gateway connectivity is lost. |
| **Layer 2 — Local Communication & Gateway** | **Mosquitto MQTT Broker**, **Local IoT Gateway (Python)**, **Local Gateway UI** | Handle local pub/sub communication over the lab Wi-Fi hotspot; aggregate telemetry from both physical nodes; emit 5s heartbeats; communicate via **CoreIOT Gateway MQTT API**; and provide a LAN monitoring/acknowledgment interface without requiring Internet access. |
| **Layer 3 — CoreIOT Platform** | **CoreIOT Gateway**, **RuleChain (`Fire Alarm Detection`)**, **Dashboard**, **Alert Notification** | Centrally manage child devices, filter transient spikes via a 3-cycle rule, manage alarm lifecycle (`NORMAL → WARNING → FIRE_ALARM → NORMAL`), send deduplicated notifications to lab staff, visualize telemetry, and dispatch remote mute RPCs. |
| **Layer 4 — Application Layer** | **Backend (`be/` — Spring Boot + PostgreSQL)**, **Mobile App (`fe/` — React Native Expo)** | Extend usability for lab supervisors and students: persist long-term incident history, display live lab readings, deliver alert notifications, toggle Lab Maintenance Mode, and mute the buzzer remotely. |

---

## 2.3. Technology Element Mapping

### 2.3.1. Mapping to Course Technology Elements & Bonus Features (Sections 3.1 & 3.3)

| Code | Points | Technology Element (Course Spec) | Implementation in This Project | Layer |
| :--- | :---: | :--- | :--- | :--- |
| **T01** | 0.5 | Sensor using the I2C interface on Tasmota | **Node 1** (YoloUNO #1) runs a custom **Tasmota v16.0.0** build (`USE_AHT2x` + 30s fresh-sample patch) reading temperature & humidity from an **AM2301B (AHT2x)** sensor over **I2C** (`0x38`, GPIO11/GPIO12), publishing every 5s via `Rule1`. | Layer 1 (Sensors) |
| **T07** | 1.0 | On-device web server (self-implemented – local display and control) | **Node 2** (YoloUNO #2) serves a self-contained web page on port `80` (fully embedded HTML/CSS/JS, zero external assets) allowing users in the lab to open the board IP to inspect smoke levels, buzzer/LED/Gateway status, mute locally, run a 2s self-test, and update the broker host in NVS. | Layer 1 (Actuators) |
| **T08** | 1.0 | IoT Gateway implemented on a PC (or Raspberry Pi): aggregates data, sends to CoreIOT, routes RPCs | **Python Gateway** service running on a laptop: collects temperature from `tele/lab_node1/SENSOR` and smoke/status from `lab/node2/state`; aggregates and forwards them to CoreIOT; receives RPCs (`setAlarm`, `setBuzzer`) from CoreIOT and routes them to `lab/actuator/cmd` with ACK verification and state replay on board reconnect. | Layer 2 (Gateway) |
| **T10** | 1.0 | Monitoring and control interface on the local IoT Gateway | Web interface hosted on the laptop Gateway (served via FastAPI/WebSocket) displaying live lab temperature, smoke level, node online status, buzzer/LED state, and allowing operators to acknowledge/mute alerts within the local network. | Layer 2 (Gateway UI) |
| **T11** | 1.0 | Using templates to develop the application, design dashboards, and monitor and control remotely | CoreIOT Dashboard (`lab_fire_alarm_system.json`) featuring temperature & smoke time-series charts, `fireStatus` indicator, `Fire Alarm History`, `buzzerStatus`/`ledStatus` states, and a two-way **Mute Buzzer** RPC button (`setBuzzer(false)`). | Layer 3 (CoreIOT) |
| **T12** | 1.0 | Using RuleChain to develop smart features | RuleChain `Fire Alarm Detection` (`fire_alarm_detection.json`) persists `abnormalCount` in `SERVER_SCOPE`: triggers `FIRE_ALARM` only after **3 consecutive cycles** (5s each) where `temperature >= 40°C` or `smoke >= 400 mV`, distinguishing transient spikes from sustained hazards. | Layer 3 (CoreIOT) |
| **T13** | 0.5 | Sending alert notifications when data exceeds a threshold | Connected to the **`Created`** output of the `Create Fire Alarm` node in the RuleChain to notify lab operators (via Telegram Bot / Backend Webhook). Because CoreIOT emits `Created` only once until the alarm is `Cleared`, **each overheat episode triggers exactly one notification**, preventing alert fatigue. | Layer 3 (CoreIOT) |
| **T15** | 2.0 | IoT Gateway on CoreIOT synchronized with the local IoT Gateway | The laptop Gateway connects via **CoreIOT Gateway MQTT API** (`v1/gateway/connect`, `v1/gateway/telemetry`, `v1/gateway/attributes`, `v1/gateway/rpc`) to synchronize both child devices (`Fire_Sensor_Test` & `Fire_Actuator_Test`). Device presence and buzzer state after remote mute stay consistent on both sides. | Layer 2 ↔ Layer 3 |
| **N05** *(Bonus)* | +1.0 | Custom-designed mobile app | Adapted React Native (Expo) mobile app + Spring Boot backend tailored to the **Laboratory / Practice Room** scope, wired to live Gateway/CoreIOT data for monitoring, alert notifications, Lab Maintenance Mode, and remote mute. | Layer 4 (Application) |
| **Total** | **8.0 (+1.0)** | **Maximum 8/8 Technology points (+1.0 Bonus if N05 is completed)** | | |

### 2.3.2. Technologies Outside the T01–T15 List

In accordance with Section 2 of the project requirements, supplementary technologies used outside the standard list are documented below:
1. **Eclipse Mosquitto (Local MQTT Broker):** Acts as the internal pub/sub message bus on port `1883` over the lab Wi-Fi hotspot (`gateway/mosquitto.conf`), decoupling local hardware communication from Internet/Cloud connectivity.
2. **FreeRTOS Multi-Tasking & Local Fail-Safe on YoloUNO (Node 2):** The firmware separates execution on Core 1 into 3 tasks: `safety` (Priority 2 — 1s ADC smoke sampling, 5s alarm cycle, 15s Gateway heartbeat check, buzzer control), `ring` (Priority 1 — non-blocking single-slot queue for WS2812 LED updates), and Arduino `loop` (Priority 1 — WebServer & MQTT). This guarantees that network stalls never delay the buzzer.
3. **Spring Boot 3.4 + PostgreSQL + React Native (Expo):** Extended application tier for persistent incident logging, JWT authentication, and mobile operator access.
4. **Telegram Bot API (via CoreIOT REST API Call Node):** Real-time push notification channel for T13 without requiring paid SMS infrastructure.

### 2.3.3. Reused vs. Group-Developed Components

| Component | Origin | Details |
| :--- | :--- | :--- |
| **`be/` (Spring Boot) & `fe/` (React Native) Codebase** | **Reused & Adapted** from a prior project (*Smart Fire/Smoke Alert System* — smart home domain) | Retained JWT authentication, device/alert/history CRUD, and base UI screens; **adapted by the group** to fix API contract mismatches, replace smart-home mock data (`Cooking Mode`) with laboratory context (`Lab Maintenance Mode`), and integrate live Gateway/CoreIOT webhooks and RPCs. |
| **CoreIOT Dashboard Template** | **Reused base template** from CoreIOT (`Classroom air`) | Reconfigured data sources, buzzer/LED status widgets, alarm history table, and the `setBuzzer` RPC control button. |
| **T01 Custom Tasmota Build (`hw/tasmota/`)** | **100% Group-Developed** | Pinned `v16.0.0` build script, enabled `USE_AHT2x`, authored `aht2x-fresh-sample.patch` (rejecting stale samples > 30s), and configured `Rule1` for 5s telemetry. |
| **T07 YoloUNO Firmware (`hw/firmware/`)** | **100% Group-Developed** | Full FreeRTOS `safety`/`ring` architecture, `alarm_logic` library with 825 lines of native unit tests, embedded Web UI, and local fallback logic. |
| **T08 + T10 + T15 Local Gateway (`gateway/`)** | **100% Group-Developed** | Python service for dual-node aggregation, heartbeat emission, RPC routing with ACK/replay, CoreIOT Gateway MQTT API integration, and Local UI. |
| **T12 + T13 CoreIOT RuleChain** | **100% Group-Developed** | 3-cycle consecutive threshold filter, `SERVER_SCOPE` state persistence, `setAlarm` activation/recovery RPCs, and deduplicated T13 notification branch. |

---

## 2.4. Hardware & Interface Contracts

### 2.4.1. Hardware Configuration of the Two Nodes

| Node | MCU | Sensors / Actuators | Pin Mapping (Candidate — verify on board) | Role |
| :--- | :--- | :--- | :--- | :--- |
| **Node 1 (T01)** | OhStem YoloUNO (ESP32-S3) | AM2301B (AHT2x, I2C `0x38`) | `GPIO11` (SDA), `GPIO12` (SCL), `3.3V`, `GND` | Reads temperature (°C) & humidity (%) every 5s |
| **Node 2 (T07)** | OhStem YoloUNO (ESP32-S3) | SEN0570 (Analog Smoke), MKE-M03 (Buzzer), WS2812 (12-LED Ring) | `GPIO1` (ADC1 — SEN0570, `3.3V`), `GPIO5` (Buzzer, `5V`), `GPIO7` (WS2812 DI, `5V`) | Reads smoke (mV), drives buzzer/LED, hosts WebServer `:80`, runs local fallback |

> **ESP32-S3 GPIO Safety Notes:** `ADC2` (`GPIO11–20`) cannot be read reliably while Wi-Fi is active, so smoke input remains on `ADC1` (`GPIO1`). Avoid `GPIO45` (onboard LED / strapping), `GPIO19/20` (native USB), `GPIO26–32` (SPI flash), and `GPIO35–37` (octal PSRAM). LED brightness is capped at `LED_BRIGHTNESS = 40/255` to prevent USB brownouts.

### 2.4.2. Local MQTT Contract (Mosquitto Broker — `gateway/mosquitto.conf`)

| Direction | Topic | QoS / Retain | Payload Format & Gateway Handling Rules (T08) |
| :--- | :--- | :--- | :--- |
| Node 1 → GW | `tele/lab_node1/SENSOR` | QoS 0, non-retain | Tasmota JSON (`TempUnit: "C"`). Gateway extracts `Temperature` & `Humidity` from the **first object other than `"Global"`**. Timeout > 30s without a fresh reading raises a *sensor fault* (never repeat stale values or zero-fill). |
| Node 1 → GW | `tele/lab_node1/LWT` | QoS 0, **retained** | `Online` / `Offline` |
| Node 2 → GW | `lab/node2/state` | QoS 0, non-retain | `{"smoke":420,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}` (`smoke: -1` indicates an invalid ADC sample, not clean air). |
| Node 2 → GW | `lab/node2/status` | QoS 0, **retained** | `online` / `offline` (LWT). When transitioning to `online`, Gateway **replays** the last forwarded `setAlarm` (+ `setBuzzer(false)` if muted). |
| GW → Node 2 | `lab/gateway/heartbeat` | QoS 0, non-retain | Published every **5s**, **only while the CoreIOT Cloud session is active**. After 15s without heartbeat, Node 2 switches LEDs to dim yellow and enables `LOCAL_ALARM` protection. |
| GW → Node 2 | `lab/actuator/cmd` | **QoS 1, non-retain** | Payload `< 512 bytes`, must include a valid `id`: `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` or `{"id":18,"method":"setBuzzer","params":false}`. |
| Node 2 → GW | `lab/node2/ack` | QoS 0, non-retain | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` (emitted only after `lab/node2/state` publishes successfully). |

### 2.4.3. Gateway ↔ CoreIOT Cloud Contract (T08 & T15)

The laptop Gateway authenticates with **1 Gateway Access Token** on CoreIOT via the **CoreIOT Gateway MQTT API**:
- **Register Child Devices (`v1/gateway/connect`):**
  - `{"device": "Fire_Sensor_Test"}`
  - `{"device": "Fire_Actuator_Test"}`
- **Aggregate & Publish Telemetry (`v1/gateway/telemetry`):**
  - Combine `temperature` (Node 1) and `smoke` (Node 2) into a single record for `Fire_Sensor_Test` (satisfying `typeof msg.temperature === "number" && typeof msg.smoke === "number"` in RuleChain T12):
    ```json
    {
      "Fire_Sensor_Test": [{"ts": 1765460000000, "values": {"temperature": 47.0, "smoke": 500}}],
      "Fire_Actuator_Test": [{"ts": 1765460000000, "values": {"buzzerStatus": true, "ledStatus": true}}]
    }
    ```
- **Receive & Respond to RPC (`v1/gateway/rpc`):**
  - CoreIOT dispatches `{"device": "Fire_Actuator_Test", "data": {"id": 1, "method": "setAlarm" | "setBuzzer", "params": ...}}`.
  - Gateway forwards the command to `lab/actuator/cmd`, awaits `lab/node2/ack`, replies to `v1/gateway/rpc`, and updates actuator telemetry on CoreIOT for state verification (T15).

---

## 2.5. Core Sequence Diagrams

### 2.5.1. Flow 1: Fire Detection (3 Consecutive Cycles) → T13 Notification → Remote Mute → Recovery

```mermaid
sequenceDiagram
    autonumber
    participant N1 as Node 1 (Tasmota AM2301B)
    participant N2 as Node 2 (YoloUNO SEN0570 + Actuator)
    participant GW as Local Gateway (T08 + Mosquitto)
    participant CI as CoreIOT RuleChain (T12 + T15)
    participant Noti as Notification Channel (T13 - Telegram/App)

    loop Every 5s (3 consecutive abnormal cycles: T >= 40°C or Smoke >= 400 mV)
        N1->>GW: tele/lab_node1/SENSOR (Temperature)
        N2->>GW: lab/node2/state (smoke, buzzerStatus, ledStatus)
        GW->>CI: v1/gateway/telemetry (Fire_Sensor_Test: {temperature, smoke})
        CI->>CI: Increment abnormalCount (1 -> 2 -> 3)<br/>fireStatus: WARNING -> FIRE_ALARM
    end

    Note over CI: Count reaches 3 -> Create Fire Alarm emits "Created" (once only)
    par Activate Alarm Outputs & Notify Operators
        CI->>Noti: [T13] Send 1 fire alert notification to lab operators
    and
        CI->>GW: v1/gateway/rpc (Fire_Actuator_Test: setAlarm(true, true))
        GW->>N2: lab/actuator/cmd (QoS 1, non-retain, id)
        N2->>N2: Turn on MKE-M03 buzzer & red LED ring
        N2->>GW: lab/node2/state + lab/node2/ack
        GW->>CI: v1/gateway/telemetry (buzzerStatus=true, ledStatus=true) & RPC response
    end

    Note over CI,N2: Operator clicks "Mute Buzzer" on CoreIOT Dashboard (T11) / Local UI (T10) / App
    CI->>GW: v1/gateway/rpc (Fire_Actuator_Test: setBuzzer(false))
    GW->>N2: lab/actuator/cmd (setBuzzer: false)
    N2->>N2: Mute buzzer (keep red LED on while FIRE_ALARM persists)
    N2->>GW: lab/node2/state (buzzerStatus=false, ledStatus=true, muted=true) + ack
    GW->>CI: v1/gateway/telemetry (buzzerStatus=false, ledStatus=true)

    Note over N1,CI: Readings return to normal (T < 40°C and Smoke < 400 mV)
    GW->>CI: v1/gateway/telemetry (normal)
    CI->>CI: Reset abnormalCount = 0, Clear Fire Alarm ("Cleared")
    CI->>GW: v1/gateway/rpc (setAlarm(false, false))
    GW->>N2: lab/actuator/cmd (setAlarm: false, false)
    N2->>N2: Turn off buzzer & restore dim green LED (NORMAL)
```

### 2.5.2. Flow 2: Fail-Safe Local Fallback on Cloud / Gateway Outage

```mermaid
sequenceDiagram
    autonumber
    participant N2 as Node 2 (YoloUNO - Safety Task)
    participant GW as Local Gateway (T08)
    participant CI as CoreIOT Cloud

    Note over GW,CI: Internet outage or CoreIOT disconnect
    GW--xCI: CoreIOT MQTT session lost
    GW->>GW: Stop publishing lab/gateway/heartbeat

    Note over N2: After 15s (GATEWAY_STALE_MS) without heartbeat
    N2->>N2: gatewayOnline = false<br/>LED ring turns dim yellow (Local Mode)

    alt Smoke >= 400 mV for 3 consecutive 5s cycles
        N2->>N2: Trigger LOCAL_ALARM: Sound buzzer + red LED<br/>(Lab staff can still mute locally via Web Server :80)
    end

    Note over GW,CI: Cloud connectivity restored
    GW->>CI: Reconnect CoreIOT Gateway MQTT
    GW->>N2: Resume lab/gateway/heartbeat (every 5s)
    N2->>N2: gatewayOnline = true, resync state with Cloud
```

---

## 2.6. Alarm State Matrix & Decision Rules

| State (`fireStatus`) | Trigger Condition | Buzzer (MKE-M03) | LED Ring (WS2812) | Notification (T13) |
| :--- | :--- | :---: | :--- | :--- |
| `NORMAL` (Gateway Online) | `T < 40°C` and `Smoke < 400 mV` | OFF | Dim Green | None |
| `NORMAL` (Gateway Offline) | No `lab/gateway/heartbeat` > 15s, smoke normal | OFF | Dim Yellow | None |
| `WARNING` | 1 or 2 consecutive abnormal cycles | OFF | Dim Green | None (noise filtering) |
| `FIRE_ALARM` (Active) | **3 consecutive abnormal cycles** (`T >= 40` or `Smoke >= 400`) | **ON** | **Bright Red** | **Sent once** (`Created` branch) |
| `FIRE_ALARM` (Muted) | Active `FIRE_ALARM`, after `setBuzzer(false)` remotely or locally | OFF | **Bright Red** (hazard active) | Not re-sent |
| `LOCAL_ALARM` | Gateway offline > 15s and `Smoke >= 400 mV` for 3 consecutive cycles | **ON** | **Bright Red** | Local audible/visual alert |
