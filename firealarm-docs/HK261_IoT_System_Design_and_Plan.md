# HK261 IoT — Tài liệu Thiết kế Hệ thống & Kế hoạch Triển khai
## Hệ thống Báo cháy Phòng Lab (Lab Fire Alarm System)

> **Trạng thái tài liệu:** Bản thiết kế kiến trúc & đối soát kỹ thuật theo mốc mã nguồn đóng băng **`934015b011`** (chưa nghiệm thu phần cứng, chưa hiệu chuẩn ngưỡng, chưa cắt chuyển cutover).  
> **Ngày lập:** 2026-12-11 · **Ngày đối soát:** 2026-12-14  
> **Mốc đối chiếu:** `934015b011` là bản trước Phase 3. Mã nguồn hiện tại đã tích hợp [bộ thu trên Node 2](../hw/firmware/src/peer_transport.cpp), [Gateway đọc `Fire.smoke` từ Node 1](../gateway/parsers.py) và các sửa đổi về kết nối lại, thay peer và so sánh hai đường truyền. **Chưa triển khai, chưa nghiệm thu phần cứng.** ACL ghép đôi vẫn dành cho `bench_node2`.
> **Đối chiếu đề bài:** Course Project Requirements – Internet of Things (IoT), HK261 (2026–2027), Trường ĐH Bách Khoa – ĐHQG TP.HCM (`CoreIOT` + `ESP32-S3 YoloUNO`).

---

## 1. Mục tiêu & Ma trận Điểm số

Công thức chấm điểm theo đề bài:

$$\text{Điểm đồ án} = \min(8,\; \Sigma\text{Technology}) + \text{Report}\;(\le 2) + \min(1,\; \Sigma\text{Advanced}), \quad \text{tối đa } 10\text{ điểm}$$

### 1.1. Bảng ánh xạ Tiêu chí Kỹ thuật (trọng số đề bài 8.0 điểm) & Điểm cộng (+1.0 điểm)

> **Lưu ý đối soát:** Cột **Điểm** chỉ phản ánh **trọng số đề bài**, không phải điểm đã đạt. Mọi kiểm thử host/unit test ở `934015b011` chỉ kiểm chứng logic phần mềm, **không phải bằng chứng nghiệm thu phần cứng hay hệ thống chạy thật**.

| Mã | Nhóm | Trọng số | Vai trò trong hệ thống | Hiện trạng tại mốc `934015b011` & chủ sở hữu thực thi |
|---|---|:---:|---|---|
| **T01** | Cảm biến | 0.5 | **YoloUNO #1** chạy bản build **Tasmota tùy biến (`firealarm`)**, đọc nhiệt độ/độ ẩm **AM2301B** qua **I²C** (`0x38`) với cửa sổ tươi 30 s; ở Phase 2 bench/mục tiêu đọc thêm **SEN0570** qua ADC1 (`FIRE_ADC_GPIO`), gửi đồng thời khung **ESP-NOW v1 mã hóa** (1 s) tới Node 2 và đối tượng `Fire` (`Fire.smoke`/`Fire.smokeFault`) trên `tele/lab_node1/SENSOR` qua **MQTT TLS `:8883`**. | Đã có build kit, 3 patch, pairing & host test ([build.sh](../hw/tasmota/build.sh), [t01-tasmota-sensor-node.md](../docs/t01-tasmota-sensor-node.md), [fire-pair-test.cpp](../hw/tasmota/tests/fire-pair-test.cpp), [fire-snapshot-test.cpp](../hw/tasmota/tests/fire-snapshot-test.cpp)). **Chưa** flash/xác minh chân/đo phần cứng. |
| **T07** | Giao tiếp cục bộ | 1.0 | **YoloUNO #2** chạy **Arduino (FreeRTOS)**, điều khiển còi **MKE-M03** + vòng LED **WS2812**, giữ cơ chế an toàn cục bộ (local fail-safe fallback) và tự host **Web Server tối giản (`:80`)** để xem trạng thái, tắt còi tại chỗ & tự kiểm 2 s. Hiện bản production vẫn đấu dây **SEN0570 kế thừa (legacy)** trên Node 2; bản bench Phase 2 tách riêng trình thu ESP-NOW v1 (không lái còi/đèn). | Đã có firmware production + unit test host ([hw/firmware/README.md](../hw/firmware/README.md), [test_alarm_logic](../hw/firmware/test/test_alarm_logic/test_main.cpp), [test_cert_time](../hw/firmware/test/test_cert_time/test_main.cpp)) và bench receiver + host test ([bench/receiver/README.md](../hw/tasmota/bench/receiver/README.md), [test_enrollment](../hw/tasmota/bench/receiver/test/test_enrollment/test_main.cpp), [test_v1frame](../hw/tasmota/bench/receiver/test/test_v1frame/test_main.cpp)). Di chuyển production Arduino sang ESP-NOW v1 & sửa retry timing/peer rotation/so sánh đã tích hợp ở Phase 3, **chưa triển khai/nghiệm thu**. |
| **T08** | Local IoT Gateway | 1.0 | **Python Gateway (`gateway/main.py`)** trên laptop cùng **Mosquitto MQTT Broker xác thực + TLS `:8883`** thu dữ liệu từ 2 board, quản lý ghép đôi cục bộ có phê duyệt (`pairing.py`), đồng bộ CoreIOT, chuyển tiếp RPC & phát heartbeat; giữ trạng thái mong muốn bền vững qua khởi động lại. | Đã có mã nguồn, cấu hình TLS/ACL & bộ pytest nội bộ ([gateway/README.md](../gateway/README.md), [main.py](../gateway/main.py), [mosquitto.conf](../gateway/mosquitto.conf), [pairing.py](../gateway/pairing.py), [test_gateway.py](../gateway/tests/test_gateway.py), [test_pairing.py](../gateway/tests/test_pairing.py)). Di chuyển parser sang `Fire.smoke` từ Node 1 đã tích hợp ở Phase 3, **chưa triển khai/nghiệm thu**; chưa nghiệm thu broker/phần cứng. |
| **T10** | Local IoT Gateway | 1.0 | Giao diện giám sát & điều khiển trong mạng LAN trên laptop (`fe/fire-smoke-figma/`), kết nối trực tiếp HTTP API của `gateway/api.py` (polling 2 s, **không dùng WebSocket**, không còn `mockData.ts`). | Đã bỏ mock, nối sống `GET /api/state`, `GET /api/devices`, `POST /api/ack`, `POST /api/mute` + unit test ([fe/fire-smoke-figma/README.md](../fe/fire-smoke-figma/README.md), [api.ts](../fe/fire-smoke-figma/src/app/api.ts), [session.test.ts](../fe/fire-smoke-figma/tests/session.test.ts)). **Chưa** nghiệm thu cùng phần cứng thật. |
| **T11** | CoreIOT Platform | 1.0 | Dashboard CoreIOT từ template (`CoreIOT/lab_fire_alarm_system.json`): biểu đồ nhiệt độ/khói, trạng thái hợp lệ từng kênh, trạng thái cảnh báo, đèn/còi, lịch sử alarm (`allowClear: false`) và nút `Mute Buzzer` từ xa. | Đã cập nhật alias `entityName` (`Fire_Sensor_Test`, `Fire_Actuator_Test`), trạng thái `UNKNOWN` khi mất khóa, sửa hiển thị widget LED + kiểm tra offline ([CoreIOT/README.md](../CoreIOT/README.md), [lab_fire_alarm_system.json](../CoreIOT/lab_fire_alarm_system.json), [test_dashboard.js](../CoreIOT/test_dashboard.js)). **Chưa** import & nghiệm thu với 2 board thật trên tenant. |
| **T12** | CoreIOT Platform | 1.0 | RuleChain (`CoreIOT/fire_alarm_detection.json`) lọc nhiễu 3 chu kỳ 5 s liên tiếp, hỗ trợ telemetry bán phần, bỏ qua sentinel `smoke: -1`, hồi phục an toàn 3 chu kỳ theo từng kênh kích hoạt và đồng bộ `setAlarm` theo `revision`. | Đã cập nhật logic & kiểm tra offline engine ([fire_alarm_detection.json](../CoreIOT/fire_alarm_detection.json), [root_rule_chain.json](../CoreIOT/root_rule_chain.json), [test_detection.js](../CoreIOT/test_detection.js)). Ngưỡng `TEMP_THRESHOLD = 40` và `SMOKE_THRESHOLD = 400` mV vẫn là **giá trị demo tạm thời**, chưa hiệu chuẩn SEN0570. |
| **T13** | CoreIOT Platform | 0.5 | Gửi thông báo cho người trực **đúng 1 lần mỗi đợt cháy**, nối từ cổng `Created` của `Create Fire Alarm` bằng `TbNotificationNode`. | Đã gắn node `Notify Fire Alarm` vào cổng `Created` với placeholder UUID toàn `0` + script vá offline ([configure_notifications.py](../CoreIOT/configure_notifications.py)). **Chưa** tạo template/target thật trên tenant và **chưa** kiểm chứng thực tế. |
| **T15** | CoreIOT Platform | 2.0 | Đồng bộ **IoT Gateway trên CoreIOT** với Python Gateway trên laptop qua `v1/gateway/*` (MQTT TLS `:8883`, xác thực gốc hệ thống), quản lý 2 thiết bị con `Fire_Sensor_Test` & `Fire_Actuator_Test` và đối chiếu trạng thái còi sau lệnh tắt từ xa. | Đã cài đặt client Gateway, simulator & pytest ([coreiot_client.py](../gateway/coreiot_client.py), [gateway_simulator.py](../CoreIOT/gateway_simulator.py), [test_service.py](../gateway/tests/test_service.py)). **Chưa** nghiệm thu trên tenant thật cùng 2 board vật lý. |
| **N05** | *(Bonus)* Advanced | +1.0 | Tận dụng cụm **Spring Boot `be/` + React Native Expo Mobile App `fe/`** qua cầu nối REST **không chặn** (`gateway/backend_bridge.py`, bật bằng `ENABLE_BACKEND_BRIDGE`) để đẩy cảnh báo, đóng cảnh báo (`RESOLVED`) và lấy lệnh tắt còi có thời hạn từ điện thoại. | Đã cài đặt cầu nối không chặn + pytest ([backend_bridge.py](../gateway/backend_bridge.py), [test_backend_bridge.py](../gateway/tests/test_backend_bridge.py)) và nối API thật ở mobile app ([fe/README.md](../fe/README.md)). **Chưa** nghiệm thu đầu-cuối cùng phần cứng thật. |

