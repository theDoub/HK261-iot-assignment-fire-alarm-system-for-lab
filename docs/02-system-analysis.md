# 2. Phân tích Hệ thống (System Analysis)

**Đề tài:** Hệ thống Báo cháy Thông minh cho Phòng Thực hành / Thí nghiệm (*Lab Fire Alarm System*)  
**Nền tảng:** CoreIOT Server + 2× OhStem YoloUNO (ESP32-S3) + Local IoT Gateway (Laptop)  
**Mô hình kết nối:** Mô hình **IoT Gateway** (có cơ chế dự phòng cục bộ — *local fail-safe fallback* khi mất mạng hoặc mất Gateway)

---

## 2.1. Phân rã Chức năng (Functional Decomposition)

Hệ thống báo cháy phòng thực hành/thí nghiệm được phân rã thành **5 nhóm chức năng chính** nhằm đảm bảo phát hiện cháy sớm, hạn chế báo động giả (nhiễu tức thời trong phòng lab), đảm bảo an toàn khi mất kết nối mạng, và đồng bộ điều khiển hai chiều giữa tại chỗ và từ xa:

```mermaid
flowchart TD
    Root["Hệ thống Báo cháy Phòng Thí nghiệm"]

    Root --> F1["1. Thu thập Dữ liệu Môi trường"]
    F1 --> F1a["Đọc nhiệt độ & độ ẩm qua I2C<br/>(Node 1: AM2301B trên Tasmota, chu kỳ 5s)"]
    F1 --> F1b["Đọc nồng độ khói analog ADC1<br/>(Node 2: SEN0570 trên YoloUNO, mẫu 1s, chu kỳ 5s)"]
    F1 --> F1c["Giám sát sức khỏe thiết bị & lỗi cảm biến<br/>(LWT Online/Offline, timeout 30s, smoke = -1)"]

    Root --> F2["2. Tổng hợp & Định tuyến tại Local Gateway"]
    F2 --> F2a["Gom dữ liệu đa nút (Aggregation)<br/>Nhiệt độ (Node 1) + Khói (Node 2)"]
    F2 --> F2b["Đồng bộ 2 thiết bị con lên CoreIOT<br/>qua CoreIOT Gateway MQTT API"]
    F2 --> F2c["Định tuyến lệnh RPC hai chiều & Replay trạng thái<br/>khi Node 2 khởi động lại"]
    F2 --> F2d["Phát nhịp tim (Heartbeat 5s) sang Node 2<br/>chỉ khi kết nối Cloud ổn định"]

    Root --> F3["3. Xử lý Thông minh & Cảnh báo Chống lặp"]
    F3 --> F3a["Lọc nhiễu theo chuỗi thời gian (RuleChain)<br/>3 chu kỳ liên tiếp vượt ngưỡng (T >= 40°C hoặc Smoke >= 400 mV)"]
    F3 --> F3b["Tự động kích hoạt / tắt báo động<br/>RPC setAlarm(true/false)"]
    F3 --> F3c["Gửi thông báo 1 lần / đợt quá nhiệt<br/>chống spam qua nhánh Created của Alarm"]

    Root --> F4["4. Cảnh báo & Điều khiển Tại chỗ (Fail-Safe)"]
    F4 --> F4a["Kích hoạt còi MKE-M03 & vòng LED WS2812<br/>trên task FreeRTOS ưu tiên cao (Priority 2)"]
    F4 --> F4b["Chế độ dự phòng cục bộ (Local Fallback)<br/>tự báo cháy bằng cảm biến khói khi mất Gateway > 15s"]
    F4 --> F4c["Web Server nội bộ trên YoloUNO (Port 80)<br/>xem trạng thái, tắt còi tại chỗ, self-test 2s"]

    Root --> F5["5. Giám sát, Xác nhận & Quản trị Đa kênh"]
    F5 --> F5a["Giao diện Local Gateway UI (mạng LAN)<br/>giám sát nhiệt độ/khói & xác nhận cảnh báo"]
    F5 --> F5b["CoreIOT Dashboard (Cloud)<br/>biểu đồ lịch sử, trạng thái & nút tắt còi từ xa"]
    F5 --> F5c["Ứng dụng Mobile (Mở rộng - N05)<br/>xem cảnh báo phòng lab, tắt còi, chế độ thí nghiệm"]
```

