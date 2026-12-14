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
    F1 --> F1a["Read temperature & humidity via I2C<br/>(Node 1: AM2301B on Tasmota, 5 s publish cadence)"]
    F1 --> F1b["Read analog smoke level via ADC1<br/>(Node 2: SEN0570 on YoloUNO, 1s sample, 5s cycle)"]
    F1 --> F1c["Monitor presence and sensor faults<br/>(LWT, 30 s temperature timeout, smoke = -1 invalid)"]

    Root --> F2["2. Local Gateway Aggregation & Routing"]
    F2 --> F2a["Aggregate new, valid temperature and smoke samples<br/>At most one sensor record every 5 s"]
    F2 --> F2b["Synchronize 2 child devices to CoreIOT<br/>via CoreIOT Gateway MQTT API"]
    F2 --> F2c["Route RPCs and reconcile reported outputs<br/>against persisted desired alarm and mute state"]
    F2 --> F2d["Publish a heartbeat every 5 s<br/>only with a connected session and cloud activity in the last 12 s"]

    Root --> F3["3. Smart Processing & Deduplicated Alerting"]
    F3 --> F3a["Time-series noise filtering (RuleChain)<br/>3 consecutive abnormal records (T ≥ 40 °C or smoke ≥ 400 mV, provisional until Phase 5 calibration)"]
    F3 --> F3b["Automatic alarm activation / clearing<br/>RPC setAlarm(true/false)"]
    F3 --> F3c["Planned T13 notification<br/>One per fire alarm episode via the Created branch"]

    Root --> F4["4. Local Alarm & Fail-Safe Control"]
    F4 --> F4a["Safety task (priority 2) drives MKE-M03 buzzer<br/>Ring task (priority 1) draws WS2812 LED ring"]
    F4 --> F4b["Local fallback mode<br/>Apply the board smoke rule when the heartbeat is stale"]
    F4 --> F4c["On-device Web Server on YoloUNO (Port 80)<br/>view status, local mute, 2s self-test"]

    Root --> F5["5. Multi-Channel Monitoring & Management"]
    F5 --> F5a["Planned T10 laptop UI<br/>Monitor readings, acknowledge alerts and mute locally"]
    F5 --> F5b["Exported CoreIOT dashboard<br/>Historical charts, fire status and remote mute (rebinding pending)"]
    F5 --> F5c["Planned N05 mobile integration<br/>Lab alerts, remote mute and Lab Maintenance Mode"]
```

---

## 2.2. Feature Layering (System Architecture)

The target system is structured into **4 architectural layers** following the IoT Gateway model. Section 2.3 distinguishes repository artifacts from work in review or still planned.

```mermaid
flowchart LR
    subgraph L1["Layer 1: Sensors & Actuators"]
        N1["Node 1 — YoloUNO #1 (T01)<br/>Custom Tasmota v16.0.0<br/>AM2301B (I2C 0x38)<br/>Temperature (°C) & Humidity (%)"]
        N2["Node 2 — YoloUNO #2 (T07)<br/>FreeRTOS Firmware + WebServer :80<br/>SEN0570 (Smoke ADC1) + MKE-M03 (Buzzer)<br/>+ WS2812 (LED Ring) + Local Fallback"]
    end

    subgraph L2["Layer 2: Local Communication & Local IoT Gateway (Laptop)"]
        BR["Local MQTT Broker<br/>Mosquitto (TLS :8883)"]
        GW["Local IoT Gateway Service (T08, in review)<br/>Python (paho-mqtt + FastAPI)<br/>Aggregation, RPC routing, heartbeat and reconciliation"]
        LUI["Local Gateway UI (T10, planned)<br/>Laptop monitoring, acknowledgment and mute"]
    end

    subgraph L3["Layer 3: CoreIOT Cloud Platform"]
        CGW["CoreIOT Gateway Device (T15, in review)<br/>2 child devices: Fire_Sensor_Test & Fire_Actuator_Test"]
        RC["RuleChain: Fire Alarm Detection (T12)<br/>Counts consecutive abnormal sensor records"]
        DASH["CoreIOT Dashboard (T11 export)<br/>Temp/Smoke Charts, Status & Mute RPC"]
        NOTI["Alert Notification (T13, planned)<br/>Telegram or webhook from the Created branch"]
    end

    subgraph L4["Layer 4: Extended Application (Reused As-Is)"]
        BE["Spring Boot REST API + PostgreSQL (be/)"]
        FE["React Native / Expo Mobile App (fe/)<br/>Lab integration planned (N05)"]
    end

    N1 -- "MQTT: tele/lab_node1/SENSOR & LWT" --> BR
    N2 <-- "MQTT: lab/node2/state, ack, status<br/>lab/actuator/cmd, lab/gateway/heartbeat" --> BR
    BR <--> GW
    LUI <-.-> GW
    GW <-- "CoreIOT Gateway MQTT API<br/>v1/gateway/connect, telemetry, attributes, rpc" --> CGW
    CGW --> RC
    CGW --> DASH
    RC -- "RPC: setAlarm" --> CGW
    DASH -- "Mute RPC: setBuzzer(false)" --> CGW
    RC -. "Alarm Created (once per episode)" .-> NOTI
    NOTI -. "Planned webhook option" .-> BE
    GW -. "Planned N05 alert and mute bridge" .-> BE
    BE <--> FE