> **Mục tiêu đề bài (rubric):** Trọng số **8.0đ Kỹ thuật + tối đa 2.0đ Báo cáo + 1.0đ Bonus N05** (tối đa 10đ theo công thức). Chưa ghi nhận bất kỳ mức điểm đạt hay nghiệm thu thực địa nào tại mốc `934015b011`.

---

## 2. Kiến trúc Hệ thống 2 Tầng (Tách rủi ro khi Demo)

Hệ thống giữ nguyên nguyên tắc tách thành **2 tầng độc lập** để cô lập rủi ro khi demo:
- **Tầng Lõi (8.0đ kỹ thuật — bắt buộc):** `2× YoloUNO ↔ Mosquitto (TLS :8883, ACL) + Python Gateway (gateway/main.py) ↔ CoreIOT Cloud (TLS :8883)` + `fe/fire-smoke-figma (T10, HTTP polling :8000)`. Chạy hoàn toàn độc lập, **không phụ thuộc Docker / PostgreSQL / Spring Boot / Expo**.
- **Tầng Mở rộng (Bonus +1.0đ N05 — tùy chọn):** [gateway/backend_bridge.py](../gateway/backend_bridge.py) chạy trên luồng nền riêng (timeout mặc định `2.0 s`, poll suppression `3.0 s`, bắt lỗi độc lập) đồng bộ cảnh báo và lệnh mute sang `be/` cho Mobile App `fe/`. Khi `be/` tắt hoặc mất mạng, luồng lõi 8.0đ không bị chặn.

Đồng thời, kiến trúc phần cứng/truyền tin tại `934015b011` phải **phân biệt rõ hai cấu hình**:
1. **Cấu hình kế thừa (Legacy production tại `934015b011`):** `SEN0570` nối trên **Node 2** (ADC1); Node 1 chỉ gửi nhiệt độ/độ ẩm (cùng đối tượng `Fire` ở build Phase 2), còn Gateway đọc khói từ `lab/node2/state`. Giữ nguyên dây `SEN0570` trên Node 2 cho mọi phép chạy production trước khi đạt cổng bench/cutover.
2. **Cấu hình Phase 2 bench & mục tiêu sau cutover:** **Node 1** đọc cả **AM2301B (I²C)** và **SEN0570 (ADC1)**, gửi song song khung **ESP-NOW v1 mã hóa** (1 s, unicast trực tiếp tới Node 2, vẫn chạy khi mất AP/broker/NTP) và trường `Fire.smoke` / `Fire.smokeFault` trên topic MQTT hiện hữu `tele/lab_node1/SENSOR` (TLS `:8883`). Tại `934015b011`, mới có bộ phát Node 1 + trình thu bench cô lập ([hw/tasmota/bench/receiver/](../hw/tasmota/bench/receiver/README.md)); việc đưa ESP-NOW v1 vào firmware production Arduino và chuyển Gateway đọc `Fire.smoke` từ Node 1 **đã tích hợp ở Phase 3, chưa triển khai và chưa nghiệm thu**.

### 2.1. Kiến trúc hiện hành tại `934015b011` (Legacy Node 2 SEN0570)

```mermaid
flowchart LR
    subgraph LAN["Hotspot / LAN Demo (Cô lập, có NTP nội bộ nếu offline)"]
        B1["YoloUNO #1 (T01 - Tasmota firealarm)<br/>AM2301B I2C 0x38 (GPIO11/12 ứng viên, 3.3V)<br/>(Phase 2 kit có thêm Fire/ESP-NOW)"]
        B2["YoloUNO #2 (T07 - Arduino Production)<br/>SEN0570 Legacy (ADC1 ứng viên, 3.3V)<br/>MKE-M03 Buzzer + WS2812 Ring (5V)<br/>Web Server cục bộ (:80) + Local Fallback"]
        subgraph LAPTOP["Laptop Local IoT Gateway (T08 + T10)"]
            BROKER["Mosquitto MQTT Broker<br/>Chỉ TLS 1.2+ (:8883) + Login/ACL"]
            GW["Python Gateway (gateway/main.py)<br/>MQTT Bridge + Reconcile + HTTP API (:8000)"]
            UI["fe/fire-smoke-figma (T10)<br/>HTTP Polling 2s (không WebSocket)"]
        end
        subgraph BONUS["Tầng Mở rộng (Bonus N05 +1.0đ, tùy chọn)"]
            BE["be/ Spring Boot + PostgreSQL (:8080)"]
            APP["fe/ Expo Mobile App"]
        end
    end

    subgraph CLOUD["CoreIOT Cloud (T11 + T12 + T13 + T15)"]
        CGW["CoreIOT IoT Gateway (TLS :8883)<br/>Fire_Sensor_Test & Fire_Actuator_Test"]
        RC["RuleChain: 3x vượt ngưỡng / 3x hồi phục (T12)<br/>+ TbNotificationNode cổng Created (T13)"]
        DASH["CoreIOT Dashboard (T11)<br/>Biểu đồ + Trạng thái + Mute Buzzer"]
    end

    B1 -- "MQTT TLS :8883<br/>tele/lab_node1/SENSOR, LWT" --> BROKER
    B2 <-- "MQTT TLS :8883<br/>lab/node2/state, ack, status<br/>lab/actuator/cmd, lab/gateway/heartbeat" --> BROKER
    BROKER <--> GW
    UI <-- "HTTP Polling (:8000)<br/>X-Gateway-Token (tùy chọn)" --> GW
    GW -. "REST không chặn (backend_bridge.py)<br/>ENABLE_BACKEND_BRIDGE" .-> BE
    BE <--> APP
    GW <-- "MQTT TLS :8883<br/>v1/gateway/connect, telemetry, attributes, rpc" --> CGW
    CGW --> RC
    RC -- "RPC setAlarm (revision)" --> CGW
    DASH -- "RPC setBuzzer(false)" --> CGW
    CGW --> DASH
```

### 2.2. Kiến trúc Phase 2 Bench & Mục tiêu sau Cutover (Node 1 Dual-Sensor + ESP-NOW v1)

```mermaid
flowchart LR
    subgraph RADIO["Liên kết vô tuyến cục bộ (Chạy cả khi mất AP/Broker/NTP sau khi paired)"]
        N1["YoloUNO #1 (Tasmota firealarm)<br/>AM2301B (I2C 0x38) + SEN0570 (ADC1 FIRE_ADC_GPIO)<br/>Ảnh chụp hợp nhất 1s (FireSnapshot)"]
        N2B["Phase 2 Bench: bench/receiver (chỉ giải mã, không còi/đèn)<br/>Mục tiêu sau cutover: YoloUNO #2 Production<br/>(MKE-M03 + WS2812 + Web :80 + Fallback từ ESP-NOW)"]
    end

    subgraph CTRL["Mặt phẳng điều khiển & ghép đôi (MQTT TLS :8883)"]
        BR["Mosquitto TLS :8883 + ACL<br/>(node1, bench_node2 / node2, gateway)"]
        PAIR["gateway/pairing.py + gateway/main.py<br/>Phê duyệt thủ công: status → approve/rotate → confirm"]
        CLOUD2["CoreIOT Cloud (T15)<br/>Giữ nguyên hợp đồng v1/gateway/*"]
    end

    N1 -- "ESP-NOW v1 mã hóa unicast (1s, tối đa 250B)<br/>PMK/LMK từ NVS, theo kênh AP hoặc kênh fallback" --> N2B
    N1 <-- "MQTT TLS :8883<br/>tele/lab_node1/SENSOR (AHT2x + Fire.smoke/smokeFault)<br/>lab/pair/v1/node1/hello, config, ack" --> BR
    N2B <-- "MQTT TLS :8883<br/>lab/pair/v1/node2/hello, config, ack<br/>(Mục tiêu: + lab/node2/* & cmd/heartbeat)" --> BR
    BR <--> PAIR
    PAIR -. "Đích sau di chuyển Gateway<br/>(đã tích hợp ở Phase 3, chưa cutover)" .-> CLOUD2
```