---

## 2.2. Phân tầng Kiến trúc Hệ thống (Feature Layering)

Hệ thống được tổ chức thành **4 tầng chức năng** rõ ràng theo chuẩn kiến trúc IoT Gateway:

```mermaid
flowchart LR
    subgraph L1["Tầng 1: Cảm biến & Chấp hành (Sensors & Actuators)"]
        N1["Node 1 — YoloUNO #1 (T01)<br/>Tasmota v16.0.0 Custom<br/>AM2301B (I2C 0x38)<br/>Nhiệt độ (°C) & Độ ẩm (%)"]
        N2["Node 2 — YoloUNO #2 (T07)<br/>Firmware FreeRTOS + WebServer :80<br/>SEN0570 (Khói ADC1) + MKE-M03 (Còi)<br/>+ WS2812 (LED Ring) + Local Fallback"]
    end

    subgraph L2["Tầng 2: Truyền thông Nội bộ & Local IoT Gateway (Laptop)"]
        BR["Local MQTT Broker<br/>Mosquitto (:1883)"]
        GW["Local IoT Gateway Service (T08)<br/>Python (paho-mqtt + FastAPI)<br/>Aggregate + RPC Router + Heartbeat + Replay"]
        LUI["Local Gateway UI (T10)<br/>Giám sát & Xác nhận cảnh báo LAN"]
    end

    subgraph L3["Tầng 3: Nền tảng CoreIOT Cloud (CoreIOT Platform)"]
        CGW["CoreIOT Gateway Device (T15)<br/>2 thiết bị con đồng bộ:<br/>Fire_Sensor_Test & Fire_Actuator_Test"]
        RC["RuleChain: Fire Alarm Detection (T12)<br/>3 lần liên tiếp vượt ngưỡng -> FIRE_ALARM"]
        DASH["CoreIOT Dashboard (T11)<br/>Biểu đồ nhiệt/khói, trạng thái & Mute RPC"]
        NOTI["Alert Notification (T13)<br/>Nhánh Created -> Telegram / Webhook<br/>(1 lần / đợt quá nhiệt)"]
    end

    subgraph L4["Tầng 4: Ứng dụng Mở rộng (Kế thừa & Cải tiến)"]
        BE["Spring Boot REST API + PostgreSQL<br/>(be/) Lưu lịch sử & quản lý phòng Lab"]
        FE["Mobile App React Native / Expo<br/>(fe/ - Bonus N05) Cho người trực Lab"]
    end

    N1 -- "MQTT: tele/lab_node1/SENSOR & LWT" --> BR
    N2 <-- "MQTT: lab/node2/state, ack, status<br/>lab/actuator/cmd, lab/gateway/heartbeat" --> BR
    BR <--> GW
    GW <--> LUI
    GW <-- "CoreIOT Gateway MQTT API<br/>v1/gateway/connect, telemetry, attributes, rpc" --> CGW
    CGW --> RC
    RC --> DASH
    RC -- "RPC: setAlarm / setBuzzer" --> CGW
    RC -- "Alarm Created (1 lần/đợt)" --> NOTI
    NOTI -- "Webhook" --> BE
    GW -. "Sync telemetry & remote mute" .-> BE
    BE <--> FE
```

### Chi tiết từng tầng