```

### Layer Breakdown

| Layer | Core Components | Primary Responsibilities |
| :--- | :--- | :--- |
| **Layer 1 — Sensors & Actuators** | **Node 1** (YoloUNO + Tasmota + AM2301B), **Node 2** (YoloUNO + SEN0570 + MKE-M03 + WS2812) | Acquire temperature, humidity and smoke, drive the alarm outputs, host the on-device web server (`:80`), and apply the local smoke rule when the gateway heartbeat is stale. |
| **Layer 2 — Local Communication & Gateway** | **Mosquitto MQTT Broker**, **Local IoT Gateway (Python)**, **Local Gateway UI** | Carry MQTT over the lab hotspot, aggregate readings, relay CoreIOT RPCs, and issue heartbeats. The planned laptop UI will monitor and control locally without Internet access. |
| **Layer 3 — CoreIOT Platform** | **CoreIOT Gateway**, **RuleChain (`Fire Alarm Detection`)**, **Dashboard**, **Alert Notification** | Manage child devices, track cloud alarm state, display telemetry, and dispatch remote mute RPCs. T13 notifications on alarm creation are planned. |
| **Layer 4 — Application Layer** | **Backend (`be/` — Spring Boot + PostgreSQL)**, **Mobile App (`fe/` — React Native Expo)** | Reuse the existing device and alert application as-is. Lab-specific features, including Lab Maintenance Mode and live gateway integration, are planned. |

---

## 2.3. Technology Element Mapping

### 2.3.1. Mapping to Course Technology Elements & Bonus Features (Sections 3.1 & 3.3)

| Code | Points | Technology Element (Course Spec) | Implementation in This Project | Layer | Status |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **T01** | 0.5 | Sensor using the I2C interface on Tasmota | Custom **Tasmota v16.0.0** build (`USE_AHT2x` and 30 s fresh-sample patch) for **Node 1**, with an AM2301B at I2C `0x38` and `Rule1` for 5 s telemetry. Flashing, pin confirmation and payload capture are pending. | Layer 1 (Sensors) | In progress |
| **T07** | 1.0 | On-device web server (self-implemented – local display and control) | **Node 2** firmware includes an embedded page on port `80` for smoke and output status, local mute, a 2 s self-test and broker host configuration in NVS. On-device and phone checks are pending. | Layer 1 (Actuators) | In progress |
| **T08** | 1.0 | IoT Gateway implemented on a PC (or Raspberry Pi): aggregates data, sends to CoreIOT, routes RPCs | The Python gateway aggregates node telemetry and routes CoreIOT RPCs to `lab/actuator/cmd`. See §2.4 for the interface contracts. | Layer 2 (Gateway) | In review |
| **T10** | 1.0 | Monitoring and control interface on the local IoT Gateway | Connect the existing mock UI to the local gateway API for live readings, node and output status, local acknowledgment, and mute. | Layer 2 (Gateway UI) | Planned |
| **T11** | 1.0 | Using templates to develop the application, design dashboards, and monitor and control remotely | `lab_fire_alarm_system.json` exports temperature and smoke charts, fire status and alarm history, output status, and a two-way **Mute Buzzer** RPC. Widget rebinding to the gateway child devices is pending. | Layer 3 (CoreIOT) | In progress |
| **T12** | 1.0 | Using RuleChain to develop smart features | `fire_alarm_detection.json` persists `abnormalCount` and `fireStatus` in `SERVER_SCOPE`. Three consecutive accepted abnormal records trigger `FIRE_ALARM` (`temperature >= 40 °C` or `smoke >= 400 mV`, provisional until Phase 5 calibration). The gateway emits at most one sensor record every 5 s. The current chain requires both fields, so three accepted records can span more than three publish cycles. Partial-record support and threshold calibration are pending. | Layer 3 (CoreIOT) | In progress |
| **T13** | 0.5 | Sending alert notifications when data exceeds a threshold | Add a Telegram or webhook notification to the **`Created`** output of `Create Fire Alarm`, so later telemetry in the same alarm episode does not send another notification. | Layer 3 (CoreIOT) | Planned |
| **T15** | 2.0 | IoT Gateway on CoreIOT synchronized with the local IoT Gateway | The laptop gateway uses the CoreIOT Gateway MQTT API to register `Fire_Sensor_Test` and `Fire_Actuator_Test` and report state from both nodes. | Layer 2 ↔ Layer 3 | In review |
| **N05** *(Bonus)* | +1.0 | Custom-designed mobile app | Adapt the reused Expo app and Spring Boot backend for lab workflows, including notifications, Lab Maintenance Mode and remote mute via the planned integration. | Layer 4 (Application) | Planned |
| **Total** | **8.0 (+1.0)** | **Maximum 8/8 Technology points (+1.0 Bonus if N05 is completed)** | | | |

### 2.3.2. Technologies Outside the T01–T15 List

In accordance with Section 2 of the project requirements, supplementary technologies used or planned outside the standard list are:
1. **Eclipse Mosquitto (Local MQTT Broker):** Provides local MQTT over TLS on port `8883` over the lab hotspot (`gateway/mosquitto.conf`). Clients verify the broker using the lab CA or provisioned broker identity. The broker checks each login and applies a per-client access control list (ACL). The gateway uses separate system trust roots for MQTT over TLS to CoreIOT. See §2.4.2.
2. **FreeRTOS Multi-Tasking & Local Fail-Safe on YoloUNO (Node 2):** On Core 1, `safety` (priority 2) samples smoke every 1 s, evaluates the smoke rule every 5 s, checks heartbeat age on each wake, and drives the buzzer. It queues color without waiting for `ring` (priority 1) to draw it. The Arduino `loop` (priority 1) handles the web server and MQTT separately from the safety task.
3. **Spring Boot 3.4 + PostgreSQL + React Native (Expo):** Reused application stack for authentication, device management and alert history. Its lab integration is planned.
4. **Telegram Bot API (via CoreIOT REST API Call Node):** A planned notification option for T13. No notification node is wired into the current rule chain.

### 2.3.3. Reused vs. Group-Developed Components

| Component | Origin | Details | Status |
| :--- | :--- | :--- | :--- |
| **`be/` (Spring Boot) & `fe/` (React Native) Codebase** | Reused as-is from the prior smart-home project | Existing authentication, device and alert management, and app screens. The frontend still uses Cooking Mode. | Done |
| **N05 Lab Integration** | Planned adaptation of `be/` and `fe/` | Lab Maintenance Mode, webhook integration and the gateway bridge are planned. | Planned |
| **T11 CoreIOT Dashboard Template** | Reused CoreIOT `Classroom air` base template | Dashboard export exists with output status, alarm history and the mute RPC button. Widget rebinding is pending. | In progress |
| **T01 Custom Tasmota Build (`hw/tasmota/`)** | Group build kit and patch on upstream Tasmota | Pinned `v16.0.0`, `USE_AHT2x`, fresh-sample patch and `Rule1` setup. Hardware verification is pending. | In progress |
| **T07 YoloUNO Firmware (`hw/firmware/`)** | Group-developed firmware | `safety`/`ring` tasks, `alarm_logic` library with 51 native unit tests, embedded web UI, and local fallback. Hardware verification is pending. | In progress |
| **T08 + T15 Local Gateway (`gateway/`)** | Group-developed Python service | Aggregation, cloud-gated heartbeat, RPC routing and CoreIOT device integration. | In review |
| **Local MQTT Broker Access Control** | Group configuration for Mosquitto | Client logins and per-client topic ACLs. | In progress |
| **T10 Local Gateway UI** | Adaptation of the existing UI mockup | Connect the mockup to the gateway API. | Planned |
| **T12 CoreIOT RuleChain** | Group-configured CoreIOT rule chain | Existing threshold filter, server attributes, and activation/clear RPCs. Calibration and partial-record support are pending. | In progress |
| **T13 Notification** | Planned extension to the rule chain | Connect `Created` to the chosen notification channel. | Planned |

---

## 2.4. Hardware & Interface Contracts

### 2.4.1. Hardware Configuration of the Two Nodes

| Node | MCU | Sensors / Actuators | Pin Mapping (Candidate — verify on board) | Role |
| :--- | :--- | :--- | :--- | :--- |
| **Node 1 (T01)** | OhStem YoloUNO (ESP32-S3) | AM2301B (AHT2x, I2C `0x38`) | `GPIO11` (SDA), `GPIO12` (SCL), `3.3V`, `GND` | Publishes temperature (°C) and humidity (%) on the configured 5 s cadence |
| **Node 2 (T07)** | OhStem YoloUNO (ESP32-S3) | SEN0570 (Analog Smoke), MKE-M03 (Buzzer), WS2812 (12-LED Ring) | `GPIO1` (ADC1 — SEN0570, `3.3V`), `GPIO5` (Buzzer, `5V`), `GPIO7` (WS2812 DI, `5V`) | Reads smoke (mV), drives buzzer/LED, hosts WebServer `:80`, runs local fallback |

> **ESP32-S3 GPIO Safety Notes:** `ADC2` (`GPIO11–20`) cannot be read reliably while Wi-Fi is active, so smoke input remains on `ADC1` (`GPIO1`). Avoid `GPIO45` (strapping and onboard LED on many YoloUNO revisions), `GPIO19/20` (native USB), `GPIO26–32` (SPI flash), and `GPIO35–37` (octal PSRAM where fitted). LED brightness is capped at `LED_BRIGHTNESS = 40/255` to reduce current draw.

### 2.4.2. Local MQTT Contract (Mosquitto Broker — `gateway/mosquitto.conf`)

**Broker login and ACLs (In progress):** The authenticated Mosquitto configuration requires each client to log in and restricts its MQTT topic access by client:

- `gateway` reads `tele/lab_node1/#` and `lab/node2/#`; writes `lab/actuator/cmd` and `lab/gateway/heartbeat`.
- `node1` writes its `tele/` and `stat/` topics and reads its Tasmota command topics.
- `node2` writes `lab/node2/#` and reads `lab/actuator/cmd` and `lab/gateway/heartbeat`.