---

## 3. Danh sách Phần cứng (BOM) & Quy tắc Đấu nối An toàn

Mọi mã chân, cực tính còi, số LED và ngưỡng điện áp dưới đây đều là **ứng viên thiết kế (provisional)** — **chưa có GPIO, ngưỡng hay phép đo phần cứng nào được xác minh trên board thật**. Chủ sở hữu hồ sơ xác minh vật lý nằm tại [hw/hardware_docs/bill_of_materials/README.txt](../hw/hardware_docs/bill_of_materials/README.txt), [hw/hardware_docs/pin_mapping/README.txt](../hw/hardware_docs/pin_mapping/README.txt), [hw/hardware_docs/wiring_diagram/README.txt](../hw/hardware_docs/wiring_diagram/README.txt) và [hw/hardware_docs/calibration/README.txt](../hw/hardware_docs/calibration/README.txt).

### 3.1. Danh sách linh kiện (BOM)

| STT | Linh kiện | SL | Phân bổ (Legacy → Mục tiêu sau cutover) | Nguồn mua / Tham khảo | Ghi chú kỹ thuật & trạng thái xác minh |
|:---:|---|:---:|---|---|---|
| 1 | Board **OhStem YoloUNO (ESP32-S3)** | 2 | Board #1 (T01), Board #2 (T07) | Có sẵn (course kit) | 16MB Flash, 8MB PSRAM (cần kiểm chứng octal PSRAM `GPIO35–37`), USB-C Native CDC. Nhãn in trên board (`A0..`, `D..`) **chưa được đối chiếu GPIO thật**. |
| 2 | Cảm biến nhiệt độ & độ ẩm **I2C AM2301B** (ASAIR) | 1 | YoloUNO #1 (T01) | [Hshop AM2301B](https://hshop.vn/cam-bien-do-am-nhiet-do-i2c-am2301b-temperature-humidity-sensor-chinh-hang-asair) | 2.2–5.5V, I2C `0x38`, lõi AHT20, có vỏ & đầu nối 2.54mm *(tránh chip trần SMD `AHT20-F`)*. Cần kiểm tra thứ tự màu dây trước khi cấp nguồn. |
| 3 | Cảm biến khói **DFRobot Fermion MEMS Smoke (SEN0570)** | 1 | **Legacy/hiện hành:** YoloUNO #2 (ADC1)<br/>**Phase 2 bench / mục tiêu cutover:** YoloUNO #1 (ADC1 `FIRE_ADC_GPIO`) | [Hshop SEN0570](https://hshop.vn/cam-bien-khoi-dfrobot-fermion-mems-smoke-gas-detection-sensor-breakout-10-1000ppm) | 3.3–5V (<20mA), Analog định tính (nhạy khói & hơi cồn EtOH). **Bắt buộc cấp `3.3V`**, bóc màng nylon bảo vệ và ủ nóng ≥ 5 phút. Chưa cắt chuyển sang Board #1 cho đến khi qua cổng nghiệm thu bench. |
| 4 | Mạch còi báo **MKE-M03 Buzzer Module** | 1 | YoloUNO #2 (T07) | [Hshop MKE-M03](https://hshop.vn/mach-coi-bao-mke-m03-buzzer-module) | Active Buzzer, nguồn `5V`, tín hiệu TTL, có transistor bảo vệ GPIO. **Chưa xác minh cực tính** (`active-high` hay `active-low`) trên mạch thật. |
| 5 | Module đèn **LED tròn RGB WS2812 NeoPixel Ring** | 1 | YoloUNO #2 (T07) | [Hshop WS2812 Ring](https://hshop.vn/module-den-led-tron-rgb-led-smd-5050-ws2812-neopixel-ring) | Nguồn `5V`, 1 dây DATA (`DI`). Firmware giới hạn `LED_BRIGHTNESS = 40`. **Chưa xác minh số bóng (`NUM_LEDS`)** thực tế trên module đặt mua. |

### 3.2. Sơ đồ đấu nối khuyến nghị & ràng buộc an toàn

> **Thứ tự đấu dây bắt buộc cho mọi module:** Nối **`GND` trước → `VCC` → dây tín hiệu** khi board đã ngắt nguồn; tuyệt đối không cắm nóng.
> **Danh sách chân cấm sử dụng trên cả 2 YoloUNO (ESP32-S3):** `GPIO0`, `GPIO3`, `GPIO45`, `GPIO46` (strapping/boot; `GPIO45` còn thường nối LED onboard), `GPIO19`/`GPIO20` (USB Native D−/D+), `GPIO26–GPIO32` (SPI Flash), `GPIO35–GPIO37` (octal PSRAM nếu trang bị). Không cắm đầu vào Analog vào **ADC2 (`GPIO11–GPIO20`)** vì ADC2 không hoạt động khi bật Wi-Fi.

#### YoloUNO #1 — Nút Cảm biến (T01 — Tasmota `firealarm`)

| Tín hiệu / Cảm biến | Chân linh kiện | Nối vào YoloUNO #1 (Ứng viên — **chưa xác minh**) | Ràng buộc an toàn |
|---|---|---|---|
| **AM2301B (I²C `0x38`)** | `VCC` / `GND` | `3.3V` / `GND` | An toàn mức logic I²C 3.3V; kiểm tra thứ tự màu dây trước khi cấp nguồn. |
| **AM2301B (I²C `0x38`)** | `SDA` / `SCL` | `GPIO11` / `GPIO12` *(ứng viên)* | Gán `I2C SDA` / `I2C SCL` trong Tasmota sau khi đối chiếu nhãn silkscreen ([pin_mapping/README.txt](../hw/hardware_docs/pin_mapping/README.txt)). |
| **SEN0570 *(chỉ dùng ở Phase 2 bench / sau cutover)*** | `VCC` / `GND` / `A` | `3.3V` / `GND` / **1 chân ADC1 trống (`GPIO1`–`GPIO10`) đã xác minh** (`FIRE_ADC_GPIO`) | **Không cấp 5V.** Bắt buộc để trống chân này trong cấu hình GPIO của Tasmota (driver `FireAdc` kiểm tra `GetPin(FIRE_ADC_GPIO) == GPIO_NONE` và loại trừ `USE_ADC`). **`GPIO4` chỉ là giá trị tạm dùng một lần (disposable) khi build/test phần mềm — không phải chân đã xác minh trên board.** |

#### YoloUNO #2 — Nút Chấp hành + Web Server cục bộ (T07 — Arduino)

| Linh kiện | Chân linh kiện | Nối vào YoloUNO #2 (Ứng viên — **chưa xác minh**) | Ràng buộc an toàn & phân biệt Legacy / Mục tiêu |
|---|---|---|---|
| **SEN0570 *(chỉ ở cấu hình Legacy hiện hành trước cutover)*** | `VCC` / `GND` / `A` | `3.3V` / `GND` / `GPIO1` (`SMOKE_PIN`, ADC1) *(ứng viên)* | **Cấm cắm ADC2 (`GPIO11–20`)** và **cấm cấp 5V**. Giữ dây này trên Board #2 cho bản production hiện tại đến khi hoàn tất cổng nghiệm thu Phase 2 & di chuyển firmware. |
| **MKE-M03 (Còi)** | `VCC` / `GND` / `SIG` | `5V` / `GND` / `GPIO5` (`BUZZER_PIN`) *(ứng viên)* | Active Buzzer; xác minh cực tính `BUZZER_ACTIVE_HIGH` trên bàn trước khi vận hành ([wiring_diagram/README.txt](../hw/hardware_docs/wiring_diagram/README.txt)). |
| **WS2812 (Đèn Ring)** | `5V` / `GND` / `DI` | `5V` / `GND` / `GPIO7` (`LED_RING_PIN`) *(ứng viên)* | Tránh `GPIO45`. **Giới hạn `LED_BRIGHTNESS = 40`** và chỉ hiển thị màu đơn sắc (Đỏ/Vàng/Xanh lá); nếu nguồn USB sụt áp khi hú còi + Wi-Fi, tách nguồn `5V` ngoài có chung `GND`. |

---

## 4. Đặc tả Chi tiết Từng Thành phần & Chủ sở hữu Thực thi