| Tầng | Thành phần chính | Nhiệm vụ cốt lõi |
| :--- | :--- | :--- |
| **Tầng 1 — Sensors & Actuators** | **Node 1** (YoloUNO + Tasmota + AM2301B), **Node 2** (YoloUNO + SEN0570 + MKE-M03 + WS2812) | Đo đạc thông số vật lý (nhiệt độ, độ ẩm, khói), hiển thị trạng thái bằng vòng LED, phát âm thanh cảnh báo bằng còi, cung cấp Web Server tại chỗ (`:80`) và tự bảo vệ (`LOCAL_ALARM`) khi mất kết nối Gateway. |
| **Tầng 2 — Local Communication & Gateway** | **Mosquitto MQTT Broker**, **Local IoT Gateway (Python)**, **Local Gateway UI** | Giao tiếp cục bộ trong mạng Wi-Fi hotspot của phòng lab; tổng hợp dữ liệu từ 2 nút vật lý; phát heartbeat 5s; giao tiếp chuẩn **CoreIOT Gateway MQTT API**; cung cấp giao diện giám sát & xác nhận cảnh báo không cần Internet. |
| **Tầng 3 — CoreIOT Platform** | **CoreIOT Gateway**, **RuleChain (`Fire Alarm Detection`)**, **Dashboard**, **Alert Notification** | Quản lý thiết bị con tập trung, xử lý logic lọc nhiễu 3 chu kỳ liên tiếp, quản lý vòng đời cảnh báo (`NORMAL → WARNING → FIRE_ALARM → NORMAL`), bắn thông báo không lặp cho người trực, trực quan hóa dữ liệu và gửi lệnh tắt còi từ xa. |
| **Tầng 4 — Application Layer** | **Backend (`be/` — Spring Boot + PostgreSQL)**, **Mobile App (`fe/` — React Native Expo)** | Mở rộng trải nghiệm cho cán bộ/sinh viên trực phòng thí nghiệm: lưu trữ lịch sử sự cố dài hạn, xem thông số trực tiếp, nhận thông báo, bật chế độ thí nghiệm/bảo trì (*Lab Maintenance Mode*) và tắt còi từ xa. |

---

## 2.3. Ánh xạ Tính năng với Danh mục Yếu tố Công nghệ (Technology Mapping)

### 2.3.1. Bảng ánh xạ các tiêu chí cốt lõi & điểm thưởng (Mục 3.1 & 3.3)