If the gateway loses its local broker connection, it reports both nodes offline. After reconnecting, it restores presence from the retained status topics. A fresh valid temperature message can also mark Node 1 online.

| Direction | Topic | QoS / Retain | Payload Format & Gateway Handling Rules (T08) |
| :--- | :--- | :--- | :--- |
| Node 1 → GW | `tele/lab_node1/SENSOR` | QoS 0, non-retain | Tasmota JSON (`TempUnit: "C"`). Use the first object other than `Global` with a numeric `Temperature`. Numeric `Humidity` is optional. The gateway raises a temperature sensor fault after 30 s without a valid temperature, measured from startup if none has arrived. |
| Node 1 → GW | `tele/lab_node1/LWT` | QoS 0, **retained** | `Online` / `Offline` |
| Node 2 → GW | `lab/node2/state` | QoS 0, non-retain | `{"smoke":420,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}`. `smoke: -1` means invalid ADC input, not clean air. |
| Node 2 → GW | `lab/node2/status` | QoS 0, **retained** | `online` / `offline` (presence and LWT). Smoke is eligible for aggregation only while Node 2 is online. |
| GW → Node 2 | `lab/gateway/heartbeat` | QoS 0, non-retain | Every 5 s by default while locally connected and the CoreIOT session is connected with cloud activity (CONNACK, PUBACK or an inbound message) in the last 12 s. The default cloud keepalive is 10 s. When heartbeat age exceeds 15 s, Node 2 enables fallback and uses dim yellow if the ring is idle. |
| GW → Node 2 | `lab/actuator/cmd` | **QoS 0, non-retain** | Payload `< 512 bytes`. The gateway generates 32-character hexadecimal string IDs. The board also accepts integer IDs, as in `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` and `{"id":18,"method":"setBuzzer","params":false}`. |
| Node 2 → GW | `lab/node2/ack` | QoS 0, non-retain | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` (emitted only after `lab/node2/state` publishes successfully). |

### 2.4.3. Gateway ↔ CoreIOT Cloud Contract (T08 & T15)

The laptop Gateway authenticates with **1 Gateway Access Token** on CoreIOT via the **CoreIOT Gateway MQTT API**:
- **Register Child Devices (`v1/gateway/connect`):**
  - `{"device": "Fire_Sensor_Test"}`
  - `{"device": "Fire_Actuator_Test"}`
- **Aggregate & publish telemetry (`v1/gateway/telemetry`):** While connected to CoreIOT, emit at most one `Fire_Sensor_Test` record every 5 s by default. Include each sensor only if a new, valid sample arrived since the previous record. Temperature must have arrived less than 30 s ago; include its humidity when available. Smoke must be nonnegative and come from an online Node 2 state at most 15 s old. Send a partial record when only one alarm input qualifies, and no record when neither qualifies. The current rule chain ignores partial records; the pending T12 update is intended to accept them. Report Node 2 outputs separately under `Fire_Actuator_Test`.
- **Receive & respond to RPC (`v1/gateway/rpc`):** CoreIOT sends `setAlarm` or `setBuzzer` for `Fire_Actuator_Test`. The gateway forwards the command over local MQTT at QoS 0 and replies on the board's matching `lab/node2/ack`, or reports failure if no acknowledgment arrives within the default 4 s deadline. A newer successfully sent command can supersede a pending RPC before that deadline. The cloud sees output changes through Node 2's reported state, independently of the RPC response.
- **Reconcile desired outputs:** The gateway saves the desired output settings and mute flag to a local file across restarts. Cloud commands update the desired outputs; local mute requests and a board-reported mute during an active cloud alarm can set the flag. The gateway checks for mismatches every 3 s by default and when Node 2 comes online. With no sent command awaiting acknowledgment, it corrects an online board's fresh report outside `LOCAL_ALARM` by sending `setAlarm`, then `setBuzzer(false)` if muted. It does not retry individual commands or fetch authoritative cloud alarm state after a gateway outage.

**Local HTTP API for the planned T10 UI:** The gateway listens on `127.0.0.1:8000` by default. Its default CORS origins are `http://localhost:5173` and `http://127.0.0.1:5173`. Read-only endpoints are `GET /api/health`, `GET /api/state`, and `GET /api/devices`. Both `POST /api/ack` and `POST /api/mute` require a JSON object body (`{}` suffices) with `Content-Type: application/json` and, when configured, an `X-Gateway-Token` header. Acknowledgment records the current alarm episode locally without changing outputs. Mute sends `setBuzzer(false)` directly to `lab/actuator/cmd` when the local broker connection is available, without a cloud RPC. CoreIOT sees the result via Node 2 state telemetry when connected.