Mục này tóm tắt **trách nhiệm, giao diện và ranh giới kỹ thuật** theo đúng mã nguồn đóng băng `934015b011`; quy trình build, câu lệnh và chi tiết cài đặt nằm tại các tài liệu và tệp thực thi tương ứng (không nhân bản).

### 4.1. YoloUNO #1 — Custom Tasmota `firealarm`, Dual-Sensor Phase 2 & ESP-NOW v1 (T01)
- **Chủ sở hữu thực thi & hướng dẫn:** [docs/t01-tasmota-sensor-node.md](../docs/t01-tasmota-sensor-node.md), [hw/tasmota/build.sh](../hw/tasmota/build.sh), [hw/tasmota/user_config_override.h](../hw/tasmota/user_config_override.h), [hw/tasmota/setup-commands.txt](../hw/tasmota/setup-commands.txt), [hw/tasmota/fire-pair.h](../hw/tasmota/fire-pair.h), [hw/tasmota/lab-ca.py](../hw/tasmota/lab-ca.py).
- **Lý do bắt buộc dùng bản build tùy biến:** Driver AHT2x (`I2CDriver43`, `USE_AHT2x`) **không có trong bản `tasmota32s3` biên dịch sẵn**; `build.sh` ghim Tasmota `v16.0.0` (SHA `1c2173927cdf1be61759bcc3b064b9511a18e5d7`), nhúng public lab CA (`gateway/tls/ca.crt`) thành BearSSL anchor, yêu cầu truyền `FIRE_ADC_GPIO` trong dải ADC1 `1–10` (chỉ đặt sau khi xác minh board; không dùng giá trị tạm như `GPIO4` làm chân cố định), đặt `CODE_IMAGE_STR="firealarm"`, và áp dụng 3 bản vá:
  1. [aht2x-fresh-sample.patch](../hw/tasmota/patches/aht2x-fresh-sample.patch): đọc đủ 6 byte I²C, từ chối mẫu bất hợp lý, chu kỳ đo 5 s tách bước ghi/đọc, và cửa sổ mẫu tươi `< 30 s` (`AHT1XFresh`).
  2. [mqtt-tls.patch](../hw/tasmota/patches/mqtt-tls.patch): khóa cứng MQTT qua **TLS 1.2+ xác thực trên cổng `8883`** bằng Lab CA, tắt plaintext/fingerprint TOFU, yêu cầu `RtcTime.valid` + IPv4 số + tài khoản `node1`, ép clean session, và chặn/xử lý sớm `lab/pair/v1/node1/config` (QoS 0 live, không ghi log payload).
  3. [firealarm-node.patch](../hw/tasmota/patches/firealarm-node.patch): driver `Xdrv98` đọc ADC1 (`FireAdc`, 10 mẫu, `ADC_ATTEN_DB_12`, ủ nóng `FireWarmup` 300 s, phát hiện `warming`/`saturated`/`invalid`), tạo ảnh chụp hợp nhất `FireSnapshot` mỗi 1 s, phát **ESP-NOW v1 mã hóa unicast (≤ 250 B)** tới peer đã phê duyệt trong NVS (`firepair`), và gắn đối tượng `"Fire":{...}` (`v`, `boot`, `seq`, `ms`, `smoke` hoặc `smokeFault`, kèm `ahtMs` khi AHT2x tươi) vào bản tin **`tele/lab_node1/SENSOR`** cùng khối `Temperature`/`Humidity` (chu kỳ 5 s bằng `Rule1`, dự phòng `TelePeriod 10`).
- **Hành vi offline & phục hồi có giám sát:** Tắt `WiFi.setAutoReconnect` và giới hạn cửa sổ quét AP để giữ airtime cho ESP-NOW, không tự reboot hay mở Wi-Fi manager khi mất AP đã cấu hình. Khi đã có cặp `active` trong NVS, radio mã hóa vẫn chạy khi khởi động lạnh không có AP/broker/NTP; khi không có NTP, chỉ chạy cổng từ chối cold-boot trước rồi mới dùng `Time <UTC_UNIX_SECONDS>` qua USB riêng tư nếu cần phục hồi có giám sát. `FIR: pairing storage fault` tách biệt khỏi `FIR: unpaired`; không tự rollback về khóa cũ.
- **Kiểm thử host đã có tại `934015b011`:** [hw/tasmota/tests/fire-pair-test.cpp](../hw/tasmota/tests/fire-pair-test.cpp) và [hw/tasmota/tests/fire-snapshot-test.cpp](../hw/tasmota/tests/fire-snapshot-test.cpp).

### 4.2. YoloUNO #2 — Firmware Production Arduino (Legacy SEN0570) & Bench Receiver Phase 2 (T07)
- **A. Firmware Production hiện hành tại `934015b011` (chưa dùng ESP-NOW):**
  - **Chủ sở hữu thực thi:** [hw/firmware/README.md](../hw/firmware/README.md), [hw/firmware/platformio.ini](../hw/firmware/platformio.ini), [hw/firmware/include/config.h](../hw/firmware/include/config.h), [hw/firmware/src/main.cpp](../hw/firmware/src/main.cpp), [hw/firmware/lib/alarm_logic/alarm_logic.cpp](../hw/firmware/lib/alarm_logic/alarm_logic.cpp), [hw/firmware/lib/enroll/cert_time.cpp](../hw/firmware/lib/enroll/cert_time.cpp).
  - **Kiến trúc đa tác vụ FreeRTOS (`esp32-s3-devkitc-1`, `espressif32@9.0.0`):** `safety` (priority 2, Core 1 — đọc ADC1 mỗi 1 s, đánh giá chu kỳ 5 s, kiểm tra tuổi heartbeat ≥ 1 lần/s, điều khiển còi) ưu tiên cao hơn mọi tác vụ mạng; `ring` (priority 1, Core 1); `web` (priority 1, Core 1, cổng `:80`); `mqtt` (priority 1, Core 0 — tách biệt để socket kẹt không chặn còi hay trang web).
  - **Bảo mật TLS `:8883` & đồng hồ tin cậy:** Chỉ chạy MQTT TLS 1.2+ cổng `8883` xác thực bằng `include/mqtt_ca.h` (tạo từ `gateway/tls/ca.crt`), chờ SNTP đạt mốc tối thiểu `2024-01-01T00:00:00Z` rồi mới kết nối; `cert_time` tự kiểm tra cửa sổ hiệu lực `notBefore`/`notAfter` của chứng chỉ broker trước khi gửi thông tin đăng nhập `node2` (vì core này tắt `CONFIG_MBEDTLS_HAVE_TIME_DATE`). Nếu mất NTP/TLS/broker, MQTT fail-closed còn `safety` + trang web `:80` vẫn vận hành.
  - **Hợp đồng MQTT nội bộ & HTTP `:80`:** Publish `lab/node2/state` (kèm `sampleId` duy nhất theo lần boot & chu kỳ ADC, `smoke` mV hoặc `-1` khi mẫu hỏng, `buzzerStatus`, `ledStatus`, `fireStatus` ∈ `{NORMAL, FIRE_ALARM, LOCAL_ALARM}`, `muted`, `gatewayOnline`), `lab/node2/ack` (chỉ phát sau khi publish `state` thành công), `lab/node2/status` (retained `online`/`offline`); subscribe `lab/actuator/cmd` (non-retained, `< 512 B`, hỗ trợ `setAlarm` kèm cờ `muted` nguyên tử và `setBuzzer`) và `lab/gateway/heartbeat`. Nếu mất heartbeat quá `GATEWAY_STALE_MS` (15 s) và đã đếm đủ 3 chu kỳ khói cao (`LOCAL_SMOKE_THRESHOLD_MV = 400` mV tạm thời), kích hoạt `LOCAL_ALARM` sau ~15–16 s (kể cả đang mute cloud) và chỉ xóa sau 3 chu kỳ khói bình thường. Web Server `:80` cung cấp `GET /`, `GET /api/status`, `POST /api/mute` và `POST /api/test` (tự kiểm 2 s, trả `409` nếu đang báo cháy, yêu cầu `Content-Type: application/json`).
  - **Kiểm thử host đã có:** Unity `pio test -e native` ([test_alarm_logic](../hw/firmware/test/test_alarm_logic/test_main.cpp), [test_cert_time](../hw/firmware/test/test_cert_time/test_main.cpp)).