| Mã | Điểm | Yếu tố công nghệ (theo đề bài) | Áp dụng cụ thể trong đề tài | Tầng kiến trúc |
| :---: | :---: | :--- | :--- | :--- |
| **T01** | 0.5 | Cảm biến dùng giao tiếp I²C trên Tasmota | **Node 1** (YoloUNO #1) chạy bản build **Tasmota v16.0.0** tùy biến (`USE_AHT2x` + patch fresh-sample 30s), đọc nhiệt độ & độ ẩm từ cảm biến **AM2301B (AHT2x)** qua giao tiếp **I²C** (`0x38`, GPIO11/GPIO12), phát bản tin mỗi 5s qua `Rule1`. | Tầng 1 (Sensors) |
| **T07** | 1.0 | Web server tự viết trên thiết bị (hiển thị & điều khiển tại chỗ) | **Node 2** (YoloUNO #2) tích hợp Web Server tự viết trên port `80` (HTML/CSS/JS nhúng hoàn toàn, không phụ thuộc Internet) cho phép người ở phòng lab mở IP của board để xem nồng độ khói, trạng thái còi/LED/Gateway, tắt còi tại chỗ (*Mute*), kiểm tra còi/LED (*Self-test 2s*) và đổi IP broker lưu vào NVS. | Tầng 1 (Actuators) |
| **T08** | 1.0 | Local IoT Gateway trên PC/Laptop: gom dữ liệu lên CoreIOT & phân phối lệnh về đúng nút | Dịch vụ **Python Gateway** chạy trên laptop: thu nhiệt độ từ `tele/lab_node1/SENSOR` và khói + trạng thái từ `lab/node2/state`; tổng hợp và đẩy lên CoreIOT; nhận lệnh RPC (`setAlarm`, `setBuzzer`) từ CoreIOT định tuyến về `lab/actuator/cmd` có xác nhận ACK và cơ chế replay trạng thái khi board reconnect. | Tầng 2 (Gateway) |
| **T10** | 1.0 | Giao diện giám sát và điều khiển trên Local IoT Gateway | Giao diện Web chạy ngay trên laptop Gateway (phục vụ bởi FastAPI/WebSocket của Gateway) hiển thị trực tiếp nhiệt độ phòng lab, nồng độ khói, trạng thái online của 2 nút, trạng thái còi/đèn và cho phép người trực xác nhận cảnh báo / tắt còi trong mạng nội bộ. | Tầng 2 (Gateway UI) |
| **T11** | 1.0 | Dùng template CoreIOT phát triển ứng dụng, dashboard giám sát & điều khiển từ xa | Dashboard `lab_fire_alarm_system.json` trên CoreIOT gồm biểu đồ lịch sử nhiệt độ & khói, thẻ trạng thái cháy (`fireStatus`), lịch sử cảnh báo (`Fire Alarm History`), trạng thái còi/LED (`buzzerStatus`, `ledStatus`) và nút **Mute Buzzer** gửi RPC hai chiều `setBuzzer(false)`. | Tầng 3 (CoreIOT) |
| **T12** | 1.0 | Dùng RuleChain xây dựng tính năng thông minh | RuleChain `Fire Alarm Detection` (`fire_alarm_detection.json`) lưu biến đếm `abnormalCount` ở `SERVER_SCOPE`: chỉ kích hoạt `FIRE_ALARM` khi có **3 chu kỳ liên tiếp** (mỗi chu kỳ 5s) thỏa `temperature >= 40°C` hoặc `smoke >= 400 mV`, phân biệt rõ nhiễu thoáng qua với tình trạng quá nhiệt/khói kéo dài. | Tầng 3 (CoreIOT) |
| **T13** | 0.5 | Gửi thông báo cảnh báo khi dữ liệu vượt ngưỡng | Nối từ nhánh **`Created`** của node `Create Fire Alarm` trong RuleChain để gửi thông báo (Telegram Bot / Webhook về Backend) cho người trực phòng lab. Do CoreIOT chỉ kích hoạt nhánh `Created` một lần duy nhất cho đến khi Alarm được `Cleared`, hệ thống đảm bảo **mỗi đợt quá nhiệt chỉ gửi thông báo đúng 1 lần**, tránh spam. | Tầng 3 (CoreIOT) |
| **T15** | 2.0 | Đồng bộ IoT Gateway trên CoreIOT với Local IoT Gateway | Gateway trên laptop kết nối CoreIOT bằng **CoreIOT Gateway MQTT API** (`v1/gateway/connect`, `v1/gateway/telemetry`, `v1/gateway/attributes`, `v1/gateway/rpc`) để quản lý tập trung 2 thiết bị con (`Fire_Sensor_Test` & `Fire_Actuator_Test`). Trạng thái thiết bị và trạng thái còi sau lệnh tắt từ xa đồng bộ nhất quán giữa 2 phía. | Tầng 2 ↔ Tầng 3 |
| **N05** *(Bonus)* | +1.0 | Ứng dụng di động tự thiết kế (*Custom-designed mobile app*) | Điều chỉnh ứng dụng React Native (Expo) + Backend Spring Boot sang ngữ cảnh **Phòng Thực hành / Thí nghiệm**, kết nối dữ liệu thật từ Gateway & CoreIOT để xem thông số phòng lab, nhận thông báo cảnh báo, bật chế độ thí nghiệm và tắt còi từ xa. | Tầng 4 (Application) |
| **Tổng** | **8.0 (+1.0)** | **Đạt tối đa 8/8 điểm Technology (+1.0 điểm Bonus nếu hoàn thiện N05)** | | |

### 2.3.2. Các công nghệ ngoài danh mục T01–T15 được sử dụng

Theo yêu cầu mục 2 của đề bài, các công nghệ bổ trợ ngoài danh mục chuẩn được mô tả rõ như sau:
1. **Eclipse Mosquitto (Local MQTT Broker):** Đóng vai trò trung gian pub/sub nội bộ trên cổng `1883` trong mạng Wi-Fi hotspot của phòng lab (`gateway/mosquitto.conf`), tách biệt hoàn toàn giao tiếp phần cứng cục bộ với kết nối Internet ra CoreIOT.
2. **FreeRTOS Multi-Tasking & Local Fail-Safe trên YoloUNO (Node 2):** Kiến trúc firmware tách 3 tác vụ trên Core 1: `safety` (Priority 2 — đọc ADC khói mỗi 1s, quyết định báo động mỗi 5s, kiểm tra heartbeat Gateway 15s, điều khiển còi), `ring` (Priority 1 — cập nhật vòng LED WS2812 qua hàng đợi 1 phần tử không chặn), và Arduino `loop` (Priority 1 — WebServer & MQTT). Thiết kế này đảm bảo lỗi mạng hay treo socket không bao giờ làm trễ còi báo cháy.
3. **Spring Boot 3.4 + PostgreSQL + React Native (Expo):** Tầng ứng dụng mở rộng (lưu trữ lịch sử dài hạn, quản lý người dùng JWT, giao diện di động cho người trực lab).
4. **Telegram Bot API (qua CoreIOT REST API Call Node):** Kênh đẩy thông báo tức thời (T13) tới nhóm cán bộ trực phòng thí nghiệm mà không cần hạ tầng SMS trả phí.

### 2.3.3. Phân định phần Tái sử dụng vs. Phần Nhóm tự phát triển mới

| Thành phần | Nguồn gốc | Chi tiết |
| :--- | :--- | :--- |
| **Codebase `be/` (Spring Boot) & `fe/` (React Native)** | **Tái sử dụng & Cải tiến** từ dự án môn học trước (*Smart Fire/Smoke Alert System* — mô hình nhà ở) | Giữ lại bộ khung xác thực JWT, CRUD thiết bị/cảnh báo/lịch sử và bộ màn hình UI cơ bản; **nhóm tự sửa lại** toàn bộ hợp đồng API, loại bỏ dữ liệu giả lập Smart Home (`Cooking Mode`), chuyển sang ngữ cảnh phòng thí nghiệm và tích hợp Webhook/RPC thật với Gateway & CoreIOT. |
| **CoreIOT Dashboard Template** | **Tái sử dụng template nền** của CoreIOT (`Classroom air`) | Nhóm tự cấu hình lại toàn bộ data source, widget trạng thái còi/LED, lịch sử cảnh báo và nút RPC `setBuzzer`. |
| **T01 Custom Tasmota Build (`hw/tasmota/`)** | **Nhóm tự phát triển** | Script build ghim phiên bản `v16.0.0`, bật driver `USE_AHT2x`, tự viết patch `aht2x-fresh-sample.patch` (chống đọc dữ liệu cũ quá 30s) và bộ lệnh `Rule1` phát chu kỳ 5s. |
| **T07 Firmware YoloUNO (`hw/firmware/`)** | **Nhóm tự phát triển 100%** | Toàn bộ kiến trúc FreeRTOS `safety`/`ring`, thư viện `alarm_logic` kèm 825 dòng unit test (`native`), giao diện Web nhúng tại chỗ và cơ chế Local Fallback. |
| **T08 + T10 + T15 Local Gateway (`gateway/`)** | **Nhóm tự phát triển 100%** | Dịch vụ Python tổng hợp dữ liệu 2 nút, phát heartbeat, định tuyến RPC + replay, kết nối CoreIOT Gateway MQTT API và giao diện Local UI. |
| **T12 + T13 CoreIOT RuleChain** | **Nhóm tự phát triển 100%** | Thiết kế luồng lọc 3 chu kỳ liên tiếp, lưu thuộc tính `SERVER_SCOPE`, kích hoạt/tắt `setAlarm`, và nhánh thông báo chống lặp T13. |

---

## 2.4. Đặc tả Phần cứng & Hợp đồng Giao tiếp (Hardware & Interface Contracts)

### 2.4.1. Cấu hình phần cứng 2 nút thiết bị

| Nút | Vi điều khiển | Cảm biến / Chấp hành | Chân kết nối (Dự kiến — xác nhận trên board) | Vai trò |
| :--- | :--- | :--- | :--- | :--- |
| **Node 1 (T01)** | OhStem YoloUNO (ESP32-S3) | AM2301B (AHT2x, I²C `0x38`) | `GPIO11` (SDA), `GPIO12` (SCL), `3.3V`, `GND` | Đọc nhiệt độ (°C) & độ ẩm (%) mỗi 5s |
| **Node 2 (T07)** | OhStem YoloUNO (ESP32-S3) | SEN0570 (Khói Analog), MKE-M03 (Còi), WS2812 (Vòng 12 LED) | `GPIO1` (ADC1 — SEN0570, `3.3V`), `GPIO5` (Buzzer, `5V`), `GPIO7` (WS2812 DI, `5V`) | Đọc khói (mV), phát còi/LED, chạy WebServer `:80`, dự phòng cục bộ |

> **Lưu ý an toàn GPIO trên ESP32-S3:** Không dùng `ADC2` (`GPIO11–20`) để đọc cảm biến khói vì xung đột khi bật Wi-Fi; không dùng `GPIO45` (LED onboard/strapping), `GPIO19/20` (USB CDC), `GPIO26–32` (Flash), `GPIO35–37` (PSRAM). Vòng LED giới hạn độ sáng `LED_BRIGHTNESS = 40/255` tránh sụt áp USB.

### 2.4.2. Hợp đồng MQTT nội bộ (Local Broker — `gateway/mosquitto.conf`)

| Hướng | Topic | QoS / Retain | Định dạng Payload & Quy tắc xử lý tại Gateway (T08) |
| :--- | :--- | :--- | :--- |
| Node 1 → GW | `tele/lab_node1/SENSOR` | QoS 0, non-retain | JSON Tasmota (`TempUnit: "C"`). Gateway đọc `Temperature` & `Humidity` từ **object đầu tiên khác `"Global"`**. Timeout > 30s không có mẫu mới → báo lỗi cảm biến (*sensor fault*), không lặp giá trị cũ. |
| Node 1 → GW | `tele/lab_node1/LWT` | QoS 0, **retained** | `Online` / `Offline` |
| Node 2 → GW | `lab/node2/state` | QoS 0, non-retain | `{"smoke":420,"buzzerStatus":false,"ledStatus":false,"fireStatus":"NORMAL","muted":false,"gatewayOnline":true}` (`smoke: -1` là lỗi đọc ADC, không coi là bình thường). |
| Node 2 → GW | `lab/node2/status` | QoS 0, **retained** | `online` / `offline` (LWT). Khi chuyển `online`, Gateway **replay** lệnh `setAlarm` gần nhất (+ `setBuzzer(false)` nếu đang mute). |
| GW → Node 2 | `lab/gateway/heartbeat` | QoS 0, non-retain | Gửi mỗi **5s**, **chỉ gửi khi kết nối CoreIOT Cloud đang hoạt động**. Quá 15s mất heartbeat → Node 2 bật đèn vàng mờ và tự bảo vệ bằng luật khói cục bộ (`LOCAL_ALARM`). |
| GW → Node 2 | `lab/actuator/cmd` | **QoS 1, non-retain** | Payload `< 512 bytes`, luôn kèm `id` hợp lệ: `{"id":17,"method":"setAlarm","params":{"buzzerStatus":true,"ledStatus":true}}` hoặc `{"id":18,"method":"setBuzzer","params":false}`. |
| Node 2 → GW | `lab/node2/ack` | QoS 0, non-retain | `{"id":17,"success":true,"buzzerStatus":true,"ledStatus":true}` (chỉ gửi sau khi đã publish state mới thành công). |

### 2.4.3. Hợp đồng Gateway ↔ CoreIOT Cloud (T08 & T15)

Gateway trên laptop sử dụng **1 Access Token của thiết bị Gateway trên CoreIOT** và giao tiếp qua **CoreIOT Gateway MQTT API**:
- **Khai báo thiết bị con (`v1/gateway/connect`):**
  - `{"device": "Fire_Sensor_Test"}`
  - `{"device": "Fire_Actuator_Test"}`
- **Tổng hợp & đẩy Telemetry (`v1/gateway/telemetry`):**
  - Gom `temperature` (Node 1) + `smoke` (Node 2) thành một bản ghi cho `Fire_Sensor_Test` (thỏa điều kiện lọc `typeof msg.temperature === "number" && typeof msg.smoke === "number"` của RuleChain T12):
    ```json
    {
      "Fire_Sensor_Test": [{"ts": 1765460000000, "values": {"temperature": 47.0, "smoke": 500}}],
      "Fire_Actuator_Test": [{"ts": 1765460000000, "values": {"buzzerStatus": true, "ledStatus": true}}]
    }
    ```
- **Nhận & phản hồi lệnh điều khiển (`v1/gateway/rpc`):**
  - CoreIOT gửi xuống `{"device": "Fire_Actuator_Test", "data": {"id": 1, "method": "setAlarm" | "setBuzzer", "params": ...}}`.
  - Gateway chuyển thành lệnh trên `lab/actuator/cmd`, đợi `lab/node2/ack`, sau đó gửi phản hồi về `v1/gateway/rpc` và đẩy telemetry trạng thái mới lên CoreIOT để đối chiếu (T15).

---

## 2.5. Luồng Xử lý Chính (Sequence Diagrams)

### 2.5.1. Luồng 1: Phát hiện Cháy (3 chu kỳ liên tiếp) → Thông báo T13 → Tắt còi từ xa → Phục hồi

```mermaid
sequenceDiagram
    autonumber
    participant N1 as Node 1 (Tasmota AM2301B)
    participant N2 as Node 2 (YoloUNO SEN0570 + Còi/LED)
    participant GW as Local Gateway (T08 + Mosquitto)
    participant CI as CoreIOT RuleChain (T12 + T15)
    participant Noti as Kênh Thông báo (T13 - Telegram/App)

    loop Mỗi 5 giây (3 lần liên tiếp vượt ngưỡng: T >= 40°C hoặc Smoke >= 400 mV)
        N1->>GW: tele/lab_node1/SENSOR (Temperature)
        N2->>GW: lab/node2/state (smoke, buzzerStatus, ledStatus)
        GW->>CI: v1/gateway/telemetry (Fire_Sensor_Test: {temperature, smoke})
        CI->>CI: Cập nhật abnormalCount (1 -> 2 -> 3)<br/>fireStatus: WARNING -> FIRE_ALARM
    end

    Note over CI: Đạt count = 3 -> Node Create Fire Alarm xuất nhánh "Created" (đúng 1 lần)
    par Kích hoạt còi/đèn và gửi thông báo
        CI->>Noti: [T13] Gửi 1 thông báo cảnh báo cháy cho người trực Lab
    and
        CI->>GW: v1/gateway/rpc (Fire_Actuator_Test: setAlarm(true, true))
        GW->>N2: lab/actuator/cmd (QoS 1, non-retain, id)
        N2->>N2: Bật còi MKE-M03 & LED đỏ
        N2->>GW: lab/node2/state + lab/node2/ack
        GW->>CI: v1/gateway/telemetry (buzzerStatus=true, ledStatus=true) & RPC response
    end

    Note over CI,N2: Người trực bấm "Mute Buzzer" trên CoreIOT Dashboard (T11) / Local UI (T10) / App
    CI->>GW: v1/gateway/rpc (Fire_Actuator_Test: setBuzzer(false))
    GW->>N2: lab/actuator/cmd (setBuzzer: false)
    N2->>N2: Tắt còi (giữ LED đỏ sáng vì vẫn đang FIRE_ALARM)
    N2->>GW: lab/node2/state (buzzerStatus=false, ledStatus=true, muted=true) + ack
    GW->>CI: v1/gateway/telemetry (buzzerStatus=false, ledStatus=true)

    Note over N1,CI: Nhiệt độ & khói trở về bình thường (T < 40°C và Smoke < 400 mV)
    GW->>CI: v1/gateway/telemetry (normal)
    CI->>CI: Reset abnormalCount = 0, Clear Fire Alarm (nhánh "Cleared")
    CI->>GW: v1/gateway/rpc (setAlarm(false, false))
    GW->>N2: lab/actuator/cmd (setAlarm: false, false)
    N2->>N2: Tắt còi & chuyển LED về xanh mờ (NORMAL)
```

### 2.5.2. Luồng 2: Dự phòng an toàn khi mất kết nối Cloud / Gateway (Local Fail-Safe)

```mermaid
sequenceDiagram
    autonumber
    participant N2 as Node 2 (YoloUNO - Safety Task)
    participant GW as Local Gateway (T08)
    participant CI as CoreIOT Cloud

    Note over GW,CI: Mất Internet hoặc lỗi kết nối CoreIOT
    GW--xCI: Mất phiên MQTT tới CoreIOT
    GW->>GW: Ngừng phát lab/gateway/heartbeat

    Note over N2: Sau 15 giây (GATEWAY_STALE_MS) không nhận heartbeat
    N2->>N2: gatewayOnline = false<br/>Vòng LED chuyển sang vàng mờ (Local Mode)

    alt Khói vượt ngưỡng cục bộ >= 400 mV trong 3 chu kỳ 5s liên tiếp
        N2->>N2: Kích hoạt LOCAL_ALARM: Bật còi + LED đỏ<br/>(Người ở phòng lab vẫn tắt còi được qua Web Server :80)
    end

    Note over GW,CI: Kết nối Cloud phục hồi
    GW->>CI: Kết nối lại CoreIOT Gateway MQTT
    GW->>N2: Phát lại lab/gateway/heartbeat (mỗi 5s)
    N2->>N2: gatewayOnline = true, đồng bộ lại trạng thái với Cloud
```

---

## 2.6. Ma trận Trạng thái Báo động & Quy tắc Quyết định

| Trạng thái (`fireStatus`) | Điều kiện kích hoạt | Còi (MKE-M03) | Vòng LED (WS2812) | Thông báo (T13) |
| :--- | :--- | :---: | :--- | :--- |
| `NORMAL` (Gateway Online) | `T < 40°C` và `Smoke < 400 mV` | TẮT | Xanh lục mờ | Không |
| `NORMAL` (Gateway Offline) | Mất `lab/gateway/heartbeat` > 15s, khói bình thường | TẮT | Vàng mờ | Không |
| `WARNING` | 1 hoặc 2 chu kỳ liên tiếp vượt ngưỡng | TẮT | Xanh lục mờ | Không (lọc nhiễu) |
| `FIRE_ALARM` (Active) | **3 chu kỳ liên tiếp** vượt ngưỡng (`T >= 40` hoặc `Smoke >= 400`) | **BẬT** | **Đỏ sáng** | **Gửi đúng 1 lần** (nhánh `Created`) |
| `FIRE_ALARM` (Muted) | Đang `FIRE_ALARM`, nhận `setBuzzer(false)` từ xa hoặc tại chỗ | TẮT | **Đỏ sáng** (cảnh báo vẫn còn) | Không gửi lại |
| `LOCAL_ALARM` | Mất Gateway > 15s và `Smoke >= 400 mV` trong 3 chu kỳ liên tiếp | **BẬT** | **Đỏ sáng** | Cảnh báo tại chỗ |