---

## 2.5. Core Sequence Diagrams

### 2.5.1. Flow 1: Fire Detection (3 Consecutive Cycles) → T13 Notification → Remote Mute → Recovery

This example uses the current rule chain (both fields required), the decision thresholds in §2.6, a healthy gateway and no active board fallback. T10 and T13 steps show planned integrations.

```mermaid
sequenceDiagram
    autonumber
    participant N1 as Node 1 (Tasmota AM2301B)
    participant N2 as Node 2 (YoloUNO SEN0570 + Actuator)
    participant GW as Local Gateway (T08 + Mosquitto)
    participant CI as CoreIOT (T11 Dashboard / T12 RuleChain / T15 Gateway)
    participant UI as Local Laptop UI (T10, planned)
    participant Noti as Telegram or Webhook (T13, planned)

    loop 5 s sensor publish cycle
        N1->>GW: tele/lab_node1/SENSOR (Temperature, whenever available)
        N2->>GW: lab/node2/state (smoke and output state, whenever available)
        opt At least one new valid field
            GW->>CI: v1/gateway/telemetry (new valid fields for Fire_Sensor_Test)
            alt Both fields present
                CI->>CI: Count accepted abnormal records (1 to 3)<br/>WARNING at 1 or 2, FIRE_ALARM at 3
            else One field present
                CI->>CI: Ignore partial record
            end
        end
    end

    Note over CI: Create Fire Alarm emits Created once per episode
    par Activate alarm outputs
        CI->>GW: v1/gateway/rpc (Fire_Actuator_Test, setAlarm)
        GW->>N2: lab/actuator/cmd (setAlarm, both outputs on, QoS 0)
        N2->>N2: Set buzzer and red ring outputs
        N2->>GW: lab/node2/state then lab/node2/ack
        GW->>CI: Output telemetry and RPC reply on ack
    and Planned notification
        CI-->>Noti: T13 notification on Created
    end

    alt Dashboard mute (T11)
        CI->>GW: v1/gateway/rpc (Fire_Actuator_Test, setBuzzer(false))
        GW->>N2: lab/actuator/cmd (setBuzzer(false))
    else Local mute (T10, planned)
        UI->>GW: POST /api/mute with a JSON object
        GW->>N2: lab/actuator/cmd (setBuzzer(false), no cloud RPC)
    end
    N2->>N2: Silence buzzer and keep the red ring
    N2->>GW: lab/node2/state (muted=true) then lab/node2/ack
    GW->>CI: Forward output telemetry when connected
    opt Dashboard RPC
        GW->>CI: RPC reply on board ack
    end

    GW->>CI: v1/gateway/telemetry (accepted normal record)
    CI->>CI: Reset abnormalCount and clear the cloud alarm
    CI->>GW: v1/gateway/rpc (setAlarm, both outputs off)
    GW->>N2: lab/actuator/cmd (setAlarm, both outputs off)
    N2->>N2: Return to NORMAL with a dim green ring
```