- **B. Bench Receiver Phase 2 (cô lập, chỉ dùng trên bàn thí nghiệm):**
  - **Chủ sở hữu thực thi:** [hw/tasmota/bench/receiver/README.md](../hw/tasmota/bench/receiver/README.md), [hw/tasmota/bench/receiver/src/main.cpp](../hw/tasmota/bench/receiver/src/main.cpp), [hw/tasmota/bench/receiver/tools/compare_rx_mqtt.py](../hw/tasmota/bench/receiver/tools/compare_rx_mqtt.py).
  - **Phạm vi:** Tải cặp khóa `active` từ NVS (`pair`) trước khi kết nối Wi-Fi, nhận & giải mã khung ESP-NOW v1 mã hóa (unicast từ đúng peer, chống trùng/trễ/quấn `seq`), ghép đôi qua tài khoản riêng `bench_node2` trên `lab/pair/v1/node2/{hello,config,ack}` (TLS `:8883`, cùng chính sách SNTP/`cert_time`), ghi log đã làm sạch và đối chiếu offline theo `(boot, seq)` với `tele/lab_node1/SENSOR` bằng `compare_rx_mqtt.py`. **Không lái còi/LED; khi nạp lên Board #2 sẽ tạm dừng vai trò báo cháy production.**
  - **Kiểm thử host đã có:** [test_enrollment](../hw/tasmota/bench/receiver/test/test_enrollment/test_main.cpp), [test_v1frame](../hw/tasmota/bench/receiver/test/test_v1frame/test_main.cpp) và `compare_rx_mqtt.py --self-test`.
- **C. Hạng mục đã tích hợp ở Phase 3 (chưa có trong `934015b011`):** Tích hợp thu ESP-NOW v1 + pairing vào firmware production `hw/firmware/` cùng các bản sửa lỗi về **retry timing**, **peer rotation** và **comparison** — **chưa triển khai, chưa nghiệm thu**.

### 4.3. Laptop Local IoT Gateway (`gateway/`), Giao diện T10 & Cầu nối N05
- **Chủ sở hữu thực thi:** [gateway/README.md](../gateway/README.md), [gateway/main.py](../gateway/main.py) *(lưu ý: tệp khởi chạy thực tế là `main.py`, không phải `gateway.py`)*, [gateway/mosquitto.conf](../gateway/mosquitto.conf), [gateway/mosquitto.acl](../gateway/mosquitto.acl), [gateway/create-tls.sh](../gateway/create-tls.sh), [gateway/local_client.py](../gateway/local_client.py), [gateway/coreiot_client.py](../gateway/coreiot_client.py), [gateway/parsers.py](../gateway/parsers.py), [gateway/desired_state.py](../gateway/desired_state.py), [gateway/pairing.py](../gateway/pairing.py), [gateway/api.py](../gateway/api.py), [gateway/backend_bridge.py](../gateway/backend_bridge.py), [gateway/simulator.py](../gateway/simulator.py).
- **Broker Mosquitto TLS `:8883` & ACL:** Không mở cổng `1883`; mặc định nghe `127.0.0.1:8883`, chạy `bash gateway/create-tls.sh <HOTSPOT_IP>` để sinh Lab CA (hủy khóa ký CA ngay sau khi cấp chứng chỉ lá 1 năm có cả IP SAN & DNS SAN) và thêm `gateway/tls/hotspot.conf`. Tài khoản riêng theo vai trò: `gateway`, `node1`, `node2`, `bench_node2` (chỉ bench, thu hồi khi cutover), `monitor` (chỉ đọc), `simulator` (chỉ mô phỏng).
- **Tuyến dữ liệu & đối soát trạng thái (T08 + T15):**
  - Phía LAN: subscribe **chính xác** `tele/lab_node1/SENSOR` và `tele/lab_node1/LWT` (không dùng wildcard `tele/+/SENSOR`), cùng `lab/node2/state`, `lab/node2/ack`, `lab/node2/status`. Tại `934015b011`, `parse_tasmota_sensor` lấy `Temperature`/`Humidity` từ đối tượng đầu tiên khác `Global` (`TempUnit == "C"`, lỗi cảm biến sau 30 s) và `parse_node2_state` lấy `smoke` (lọc bỏ `-1`, quá hạn 15 s) từ Node 2 legacy. **Việc di chuyển Gateway sang đọc `Fire.smoke` từ Node 1 đã tích hợp ở Phase 3, chưa triển khai/nghiệm thu.**
  - Phía Cloud CoreIOT: kết nối `app.coreiot.io:8883` bằng **TLS xác thực theo gốc tin cậy hệ thống** và 1 `COREIOT_GATEWAY_TOKEN`; đăng ký `Fire_Sensor_Test` & `Fire_Actuator_Test` qua `v1/gateway/connect`; gửi telemetry mỗi 5 s chỉ gồm các kênh tươi/hợp lệ kèm `sampleTs` + thuộc tính `tempValid`/`smokeValid`/`node1Online`/`tempSensorFault`/`node2Online`/`fireStatus`; phát `lab/gateway/heartbeat` mỗi 5 s chỉ khi phiên CoreIOT sống và có hoạt động cloud trong `CLOUD_ALIVE_WINDOW_SEC` (12 s); xử lý `v1/gateway/rpc` (`setAlarm` có `revision` epoch ms và `setBuzzer`), lưu trạng thái mong muốn vào `gateway/.gateway_state.json` và đối chiếu lại mỗi 3 s hoặc khi Node 2 online.
- **Ghép đôi cục bộ có phê duyệt (`gateway/pairing.py`):** Chạy cùng tiến trình `main.py` qua `lab/pair/v1/{node1,node2}/{hello,config,ack}` (QoS 0, non-retained), lưu nhật ký ở `~/.firealarm-pairing/` (chỉ chủ sở hữu đọc). Toán tử kiểm tra MAC vật lý bằng `python pairing.py status`, phê duyệt bằng `approve --channel N` hoặc `rotate --channel N` (kênh AP 1–13), xác nhận đủ 2 ACK `staged` → 2 ACK `active` và thấy khung ESP-NOW v1 giải mã được ở receiver rồi mới chạy `confirm`. Không lộ dữ liệu pairing qua HTTP, CoreIOT, `monitor` hay `simulator`.
- **HTTP API cục bộ & Giao diện T10 ([fe/fire-smoke-figma/](../fe/fire-smoke-figma/README.md)):** `gateway/api.py` nghe mặc định `127.0.0.1:8000` (HTTP thuần, **không có WebSocket**), gồm 5 endpoint: `GET /api/health`, `GET /api/state`, `GET /api/devices`, `POST /api/ack`, `POST /api/mute` (yêu cầu `Content-Type: application/json`, hỗ trợ `X-Gateway-Token` qua `GATEWAY_API_TOKEN`). UI `fe/fire-smoke-figma/` đã xóa hoàn toàn `mockData.ts`, polling nối tiếp 2 s và xác nhận tắt còi bằng báo cáo mới từ Node 2.
- **Cầu nối mở rộng N05 ([gateway/backend_bridge.py](../gateway/backend_bridge.py)):** Bật/tắt bằng `ENABLE_BACKEND_BRIDGE`. Khi bật, luồng nền đăng nhập `be/`, gửi `POST /api/devices/{id}/infos` → `POST /api/devices/{id}/alerts` (`level: "HIGH"`) khi có cháy, gọi `PATCH /api/alerts/{id}/status` (`{"status": "RESOLVED"}`) khi hết cháy, và poll `GET /api/devices/{id}/suppressions?isActive=true` mỗi 3 s để đẩy lệnh mute từ Mobile App `fe/` xuống Node 2.
- **Kiểm thử tự động đã có:** `pytest` trong [gateway/tests/](../gateway/tests/test_gateway.py) (`test_api.py`, `test_backend_bridge.py`, `test_broker_config.py`, `test_gateway.py`, `test_pairing.py`, `test_service.py`, `test_simulator.py`) và `node --test` tại [fe/fire-smoke-figma/tests/session.test.ts](../fe/fire-smoke-figma/tests/session.test.ts).

### 4.4. Cấu hình trên CoreIOT (`CoreIOT/`) — T11, T12, T13, T15
- **Chủ sở hữu thực thi:** [CoreIOT/README.md](../CoreIOT/README.md), [CoreIOT/fire_alarm_detection.json](../CoreIOT/fire_alarm_detection.json), [CoreIOT/root_rule_chain.json](../CoreIOT/root_rule_chain.json), [CoreIOT/lab_fire_alarm_system.json](../CoreIOT/lab_fire_alarm_system.json), [CoreIOT/configure_notifications.py](../CoreIOT/configure_notifications.py), [CoreIOT/gateway_simulator.py](../CoreIOT/gateway_simulator.py).
- **Quy tắc RuleChain (T12 & T13):**
  - Chấp nhận telemetry bán phần (chỉ nhiệt độ, chỉ khói `>= 0`, hoặc cả hai); bỏ qua bản ghi chỉ chứa `smoke: -1`.
  - Ngưỡng demo tạm thời: `TEMP_THRESHOLD = 40` (°C) và `SMOKE_THRESHOLD = 400` (mV) — **bắt buộc cập nhật đồng bộ với `LOCAL_SMOKE_THRESHOLD_MV` sau hiệu chuẩn SEN0570**.
  - Lọc nhịp 5 s bằng `sampleTs` (tránh đếm trùng `< 4 s`; mất nhịp `> 7 s` đặt lại `WARNING` nhưng không tự xóa `FIRE_ALARM`), kích hoạt sau 3 chu kỳ vượt ngưỡng liên tiếp, và chỉ hồi phục sau 3 chu kỳ bình thường liên tiếp trên **đủ mọi kênh đã kích hoạt đợt cháy** (`triggerTemp`/`triggerSmoke`).
  - Phát `setAlarm` kèm `revision` (epoch ms, chỉ tăng khi vào/thoát báo cháy) trên mỗi mẫu hợp lệ sau sự cố đầu tiên để Gateway đồng bộ lại gói RPC bị thất lạc mà không gỡ mute cùng `revision`.
  - Node `Notify Fire Alarm` (`TbNotificationNode`) nối vào cổng **`Created`** của `Create Fire Alarm` để mỗi đợt cháy chỉ thông báo đúng 1 lần; trước khi import lên tenant cần chạy `configure_notifications.py --template-id <UUID> --target-id <UUID>` (hoặc chọn trực tiếp trong UI).
  - [root_rule_chain.json](../CoreIOT/root_rule_chain.json) chỉ là bản tham khảo từ tenant cũ; khi triển khai sang tenant khác cần thêm node Rule Chain trỏ tới `Fire Alarm Detection` từ cổng `Success` của `Save Timeseries` thay vì import đè nguyên tệp.
- **Dashboard (T11):** Dùng alias theo tên (`Fire_Sensor_Test`, `Fire_Actuator_Test`), hiển thị `UNKNOWN` khi thiếu khóa, khóa `allowClear: false` trên bảng lịch sử alarm để tránh lệch trạng thái còi/mute.
- **Kiểm thử offline & chứng cứ hiện có:** [CoreIOT/test_detection.js](../CoreIOT/test_detection.js), [CoreIOT/test_dashboard.js](../CoreIOT/test_dashboard.js). Thư mục [CoreIOT/evidence/test_summary.md](../CoreIOT/evidence/test_summary.md) chỉ ghi nhận lần chạy simulator ngày 2026-12-08 trước các bản sửa RuleChain/Dashboard/Gateway — cần chụp lại chứng cứ đầy đủ trên tenant nhóm với 2 board thật.

---

## 5. Rủi ro Kỹ thuật, Bẫy Cần Tránh & Điểm Cần Xác minh Thực tế

### 5.1. Các bẫy tuyệt đối tránh
- ❌ **Không cắm SEN0570 vào ADC2 (`GPIO11–20`) hoặc cấp nguồn `5V`:** ADC2 ngừng hoạt động khi bật Wi-Fi trên ESP32-S3; nguồn `5V` có thể đẩy điện áp vượt dải đo ADC 3.3V (cũng như chạm ngưỡng bão hòa `>= 3100 mV` / `4095`).
- ❌ **Không xem `GPIO4` hay các mã pin mặc định trong `config.h` là chân đã xác minh:** `GPIO4` chỉ là giá trị tạm dùng một lần khi kiểm tra build Phase 2; mọi chân (`GPIO1`, `GPIO5`, `GPIO7`, `GPIO11`, `GPIO12`, `FIRE_ADC_GPIO`) đều phải đo/đối chiếu thực tế trên đúng YoloUNO đang cầm trên tay trước khi cấp nguồn hay flash production.
- ❌ **Không cắt chuyển dây SEN0570 sang Board #1 hoặc nạp `bench/receiver` cho demo thật trước khi qua cổng nghiệm thu:** Nạp `bench/receiver` làm mất vai trò còi/đèn của Board #2; các hạng mục production Arduino, Gateway `Fire.smoke`, và bản sửa retry timing/peer rotation/so sánh đã tích hợp ở Phase 3 và chưa được nghiệm thu.
- ❌ **Không hạ cấp MQTT về plaintext (`:1883`), tắt xác thực CA, dùng fingerprint TOFU, hay bỏ qua đồng hồ tin cậy:** Cả 3 phía (`gateway/`, `hw/tasmota/`, `hw/firmware/`) đều buộc TLS 1.2+ cổng `8883` và từ chối chạy khi thiếu thời gian hợp lệ (NTP/SNTP hoặc `Time <UTC>` có giám sát trên Tasmota). Không được tái sử dụng khóa đã thu hồi hoặc tự động khôi phục bản sao lưu cũ (`prev` / flash dump cũ) khi gặp lỗi lưu trữ hay lệch generation pairing.
- ❌ **Không bật WS2812 full trắng 100% độ sáng từ USB YoloUNO:** Giữ `LED_BRIGHTNESS = 40` và màu đơn sắc để tránh sụt áp (brownout reset) khi hú còi đồng thời truyền Wi-Fi/ESP-NOW.
- ❌ **Không quên bóc màng nylon bảo vệ trên SEN0570** và ủ nóng ≥ 5 phút (`FireWarmup` cũng báo `smokeFault: "warming"` trong 300 s đầu ở Node 1 Phase 2).
- ❌ **Không dùng Wi-Fi trường để demo** (AP Client Isolation, chặn cổng `8883` ra CoreIOT, không kiểm soát được IPv4 cố định & kênh 2.4 GHz cố định cho ESP-NOW).
- ❌ **Không để lộ thông tin nhạy cảm hay ghi log payload pairing/`STATE`:** Không commit `gateway/.env`, `gateway/mosquitto.passwd`, `gateway/tls/broker.key`, `hw/firmware/include/secrets.h`, `include/mqtt_ca.h`, `~/.firealarm-pairing/`, bản sao lưu `.dmp` của Tasmota, hay bản chụp `tele/lab_node1/STATE` (chứa SSID/BSSID).
- ❌ **Không sửa Java Entity / DB migration trong `be/`** hoặc để lỗi Docker/Spring Boot chặn luồng lõi 8.0đ.

### 5.2. Mẹo demo nhanh, an toàn trên lớp
- **Kích hoạt khói bằng hơi cồn (nước rửa tay khô / bông thấm cồn 70°):** SEN0570 nhạy với hơi Ethanol (EtOH), tăng nhanh và hồi phục sạch, không khói mùi trong phòng học (lưu ý đây là kiểm chứng định tính trên bàn, không phải hiệu chuẩn `ppm` đạt chuẩn phòng cháy).
- **Kích hoạt nhiệt độ AM2301B:** Dùng máy sấy tóc mini thổi ấm nhẹ ở khoảng cách an toàn (hoặc đặt ngưỡng demo hợp lý sau khi đo nhiệt độ phòng thực tế).
- **Chuẩn bị hotspot 2.4 GHz ổn định:** Cấp IPv4 tĩnh/DHCP-reserved cho laptop, cố định kênh 2.4 GHz (1–13) cho bài test ESP-NOW, và chuẩn bị NTP nội bộ UDP 123 nếu chạy kịch bản không có Internet.