### 2.5.2. Flow 2: Fail-Safe Local Fallback on Cloud / Gateway Outage

```mermaid
sequenceDiagram
    autonumber
    participant N2 as Node 2 (YoloUNO - Safety Task)
    participant GW as Local Gateway (T08)
    participant CI as CoreIOT Cloud

    Note over GW,CI: Cloud outage interrupts activity or disconnects the session
    GW--xCI: Lose cloud session or recent cloud activity
    GW->>GW: Stop publishing lab/gateway/heartbeat

    Note over N2: Heartbeat age exceeds 15 s
    N2->>N2: gatewayOnline = false
    alt Three highs already counted and not reset by a normal cycle
        N2->>N2: Enter LOCAL_ALARM at the stale transition
    else Three highs not yet counted
        N2->>N2: Idle ring turns dim yellow if no output is active<br/>Enter LOCAL_ALARM if the count reaches 3 while stale
    end
    Note over N2: LOCAL_ALARM sounds the buzzer and draws red<br/>Board web UI can mute the buzzer without clearing the alarm

    GW->>CI: Restore connected session and recent cloud activity
    GW->>N2: Resume lab/gateway/heartbeat (every 5 s)
    N2->>N2: gatewayOnline = true<br/>The ring returns to dim green when idle
    opt LOCAL_ALARM still active
        N2->>N2: Keep the red ring and local alarm until 3 normal smoke cycles
    end
    N2->>GW: lab/node2/state
    opt Reconciliation finds a mismatch in a fresh report outside LOCAL_ALARM
        GW->>N2: lab/actuator/cmd (desired setAlarm, then setBuzzer(false) if muted)
    end
```

---

## 2.6. Alarm State Matrix & Decision Rules

**Cloud `fireStatus` — server attribute on `Fire_Sensor_Test`.** The current rule chain evaluates records containing both numeric fields. Its demonstration rule treats temperature ≥ 40 °C or smoke ≥ 400 mV as abnormal. The smoke threshold is provisional until Phase 5 calibration.

| Cloud State | Current Rule Chain Decision | Cloud Action |
| :--- | :--- | :--- |
| `NORMAL` | An accepted normal record resets the counter. | If an alarm clears, send `setAlarm` with both outputs off. |
| `WARNING` | 1 or 2 consecutive accepted abnormal records. | No board command. `WARNING` is cloud-only. |
| `FIRE_ALARM` | 3 consecutive accepted abnormal records. | On `Created`, send `setAlarm` with both outputs on. T13 plans one notification on that transition. Mute does not clear the alarm or create another notification. |

**Node 2 `fireStatus` — field in `lab/node2/state`.** The board evaluates smoke every 5 s against its local smoke threshold (400 mV, provisional until Phase 5 calibration). Invalid readings do not advance either local counter. The table shows operation outside the self-test.

| Node 2 State | Board Condition | Buzzer | LED Ring |
| :--- | :--- | :--- | :--- |
| `NORMAL` | No active local alarm and no active cloud output. | Off | Dim green with a fresh gateway heartbeat, dim yellow when stale. |
| `FIRE_ALARM` | Cloud output active and no local alarm. | On if requested and not muted. | Red when requested by the cloud alarm. A buzzer mute leaves the ring on for the usual two-output alarm. |
| `LOCAL_ALARM` | Stale gateway heartbeat and 3 high smoke cycles counted. Starts at the stale transition if the highs are already counted, unless a valid normal reading on that cycle resets the count. Clears only after 3 normal smoke cycles. | On at activation, off if muted. | Red even if the heartbeat returns. When the ring is idle again, its color follows heartbeat freshness. |