### 5.3. Các thông số & hạng mục chưa được xác minh (Unverified — giữ rõ ràng)
- [ ] **Sơ đồ chân vật lý YoloUNO (`A0..`, `D..` → GPIO thật):** Xác nhận `GPIO11`/`GPIO12` (I²C Board #1), chân ADC1 trống hợp lệ cho `FIRE_ADC_GPIO` (Board #1 Phase 2; **không dùng `GPIO4` mặc định**), `SMOKE_PIN` / `BUZZER_PIN` / `LED_RING_PIN` (Board #2), và việc `GPIO35–37` có bị octal PSRAM chiếm hay không ([pin_mapping/README.txt](../hw/hardware_docs/pin_mapping/README.txt)).
- [ ] **Thứ tự màu dây & cực tính linh kiện:** Dây cáp AM2301B, dây cáp SEN0570, cực tính `MKE-M03` (`active-high`/`active-low`), và số bóng `NUM_LEDS` thực tế của vòng WS2812 ([wiring_diagram/README.txt](../hw/hardware_docs/wiring_diagram/README.txt), [bill_of_materials/README.txt](../hw/hardware_docs/bill_of_materials/README.txt)).
- [ ] **Số liệu đo & hiệu chuẩn SEN0570 thực tế:** Mức nền không khí sạch `B` (mV) và đỉnh hơi cồn/khói `P` (mV) sau ≥ 5 phút warm-up ở `3.3V` để chốt chung `SMOKE_THRESHOLD` và `LOCAL_SMOKE_THRESHOLD_MV` ([calibration/README.txt](../hw/hardware_docs/calibration/README.txt), [phase-05-calibration-and-acceptance.md](../plans/261210-1834-t01-t07-sensor-and-actuator-nodes/phase-05-calibration-and-acceptance.md)).
- [ ] **Payload `tele/lab_node1/SENSOR` thực tế & tên khóa driver AHT2x:** Ghi nhận 1 bản tin thật trên phần cứng (đã làm sạch, không gồm `STATE`) và ghi SHA-256 của ảnh `tasmota32s3.factory.bin` thực tế đem nạp.
- [ ] **Số liệu đo thời gian & độ ổn định trên phần cứng (chưa có phép đo nào):** Thời gian tới khung ESP-NOW hợp lệ đầu tiên, tỷ lệ khung/60 s và khoảng gián đoạn dài nhất khi mất broker/mất AP/khởi động lạnh không NTP; thời gian phục hồi TLS/MQTT/radio (**mốc phục hồi 30 s chỉ là mục tiêu cần đo kiểm, không phải cam kết đã đạt**); độ trễ HTTP `:80` và dòng tiêu thụ USB khi bật đồng thời còi + WS2812 + Wi-Fi.
- [ ] **Tenant `app.coreiot.io` của nhóm:** Xác nhận quyền tạo thiết bị `Is gateway`, tạo Notification Template/Target (UUID thật cho T13), hỗ trợ MQTT TLS `:8883` khớp chứng chỉ `app.coreiot.io`, và kiểm chứng không rớt gói.
- [ ] **Nghiệm thu các thay đổi đã tích hợp ở Phase 3:** Di chuyển firmware production Arduino sang ESP-NOW v1, di chuyển Gateway sang `Fire.smoke`, và các bản sửa lỗi về retry timing, peer rotation, và công cụ so sánh `compare_rx_mqtt.py`.

---

## 6. Lộ trình & Work Checklist

> Các bước đã hoàn thiện phần mềm ở mốc `934015b011` được đánh dấu rõ theo phạm vi **code + host/unit test**; mọi bước gắn phần cứng, hiệu chuẩn, bench gate, cutover và nghiệm thu trên tenant đều **còn mở (`[ ]`)**.

### Checklist triển khai & nghiệm thu
- [x] **Mốc phần mềm 1 (Baseline `934015b011` — T01/T07/T08/T10/T11/T12/T13/T15/N05):** Đã xây dựng xong khung phần mềm và kiểm thử host/offline cho: Tasmota `firealarm` build kit + Phase 2 sender/pairing (`hw/tasmota/`), Arduino production legacy (`hw/firmware/`), bench receiver + `compare_rx_mqtt.py` (`hw/tasmota/bench/receiver/`), Mosquitto TLS `:8883`/ACL + Python Gateway + `pairing.py` + `backend_bridge.py` (`gateway/`), LAN UI không mock (`fe/fire-smoke-figma/`), và RuleChain/Dashboard/Notification script (`CoreIOT/`).
- [ ] **Bước 1 (Xác minh phần cứng & BOM):** Kiểm nhận đủ 2× YoloUNO, AM2301B, SEN0570 (bóc màng nylon), MKE-M03, WS2812 Ring; điền đủ các dòng `TO VERIFY` trong [hw/hardware_docs/](../hw/hardware_docs/pin_mapping/README.txt) (GPIO thật, ADC1 trống, cực tính còi, `NUM_LEDS`, thứ tự dây).
- [ ] **Bước 2 (Hạ tầng TLS `:8883`, ACL & NTP trên Hotspot):** Cố định IPv4 laptop & kênh 2.4 GHz (1–13); chạy `bash gateway/create-tls.sh <HOTSPOT_IP>`, tạo mật khẩu từng client (`gateway`, `node1`, `node2`, `bench_node2`, `monitor`), xác nhận không có cổng `1883`, xác nhận từ chối plaintext/anonymous/sai CA ([gateway/README.md](../gateway/README.md)).
- [ ] **Bước 3 (T01 — YoloUNO #1 trên phần cứng):** Build `hw/tasmota/build.sh` với `FIRE_ADC_GPIO` **đã xác minh**, ghi SHA-256 ảnh nạp, flash qua USB, gán I²C SDA/SCL, chạy `I2CScan` thấy `0x38`, kiểm tra `CODE_IMAGE_STR = firealarm`, xác nhận `tele/lab_node1/SENSOR` (5 s) & `LWT` qua TLS `:8883`.
- [ ] **Bước 4 (Hiệu chuẩn thực nghiệm SEN0570):** Ủ nóng ≥ 5 phút ở `3.3V`, ghi bảng số liệu nền `B` vs hơi cồn/khói `P` vào [calibration/README.txt](../hw/hardware_docs/calibration/README.txt), chốt đồng bộ `SMOKE_THRESHOLD` (CoreIOT) và `LOCAL_SMOKE_THRESHOLD_MV` (firmware).
- [ ] **Bước 5 (T07 + T08 + T10 + T15 — Nghiệm thu đường chạy Legacy có còi/đèn):** Dùng đúng bộ firmware và Gateway kế thừa đã lưu, không nạp bản Phase 3 lên sơ đồ dây cũ, kiểm chứng Web Server `:80`, local fallback 15–16 s, Gateway đồng bộ 2 sub-device lên CoreIOT (`v1/gateway/*`), và UI T10 (`fe/fire-smoke-figma/`) điều khiển được còi thật.
- [ ] **Bước 6 (Cổng Bench Phase 2 — ESP-NOW v1, Pairing & So sánh offline):** Trên bàn thí nghiệm cô lập, ghép đôi `node1` + `bench_node2` qua `gateway/pairing.py` (`status` → `approve` → `confirm`), đo phân phối khung khi mất broker/mất AP/khởi động lạnh không NTP (đối chiếu **mục tiêu phục hồi 30 s**), kiểm tra rotation/thu hồi và chạy `compare_rx_mqtt.py` trên cặp log thật trước & sau sự cố broker.
- [ ] **Bước 7 (Hợp nhất & Cutover — đã tích hợp ở Phase 3):** Kiểm duyệt và nghiệm thu các thay đổi đã tích hợp (di chuyển production Arduino sang ESP-NOW v1, di chuyển Gateway sang `Fire.smoke`, sửa retry timing, peer rotation và comparison); chỉ sau khi đạt cổng bench mới chuyển dây SEN0570 sang Board #1, thu hồi `bench_node2`, và chạy lại toàn bộ bài kiểm thử hồi quy.
- [ ] **Bước 8 (T11 + T12 + T13 + N05 trên Tenant thật):** Provision UUID thật cho `Notify Fire Alarm` bằng `configure_notifications.py`, import RuleChain & Dashboard, xác nhận mỗi đợt cháy gửi đúng 1 thông báo; kiểm tra cầu nối N05 (`ENABLE_BACKEND_BRIDGE=true/false`) bảo đảm tắt `be/` không ảnh hưởng lõi 8.0đ.
- [ ] **Bước 9 (Đóng gói & Nộp bài):** Kiểm thử toàn mạch trên Hotspot, thu thập chứng cứ đã làm sạch (không dính bí mật/`STATE`), quay video demo 5–10 phút, rà soát lịch sử commit của nhóm và hoàn thiện báo cáo PDF (nêu rõ phần tái sử dụng vs phần phát triển mới và số liệu đo thực tế).

---

## 7. Tiêu chí Nghiệm thu (Success Metrics)

> **Lưu ý:** Mọi dòng dưới đây là **cổng nghiệm thu mục tiêu cần chứng minh trên phần cứng và tenant thật**; tại mốc `934015b011` chưa có tiêu chí vật lý nào được nghiệm thu. Mốc **30 s phục hồi** là **mục tiêu đo kiểm (target only)**, không phải ngưỡng đã được chứng minh.

| Hạng mục | Cách kiểm chứng cụ thể (trên phần cứng / tenant thật) | Mục tiêu nghiệm thu |
|---|---|---|
| **Bảo mật & TLS `:8883`** | Kiểm tra socket (`lsof`), `openssl s_client -verify_ip`, probe plaintext/anonymous/sai CA và cold-boot không có NTP | Không có listener `:1883`; từ chối 100% plaintext, anonymous, sai CA và chứng chỉ ngoài hạn; board fail-closed MQTT khi chưa có giờ tin cậy mà vẫn duy trì an toàn cục bộ. |
| **T01 (Node 1)** | `I2CScan`, kiểm tra trang Information (`firealarm`), theo dõi `tele/lab_node1/SENSOR` & `LWT` qua TLS `:8883` và kiểm chứng rút cảm biến > 30 s | Thấy `0x38`; nhận `Temperature` đều đặn chu kỳ ~5 s (không quá 10 s); mất mẫu quá 30 s thì dừng phát `Temperature` và Gateway báo `tempSensorFault` (không lặp giá trị cũ). |
| **T07 (Node 2)** | `curl http://<IP_Board_2>/api/status`, `POST /api/mute` (`Content-Type: application/json`), `POST /api/test` và kịch bản cắt heartbeat khi đang có 3 chu kỳ khói cao | HTTP `200` nhanh (`< 300 ms` mục tiêu); tắt còi vật lý ngay sau safety pass; không reset brownout khi bật đồng thời WS2812 (`brightness=40`) + còi + Wi-Fi; kích hoạt `LOCAL_ALARM` sau ~15–16 s mất heartbeat (kể cả đang mute cloud). |
| **Phase 2 ESP-NOW v1, Pairing & Offline** | Ghép đôi qua `pairing.py` (`approve`/`rotate`/`confirm`), chạy mất broker / mất AP / khởi động lạnh, và chạy `compare_rx_mqtt.py` trên cặp capture thật | Chỉ nhận khung unicast mã hóa từ peer đã phê duyệt; khởi động lạnh không AP/broker vẫn thu giải mã khung v1; `compare_rx_mqtt.py` trả exit `0` trên ≥ 3 bản tin AHT mới; đồng bộ/phục hồi sau sự cố đạt **mục tiêu 30 s** (cần đo thực tế); peer cũ bị từ chối sau `rotate` và `bench_node2` được thu hồi khi cutover. |
| **T08 + T15 (Gateway ↔ CoreIOT)** | Đối chiếu thiết bị trên Laptop Gateway và CoreIOT Gateway; kiểm thử lệnh `Mute Buzzer` từ CoreIOT và khởi động lại board khi đang báo cháy | Khớp đúng 2 thiết bị con (`Fire_Sensor_Test`, `Fire_Actuator_Test`) trên cả 2 phía; lệnh mute cập nhật `buzzerStatus=false` nhất quán và được giữ nguyên khi nhận lại `setAlarm` cùng `revision`; board reboot được replay lại đúng trạng thái alarm/mute. |
| **T10 (Local LAN UI)** | Kiểm tra mã nguồn `fe/fire-smoke-figma/` và thử nghiệm thực tế qua `gateway/api.py` (kể cả khi dừng Mosquitto hoặc Gateway) | 0 import `mockData.ts`; hiển thị realtime nhiệt độ, khói (mV), độ tươi/mất kết nối từng board; nút `Ack`/`Mute` chỉ báo thành công khi nhận báo cáo mới `buzzerStatus=false` từ Node 2. |
| **T11 + T12 + T13 (CoreIOT)** | Đưa hơi cồn 1 chu kỳ (5 s) rồi rút; sau đó giữ liên tục ≥ 3 chu kỳ (15 s) rồi thêm 2 chu kỳ; kiểm tra hồi phục 3 chu kỳ bình thường | Vượt 1 lần: `WARNING` → `NORMAL` (**0 alarm, 0 thông báo, còi im**). Vượt 3 lần: tạo 1 Critical Alarm, gửi **đúng 1 thông báo** qua cổng `Created` (không lặp ở chu kỳ 4–5); hồi phục về `NORMAL` sau 3 chu kỳ bình thường trên đủ kênh đã kích hoạt. |
| **N05** *(tùy chọn)* | Chạy thực nghiệm khi tắt `be/` rồi bật lại `be/` + Mobile App `fe/` | Khi `be/` tắt: toàn bộ luồng lõi 8.0đ hoạt động bình thường. Khi `be/` bật: cảnh báo đồng bộ sang app, kết thúc chuyển `RESOLVED`, và mute có thời hạn trên app tắt được còi thật trên Board #2. |

---

## 8. Handoff Brief (Bàn giao Triển khai & Nghiệm thu sau mốc `934015b011`)

```text
Mục tiêu: Hoàn thiện, hợp nhất và nghiệm thu trên phần cứng thật Hệ thống Báo cháy Phòng Lab (2× YoloUNO ESP32-S3 + Laptop Python Gateway + CoreIOT, theo rubric T01, T07, T08, T10, T11, T12, T13, T15 và tùy chọn N05), giữ ranh giới rõ giữa đường chạy Legacy (SEN0570 trên Node 2) và cấu hình Phase 2 bench/mục tiêu (Node 1 AM2301B + SEN0570 phát ESP-NOW v1 mã hóa tới Node 2 & Fire.smoke trên tele/lab_node1/SENSOR).

Mốc phần mềm đã có tại commit đóng băng 934015b011 (chỉ mới có code & host/unit test, CHƯA nghiệm thu phần cứng):
- Node 1 (hw/tasmota/, docs/t01-tasmota-sensor-node.md): Custom Tasmota v16.0.0 build kit, AHT2x fresh-sample 30 s, MQTT TLS :8883 bắt buộc (BearSSL Lab CA), pairing cục bộ, Phase 2 FireSnapshot (AM2301B + SEN0570 ADC1 qua FIRE_ADC_GPIO) phát ESP-NOW v1 mã hóa (1 s) + Fire object trên tele/lab_node1/SENSOR; host test fire-pair-test & fire-snapshot-test.
- Node 2 production legacy (hw/firmware/): FreeRTOS safety/ring/web/mqtt, SEN0570 ADC1 legacy, MKE-M03, WS2812 (brightness 40), MQTT TLS :8883 + SNTP + cert_time, Web Server :80, local fallback 15–16 s; host Unity test_alarm_logic & test_cert_time.
- Node 2 bench receiver Phase 2 (hw/tasmota/bench/receiver/): Thu giải mã ESP-NOW v1 mã hóa, enrollment bench_node2 qua TLS :8883, host Unity test_enrollment & test_v1frame, công cụ so sánh offline tools/compare_rx_mqtt.py.
- Gateway & LAN UI & N05 (gateway/, fe/fire-smoke-figma/, be/, fe/): Mosquitto TLS :8883 + ACL + create-tls.sh, gateway/main.py + pairing.py + coreiot_client.py + api.py (HTTP polling, không WS) + backend_bridge.py không chặn + pytest; UI T10 đã bỏ mockData.ts + node --test.
- CoreIOT (CoreIOT/): RuleChain T12/T13 (lọc 3 chu kỳ, hồi phục 3 chu kỳ an toàn, revisioned setAlarm, TbNotificationNode trên cổng Created + configure_notifications.py), Dashboard T11 (entityName aliases, UNKNOWN fallback), test_detection.js & test_dashboard.js.

Đã tích hợp trong mã nguồn Phase 3 (KHÔNG được coi là đã triển khai hay nghiệm thu tại 934015b011):
- Di chuyển firmware production Arduino (hw/firmware/) sang thu ESP-NOW v1 + pairing.
- Di chuyển Gateway (gateway/) sang đọc Fire.smoke / Fire.smokeFault từ tele/lab_node1/SENSOR của Node 1.
- Các bản sửa lỗi về retry timing, peer rotation và công cụ so sánh rx/MQTT.

Điều kiện hoàn thành (Done means):
- Toàn bộ mục "TO VERIFY" về GPIO (kể cả FIRE_ADC_GPIO thật, bỏ giá trị tạm GPIO4), cực tính MKE-M03, NUM_LEDS WS2812 và bảng hiệu chuẩn SEN0570 sau 5 phút warm-up được đo và ghi nhận trong hw/hardware_docs/.
- Các ngưỡng tạm thời (TEMP_THRESHOLD=40, SMOKE_THRESHOLD=400 mV, LOCAL_SMOKE_THRESHOLD_MV=400 mV) được cập nhật đồng bộ theo số liệu đo thực tế.
- Các kiểm chứng TLS :8883 (từ chối plaintext/anonymous/sai CA, cold-boot không NTP), T01, T07, T08, T10, T11, T12, T13 (UUID thật, đúng 1 thông báo/đợt) và T15 đạt trên 2 board thật và tenant CoreIOT thật.
- Cổng bench Phase 2 đạt trên phần cứng (pairing status/approve/rotate/confirm, khởi động lạnh offline, đo thời gian phục hồi đối chiếu mục tiêu 30 s, compare_rx_mqtt.py exit 0 trên log thật), kiểm thử hồi quy bản tích hợp trước khi cắt chuyển dây SEN0570 sang Board #1 và thu hồi bench_node2.

Ngoài phạm vi (Out of scope):
- Thay đổi Java Entity / DB migration trong be/, thiết kế lại toàn bộ giao diện Expo trong fe/, tự triển khai ThingsBoard cục bộ (N07), và hiệu chuẩn ppm đạt chuẩn phòng thí nghiệm cho SEN0570.

Ràng buộc bắt buộc:
- Đúng 2 board YoloUNO (ESP32-S3) + 1 laptop; MQTT chỉ dùng TLS 1.2+ xác thực cổng 8883 (không hạ cấp plaintext/fingerprint); SEN0570 chỉ cấp 3.3V và nối ADC1 (GPIO1–10); giới hạn độ sáng WS2812 tránh brownout; tách tầng lõi 8.0đ khỏi Docker/PostgreSQL/Spring Boot; không lưu hay commit bí mật/chứng chỉ khóa riêng/bản chụp STATE.

Dừng và hỏi lại trước khi tiếp tục nếu:
- Xuất hiện lỗi build/phần cứng chưa rõ nguyên nhân, cần thao tác git/tệp mang tính phá hủy, cần thông tin chưa xác minh trên phần cứng/tenant thật (GPIO silkscreen, cực tính còi, NUM_LEDS, ngưỡng mV sau đo, quyền/UUID tenant CoreIOT), hoặc cần quyết định cutover khi cổng bench chưa đạt.
```
