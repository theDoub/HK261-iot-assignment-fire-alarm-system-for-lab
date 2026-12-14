# HK261 IoT — Tài liệu Thiết kế Hệ thống & Kế hoạch Triển khai
## Hệ thống Báo cháy Phòng Lab (Lab Fire Alarm System)

> **Trạng thái tài liệu:** Bản thiết kế kiến trúc & tư vấn kỹ thuật đã chốt (chưa triển khai code phần cứng/gateway).  
> **Ngày lập:** 2026-12-11  
> **Đối chiếu đề bài:** Course Project Requirements – Internet of Things (IoT), HK261 (2026–2027), Trường ĐH Bách Khoa – ĐHQG TP.HCM (`CoreIOT` + `ESP32-S3 YoloUNO`).

---

## 1. Mục tiêu & Ma trận Điểm số

Công thức chấm điểm theo đề bài:

$$\text{Điểm đồ án} = \min(8,\; \Sigma\text{Technology}) + \text{Report}\;(\le 2) + \min(1,\; \Sigma\text{Advanced}), \quad \text{tối đa } 10\text{ điểm}$$

### 1.1. Bảng ánh xạ Tiêu chí Kỹ thuật (8.0 / 8.0 điểm) & Điểm cộng (+1.0 điểm)

| Mã | Nhóm | Điểm | Vai trò trong hệ thống | Hiện trạng repo |
|---|---|:---:|---|---|
| **T01** | Cảm biến | 0.5 | **YoloUNO #1** chạy **Tasmota**, đọc nhiệt độ/độ ẩm từ **AM2301B** qua **I²C** (`0x38`), gửi MQTT về laptop Gateway. | ❌ Chưa làm |
| **T07** | Giao tiếp cục bộ | 1.0 | **YoloUNO #2** chạy **Arduino**, đọc khói **SEN0570**, điều khiển còi **MKE-M03** + vòng LED **WS2812**, tự host **Web Server tối giản** tại IP của board để xem trạng thái & tắt còi tại chỗ. | ❌ Chưa làm (`hw/firmware/src/main.cpp` rỗng) |
| **T08** | Local IoT Gateway | 1.0 | **Python Gateway trên laptop** (kèm Mosquitto MQTT broker cục bộ) thu dữ liệu từ 2 board, đẩy lên CoreIOT và chuyển lệnh RPC từ CoreIOT về đúng YoloUNO #2. | ❌ Chưa làm |
| **T10** | Local IoT Gateway | 1.0 | Giao diện giám sát & điều khiển trong mạng LAN trên **laptop Gateway**, tận dụng `fe/fire-smoke-figma/` (bỏ `mockData.ts`, nối trực tiếp `gateway.py`). | ❌ Chưa làm (mới có UI mock) |
| **T11** | CoreIOT Platform | 1.0 | Dashboard CoreIOT từ template (`CoreIOT/lab_fire_alarm_system.json`): biểu đồ nhiệt độ/khói, trạng thái cảnh báo, trạng thái đèn/còi, nút tắt còi từ xa. | 🟡 ~85% (cần rebind sang thiết bị thật & sửa lỗi hiển thị LED `°C`) |
| **T12** | CoreIOT Platform | 1.0 | RuleChain (`CoreIOT/fire_alarm_detection.json`) phân biệt vượt ngưỡng thoáng qua với tình trạng kéo dài (3 lần liên tiếp mỗi 5s mới kích hoạt `FIRE_ALARM` & gửi RPC). | 🟡 ~85% (cần chỉnh ngưỡng khói theo SEN0570 & export Root Rule Chain) |
| **T13** | CoreIOT Platform | 0.5 | Gửi thông báo cho người trực khi chuyển sang trạng thái cảnh báo, **mỗi đợt quá nhiệt/khói chỉ gửi đúng 1 lần** (nối từ cổng `Created` của `Create Fire Alarm`). | 🟠 ~25% (đã có cổng `Created`, chưa gắn node gửi thông báo) |
| **T15** | CoreIOT Platform | 2.0 | Đồng bộ **IoT Gateway trên CoreIOT** với Python Gateway trên laptop qua `v1/gateway/*`; khi demo thể hiện rõ **2 thiết bị con** ở cả 2 phía và đối chiếu trạng thái còi sau lệnh tắt từ xa. | ❌ Chưa làm (hiện mới chạy mô hình Direct bằng simulator) |
| **N05** | *(Bonus)* Advanced | +1.0 | Tận dụng cụm **Spring Boot `be/` + React Native Expo Mobile App `fe/`** có sẵn trong repo qua cầu nối REST **không chặn** từ `gateway.py` để nhận/xem cảnh báo và tắt còi trên điện thoại. | 🟡 Có sẵn CRUD app + API, chưa có cầu nối Gateway |

> **Tổng mục tiêu:** **8.0đ Kỹ thuật + tối đa 2.0đ Báo cáo + 1.0đ Bonus N05**.

---

## 2. Kiến trúc Hệ thống 2 Tầng (Tách rủi ro khi Demo)

Hệ thống được tách thành **2 tầng độc lập**:
- **Tầng Lõi (8.0đ kỹ thuật — bắt buộc):** `2× YoloUNO ↔ Mosquitto + Python Gateway ↔ CoreIOT Cloud` + `fe/fire-smoke-figma (T10)`. Chạy hoàn toàn độc lập, **không phụ thuộc Docker / PostgreSQL / Spring Boot / Expo**.
- **Tầng Mở rộng (Bonus +1.0đ N05 — tùy chọn):** `gateway/backend_bridge.py` chạy nền (timeout 2s, có `try/except`) đồng bộ cảnh báo & lệnh mute sang REST API có sẵn của `be/` để Mobile App `fe/` hoạt động thật. Nếu `be/` tắt, tầng lõi 8.0đ vẫn vận hành bình thường 100%.

```mermaid
flowchart LR
    subgraph LAN["Mạng LAN / Wi-Fi Demo (Khuyên dùng Hotspot điện thoại)"]
        B1["YoloUNO #1 (T01 - Tasmota)<br/>AM2301B I2C (0x38, GPIO11/12, 3.3V)"]
        B2["YoloUNO #2 (T07 - Arduino)<br/>SEN0570 Smoke (ADC1, 3.3V)<br/>MKE-M03 Buzzer + WS2812 Ring (5V)<br/>On-device Web Server (:80)"]
        subgraph LAPTOP["Laptop Local IoT Gateway (T08 + T10)"]
            BROKER["Mosquitto MQTT Broker (:1883)"]
            GW["Python Gateway Service<br/>(MQTT Bridge + Local HTTP/WS API)"]
            UI["fe/fire-smoke-figma (T10)<br/>(Bỏ mockData -> nối GW)"]
        end
        subgraph BONUS["Tầng Mở rộng (Bonus N05 +1.0đ)"]
            BE["be/ Spring Boot + PostgreSQL (:8080)"]
            APP["fe/ Expo Mobile App (Điện thoại)"]
        end
    end

    subgraph CLOUD["CoreIOT Cloud (T11 + T12 + T13 + T15)"]
        CGW["IoT Gateway Device (Is Gateway = true)<br/>2 sub-devices: Fire_Sensor_Test & Fire_Actuator_Test"]
        RC["RuleChain: 3x vượt ngưỡng (T12)<br/>+ Thông báo 1 lần/đợt (T13)"]
        DASH["CoreIOT Dashboard (T11)<br/>Biểu đồ + Nút Mute Buzzer"]
    end

    B1 -- "MQTT: tele/+/SENSOR (5s)" --> BROKER
    B2 -- "MQTT: lab/node2/state" --> BROKER
    BROKER <--> GW
    GW -- "MQTT: lab/actuator/cmd" --> B2
    UI <--> GW
    GW -. "REST bridge không chặn<br/>(ENABLE_BACKEND_BRIDGE)" .-> BE
    BE <--> APP
    GW <-- "v1/gateway/connect, telemetry, rpc (T15)" --> CGW
    CGW --> RC
    RC -- "RPC setAlarm / setBuzzer" --> CGW
    CGW --> DASH
```

---

## 3. Danh sách Phần cứng (BOM) & Quy tắc Đấu nối An toàn

### 3.1. Danh sách linh kiện (BOM)

| STT | Linh kiện | SL | Phân bổ | Nguồn mua / Tham khảo | Ghi chú kỹ thuật quan trọng |
|:---:|---|:---:|---|---|---|
| 1 | Board **OhStem YoloUNO (ESP32-S3)** | 2 | Board #1 (T01), Board #2 (T07) | Có sẵn | 16MB Flash, 8MB PSRAM, I2C mặc định `GPIO11/12`, USB-C Native CDC. |
| 2 | Cảm biến nhiệt độ & độ ẩm **I2C AM2301B** (ASAIR) | 1 | YoloUNO #1 (T01) | [Hshop AM2301B](https://hshop.vn/cam-bien-do-am-nhiet-do-i2c-am2301b-temperature-humidity-sensor-chinh-hang-asair) | 2.2–5.5V, I2C `0x38`, lõi AHT20, có vỏ & đầu nối 2.54mm. *(Tránh mua nhầm chip trần SMD `AHT20-F`).* |
| 3 | Cảm biến khói **DFRobot Fermion MEMS Smoke (SEN0570)** | 1 | YoloUNO #2 (T07) | [Hshop SEN0570](https://hshop.vn/cam-bien-khoi-dfrobot-fermion-mems-smoke-gas-detection-sensor-breakout-10-1000ppm) | 3.3–5V (<20mA), Analog định tính (nhạy khói & hơi cồn EtOH). **Bắt buộc bóc màng nylon bảo vệ** và ủ nóng ~5 phút. |
| 4 | Mạch còi báo **MKE-M03 Buzzer Module** | 1 | YoloUNO #2 (T07) | [Hshop MKE-M03](https://hshop.vn/mach-coi-bao-mke-m03-buzzer-module) | **Active Buzzer**, nguồn 5V, tín hiệu 3.3V/5V TTL, có sẵn transistor bảo vệ GPIO. |
| 5 | Module đèn **LED tròn RGB WS2812 NeoPixel Ring** | 1 | YoloUNO #2 (T07) | [Hshop WS2812 Ring](https://hshop.vn/module-den-led-tron-rgb-led-smd-5050-ws2812-neopixel-ring) | Nguồn 5V, 1 dây DATA (`DI`). Nên chọn loại 8 hoặc 12 LED và giới hạn độ sáng `setBrightness(40)`. |

### 3.2. Sơ đồ đấu nối khuyến nghị

#### YoloUNO #1 — Nút Cảm biến Nhiệt độ (T01 — Tasmota)

| Chân AM2301B | Nối vào YoloUNO #1 | Lưu ý |
|---|---|---|
| `VCC` | `3.3V` | An toàn hoàn toàn với mức logic I2C 3.3V của ESP32-S3 |
| `GND` | `GND` | Kiểm tra đúng thứ tự màu dây trên datasheet Hshop trước khi cấp nguồn |
| `SDA` | `GPIO11` (I2C SDA) | Khai báo `I2C SDA` trong Tasmota → Configure Module |
| `SCL` | `GPIO12` (I2C SCL) | Khai báo `I2C SCL` trong Tasmota → Configure Module |

#### YoloUNO #2 — Nút Khói + Đèn/Còi + Web Server cục bộ (T07 — Arduino)

| Linh kiện | Chân linh kiện | Nối vào YoloUNO #2 | Ràng buộc an toàn bắt buộc |
|---|---|---|---|
| **SEN0570 (Khói)** | `VCC` / `GND` / `A` | `3.3V` / `GND` / **chân ADC1 (`GPIO1`–`GPIO10`)** | **Cấm cắm vào ADC2 (`GPIO11`–`GPIO20`)** vì ADC2 không hoạt động khi bật Wi-Fi trên ESP32-S3. Cấp `3.3V` để điện áp Analog không vượt quá dải ADC. |
| **MKE-M03 (Còi)** | `VCC` / `GND` / `SIG` | `5V` / `GND` / Digital GPIO (VD: `GPIO5`) | Active Buzzer: chỉ cần `digitalWrite(PIN, HIGH/LOW)`. |
| **WS2812 (Đèn Ring)** | `5V` / `GND` / `DI` | `5V` / `GND` / Digital GPIO (VD: `GPIO7`) | Luôn nối `GND` trước khi cấp nguồn. Tránh `GPIO45` (NeoPixel onboard). **Giới hạn `setBrightness(40)`** và chỉ dùng màu đơn sắc (Đỏ/Vàng/Xanh) để tránh sụt áp USB gây reset MCU. |

---

## 4. Đặc tả Chi tiết Từng Thành phần

### 4.1. YoloUNO #1 — Cấu hình Tasmota + AM2301B (T01)
1. Flash bản `tasmota32s3-sensors.bin` (qua Tasmota Web Installer).
2. Vào Web UI Tasmota → `Configuration → Configure Module`, gán `GPIO11 = I2C SDA`, `GPIO12 = I2C SCL` → Save & reboot.
3. Mở Tasmota Console chạy:
   - `I2CScan` → xác nhận thấy thiết bị tại địa chỉ `0x38`.
   - Kiểm tra màn hình chính có hiển thị `AHT2X Temperature` / `Humidity` hay không. Nếu thấy `0x38` nhưng không hiện nhiệt độ, kiểm tra `I2CDriver` và biên dịch nhanh 1 bản `.bin` (bằng **TasmoCompiler** hoặc PlatformIO) có bật `#define USE_AHT2x` (Driver `I2CDriver43`).
4. Cấu hình MQTT trỏ về IP laptop (`1883`), topic ví dụ `tasmota_temp`, và cài chu kỳ gửi 5 giây (hoặc `TelePeriod 10` kết hợp rule).

### 4.2. YoloUNO #2 — Firmware Arduino & Web Server T07 (`hw/firmware/`)
- **Cập nhật `hw/firmware/platformio.ini`:**
  - Chuyển board sang `yolo_uno` (ESP32-S3) với cờ USB CDC: `-D ARDUINO_USB_MODE=1 -D ARDUINO_USB_CDC_ON_BOOT=1`.
  - Xóa các thư viện cũ không dùng (`DallasTemperature`, `Adafruit_MQ135`); sử dụng `PubSubClient`, `ArduinoJson`, `Adafruit NeoPixel` và `WebServer.h` (có sẵn trong Arduino ESP32 core).
- **Vòng lặp không chặn (`millis()`):** Tuyệt đối không dùng `delay()` dài trong `loop()` để `server.handleClient()` và `mqttClient.loop()` phản hồi tức thì.
- **Đọc cảm biến khói SEN0570:** Đọc trung bình 10 mẫu `analogReadMilliVolts(SMOKE_PIN)` để lọc nhiễu ADC. Dùng trực tiếp giá trị `mV` (định tính) làm trường `smoke` — không tự chế công thức quy đổi `ppm` chưa hiệu chuẩn.
- **Giao tiếp MQTT nội bộ (Mosquitto trên laptop):**
  - Publish định kỳ mỗi 5 giây (và publish tức thì ngay khi trạng thái đèn/còi thay đổi) lên `lab/node2/state`:
    ```json
    {"smoke": 420, "buzzerStatus": false, "ledStatus": false, "fireStatus": "NORMAL"}
    ```
  - Subscribe `lab/actuator/cmd` nhận lệnh từ Gateway:
    ```json
    {"method": "setAlarm", "params": {"buzzerStatus": true, "ledStatus": true}}
    {"method": "setAlarm", "params": {"buzzerStatus": false, "ledStatus": false}}
    {"method": "setBuzzer", "params": false}
    ```
- **Web Server cục bộ T07 (cổng `80`):**
  - `GET /`: Trang HTML/CSS/JS thuần siêu nhẹ (~60 dòng), tự cập nhật mỗi 2 giây qua `fetch('/api/status')`, hiển thị: trạng thái kết nối Gateway, mức khói (`mV`), trạng thái Buzzer (`ON/OFF`), trạng thái LED (`ON/OFF`), nút **Mute Buzzer (Tắt còi tại chỗ)** và nút **Test Buzzer/LED (2s)**.
  - `GET /api/status`: Trả JSON trạng thái hiện tại.
  - `POST /api/mute`: Tắt còi vật lý ngay lập tức (`buzzerStatus = false`, giữ nguyên LED nếu đang báo cháy) và lập tức publish trạng thái mới lên MQTT để đồng bộ ngược lên Laptop Gateway (T10) và CoreIOT (T11/T15).
- **Cơ chế an toàn cục bộ (Local Safety Fallback):** Nếu mất kết nối MQTT tới Gateway > 15 giây mà `smoke >= LOCAL_SMOKE_THRESHOLD` trong 3 chu kỳ liên tiếp, YoloUNO #2 tự kích hoạt còi + LED đỏ tại chỗ và vẫn cho phép tắt còi qua trang web T07.

### 4.3. Laptop Local IoT Gateway (`gateway/`) — T08, T10, T15 & Cầu nối N05
1. **Mosquitto MQTT Broker (LAN):** Chạy trên laptop, lắng nghe `0.0.0.0:1883`, mở port 1883 trên Firewall hệ điều hành.
2. **Python Gateway (`gateway/gateway.py`):**
   - **Phía LAN (Mosquitto):** Subscribe `tele/+/SENSOR` (lấy `temperature`, `humidity` từ Tasmota YoloUNO #1) và `lab/node2/state` (lấy `smoke`, `buzzerStatus`, `ledStatus` từ Arduino YoloUNO #2).
   - **Phía Cloud (CoreIOT IoT Gateway — T15):** Kết nối tới `app.coreiot.io:1883` bằng Access Token của thiết bị **Gateway** (tick *Is gateway* trên CoreIOT):
     - Khai báo 2 thiết bị con qua `v1/gateway/connect`: `{"device": "Fire_Sensor_Test"}` và `{"device": "Fire_Actuator_Test"}`.
     - Gửi telemetry gom được mỗi 5 giây qua `v1/gateway/telemetry`:
       ```json
       {
         "Fire_Sensor_Test": [{"values": {"temperature": 31.5, "smoke": 420}}],
         "Fire_Actuator_Test": [{"values": {"buzzerStatus": false, "ledStatus": false}}]
       }
       ```
     - Subscribe `v1/gateway/rpc`: nhận lệnh RPC từ CoreIOT dành cho `Fire_Actuator_Test` (`setAlarm` / `setBuzzer`), chuyển tiếp xuống `lab/actuator/cmd` trên Mosquitto LAN, đợi xác nhận từ YoloUNO #2 rồi phản hồi lại `v1/gateway/rpc`.
   - **Local HTTP/WS API cho T10:** Cung cấp `GET /api/state`, `GET /api/devices`, `POST /api/ack`, `POST /api/mute` ngay trong tiến trình Gateway (FastAPI/Flask) cho `fe/fire-smoke-figma/`.
   - **Cầu nối mở rộng sang `be/` (`gateway/backend_bridge.py` — Bonus N05):** Bật/tắt qua biến môi trường `ENABLE_BACKEND_BRIDGE=true/false`. Khi bật, chạy thread/async tách biệt với timeout 2s:
     - Chuyển sang `FIRE_ALARM` → gọi `POST /api/devices/{id}/alerts` trên Spring Boot `be/`.
     - Chuyển về `NORMAL` → gọi `PATCH /api/alerts/{id}/status` (`CLEARED`).
     - Poll `GET /api/suppressions` mỗi 3s → nếu người dùng mute trên Mobile App `fe/`, Gateway gửi `setBuzzer(false)` xuống YoloUNO #2.
3. **Giao diện cục bộ T10 (`fe/fire-smoke-figma/`):**
   - Loại bỏ hoàn toàn import `mockData.ts`.
   - Nối trực tiếp vào API của `gateway.py` để hiển thị nhiệt độ, mức khói, trạng thái kết nối của cả 2 board (YoloUNO #1 & #2), trạng thái đèn/còi và nút **Xác nhận cảnh báo / Tắt còi** trong mạng nội bộ.

### 4.4. Điều chỉnh cần làm trên CoreIOT (`CoreIOT/`) — T11, T12, T13, T15
1. Tạo 1 thiết bị Gateway mới trên CoreIOT (tick **Is gateway**) → để Gateway laptop tự động tạo/đồng bộ 2 thiết bị con `Fire_Sensor_Test` và `Fire_Actuator_Test` (**T15**).
2. Trong `CoreIOT/fire_alarm_detection.json`:
   - Cập nhật hằng số `SMOKE_THRESHOLD` khớp với giá trị `mV` thực nghiệm của SEN0570 (VD: sau khi đo mức nền ~200–400mV và mức có hơi cồn ~1000–2000mV).
   - Nối thêm nhánh **gửi thông báo (T13)** từ cổng **`Created`** của node `Create Fire Alarm` (dùng CoreIOT Notification Center hoặc REST API Call tới Telegram Bot/Webhook). Nhánh `Created` bảo đảm **mỗi đợt quá nhiệt/khói chỉ gửi đúng 1 thông báo**, không lặp khi nhận các gói telemetry kế tiếp trong cùng đợt cháy.
3. Export thêm cấu hình **Root Rule Chain** (đoạn chuyển tiếp telemetry sang `Fire Alarm Detection`) vào thư mục `CoreIOT/`.
4. Trong `CoreIOT/lab_fire_alarm_system.json`:
   - Rebind toàn bộ widget sang 2 thiết bị con được đồng bộ từ Gateway.
   - Bỏ đơn vị `°C` đang bị dính trên widget `LED Status` và đổi tên state cũ `Classroom air`.

---

## 5. Rủi ro Kỹ thuật, Bẫy Cần Tránh & Điểm Cần Xác minh Thực tế

### 5.1. Các bẫy tuyệt đối tránh
- ❌ **Không cắm SEN0570 vào chân ADC2 hoặc cấp nguồn 5V cho SEN0570:** ADC2 ngừng chạy khi ESP32-S3 bật Wi-Fi; nguồn 5V có thể đưa điện áp vượt 3.3V vào chân ADC.
- ❌ **Không bật WS2812 full trắng 100% độ sáng từ cổng USB YoloUNO:** Dòng tiêu thụ cao gây sụt áp (brownout reset) ngay khi còi hú và Wi-Fi truyền dữ liệu.
- ❌ **Không quên bóc màng nylon bảo vệ trên SEN0570** và nhớ cắm điện làm nóng (warm-up) ít nhất 5 phút trước khi đo ngưỡng hoặc demo.
- ❌ **Không dùng Wi-Fi trường để demo:** Dễ bị chặn giao tiếp giữa các thiết bị trong LAN (AP Client Isolation) và chặn cổng 1883 ra CoreIOT.
- ❌ **Không sửa Java Entity / DB migration trong `be/`** hoặc để lỗi Docker/Spring Boot làm gián đoạn luồng lõi 8.0đ.

### 5.2. Mẹo demo nhanh, an toàn trên lớp
- **Kích hoạt khói bằng hơi cồn (nước rửa tay khô / bông thấm cồn 70°):** SEN0570 cực nhạy với hơi Ethanol (EtOH), lên ngưỡng sau 2–3 giây và tự hồi phục nhanh — sạch, không khói mùi, an toàn trong phòng học.
- **Kích hoạt nhiệt độ AM2301B:** Dùng máy sấy tóc mini thổi ấm nhẹ ở khoảng cách an toàn (hoặc đặt ngưỡng nhiệt độ demo hợp lý, ví dụ `>= 36°C`).

### 5.3. Các thông số cần kiểm chứng trực tiếp khi có phần cứng (Unverified)
- [ ] **Sơ đồ chân thực tế `A0–A3` → `GPIO1–GPIO10` (ADC1)** trên đúng phiên bản YoloUNO đang cầm trên tay.
- [ ] **Driver `USE_AHT2x` (`I2CDriver43`)** có sẵn trong bản `tasmota32s3-sensors.bin` mới nhất hay cần build bằng TasmoCompiler.
- [ ] **Giá trị `mV` nền (không khí sạch) và `mV` kích hoạt (hơi cồn/khói)** thực tế của cảm biến SEN0570 sau 5 phút warm-up ở 3.3V.
- [ ] **Số bóng LED thực tế** (`NUM_LEDS`) trên vòng WS2812 đặt mua.
- [ ] **Quyền tạo Gateway device & gửi Notification/REST Call** trên tài khoản `app.coreiot.io` của nhóm.

---

## 6. Lộ trình & Work Checklist

### Checklist triển khai
- [ ] **Bước 1 (Phần cứng & BOM):** Nhận và kiểm tra 2× YoloUNO, AM2301B, SEN0570 (bóc màng bảo vệ), MKE-M03, WS2812 Ring; xác nhận chân ADC1 trên YoloUNO #2.
- [ ] **Bước 2 (T01 — YoloUNO #1):** Flash Tasmota, gán I2C `GPIO11/12`, kiểm tra `I2CScan` thấy `0x38`, đọc được nhiệt độ AM2301B và gửi MQTT về Mosquitto trên laptop.
- [ ] **Bước 3 (Hiệu chuẩn thực nghiệm SEN0570):** Chạy sketch đo `analogReadMilliVolts()` ở 3.3V sau 5 phút warm-up; ghi nhận bảng số liệu nền vs hơi cồn/khói để chốt `SMOKE_THRESHOLD` (lưu số liệu cho mục 4 báo cáo).
- [ ] **Bước 4 (T07 — YoloUNO #2):** Cập nhật `hw/firmware/platformio.ini` và viết `hw/firmware/src/main.cpp` (đọc SEN0570 không chặn, điều khiển MKE-M03 + WS2812 giới hạn sáng, MQTT 2 chiều, Web Server T07 `/`, `/api/status`, `/api/mute` + local fallback).
- [ ] **Bước 5 (T08 + T15 — Laptop Gateway):** Cài Mosquitto LAN, viết `gateway/gateway.py` đồng bộ 2 thiết bị con (`Fire_Sensor_Test`, `Fire_Actuator_Test`) lên CoreIOT IoT Gateway (`v1/gateway/*`) và chuyển tiếp RPC 2 chiều.
- [ ] **Bước 6 (T10 — Giao diện nội bộ):** Sửa `fe/fire-smoke-figma/` loại bỏ `mockData.ts`, nối vào HTTP/WS API của `gateway.py`.
- [ ] **Bước 7 (T11 + T12 + T13 — CoreIOT):** Cập nhật `SMOKE_THRESHOLD`, thêm nhánh gửi thông báo 1 lần/đợt (T13) từ cổng `Created`, sửa lỗi hiển thị widget LED `°C` / state name, rebind sang 2 sub-device Gateway và export lại Root Rule Chain.
- [ ] **Bước 8 (N05 — Bonus Mobile App):** Viết `gateway/backend_bridge.py` không chặn nối REST API có sẵn của `be/` để Mobile App `fe/` hiển thị cảnh báo & tắt còi thật.
- [ ] **Bước 9 (Đóng gói & Nộp bài):** Test toàn mạch trên Hotspot, chụp ảnh evidence thật cho từng tiêu chí, quay video demo 5–10 phút, cập nhật `README.md` gốc, kiểm tra commit history đầy đủ từng thành viên và viết báo cáo PDF `[ClassCode]_[GroupCode]_IoTReport.pdf` (ghi rõ phần tái sử dụng từ MultiProject và phần làm mới).

---

## 7. Tiêu chí Nghiệm thu (Success Metrics)

| Hạng mục | Cách kiểm chứng cụ thể | Mục tiêu đạt |
|---|---|---|
| **T01** | Console Tasmota chạy `I2CScan` và theo dõi broker Mosquitto trên laptop | Thấy địa chỉ `0x38`; nhận `Temperature` đều đặn ≥ 5 phút liên tục, 0 lần rớt kết nối. |
| **T07** | `curl http://<IP_YoloUNO_2>/api/status` & `POST /api/mute` trong khi Wi-Fi + MQTT đang chạy | HTTP `200` trong `< 300ms`; tắt còi vật lý trong `< 500ms`; 0 lần reset khi bật cùng lúc WS2812 + còi. |
| **T08 + T15** | Mở danh sách thiết bị trên Laptop Gateway và trên CoreIOT Gateway | Hiện đúng **2 thiết bị con** khớp tên ở cả 2 phía; lệnh Mute từ CoreIOT tắt còi vật lý & cập nhật `buzzerStatus=false` trên cả 3 nơi trong `< 2s`. |
| **T10** | Mở `fe/fire-smoke-figma/` trên laptop và kiểm tra mã nguồn | 0 import từ `mockData.ts`; hiển thị nhiệt độ + khói realtime; nút xác nhận/tắt còi điều khiển được YoloUNO #2 thật. |
| **T12 + T13** | Đưa bông cồn vào 1 chu kỳ (5s) rồi rút; sau đó giữ liên tục 3 chu kỳ (15s) rồi thêm 2 chu kỳ nữa | Vượt 1 lần: `WARNING` → `NORMAL` (**0 alarm, 0 thông báo, còi im**). Vượt 3 lần: bật còi + LED đỏ, tạo 1 Critical Alarm, gửi **đúng 1 thông báo** (không lặp ở chu kỳ 4–5). |
| **N05** *(tùy chọn)* | Test tắt `be/` rồi bật lại `be/` + Mobile App `fe/` | Khi `be/` tắt: toàn bộ 8.0đ lõi vẫn chạy 100%. Khi `be/` bật: cảnh báo hiện trên app trong `< 5s` và tắt cảnh báo từ app tắt được còi thật. |

---

## 8. Handoff Brief (Dùng trực tiếp cho `/ak-plan` hoặc `/ak-cook`)

```text
Objective: Implement the 2-board YoloUNO + Laptop Python Gateway fire alarm system (T01, T07, T08, T10, T11, T12, T13, T15 = 8.0 Tech pts) by writing Arduino firmware with a minimal on-device web server (T07) on YoloUNO #2, configuring Tasmota + AM2301B on YoloUNO #1 (T01), building the Python MQTT-to-CoreIOT IoT Gateway (T08/T15), wiring fe/fire-smoke-figma directly to the Gateway for local LAN UI (T10), updating CoreIOT RuleChain/Dashboard (T11/T12/T13), and adding an optional non-blocking REST bridge to existing be/ + fe/ Expo app for bonus N05.
Done means:
- hw/firmware/ builds cleanly for ESP32-S3 (YoloUNO #2) using Arduino framework, reads SEN0570 via an ADC1 pin (3.3V), drives MKE-M03 active buzzer and WS2812 ring (5V, brightness-limited), speaks MQTT to local Mosquitto, and serves a minimal T07 web page (GET /, GET /api/status, POST /api/mute) that silences the buzzer and syncs state upstream.
- Tasmota setup guide and verified MQTT payload parser for YoloUNO #1 + AM2301B (I2C 0x38 on GPIO11/12) are documented and wired into the Gateway.
- gateway/gateway.py aggregates both LAN boards via local Mosquitto, synchronizes two sub-devices (Fire_Sensor_Test, Fire_Actuator_Test) to CoreIOT via Gateway MQTT API (v1/gateway/*), relays RPC commands (setAlarm, setBuzzer) bidirectionally, and exposes local HTTP/WS endpoints for T10.
- fe/fire-smoke-figma no longer uses mockData.ts and displays real-time temperature, smoke, LED/buzzer state, and local alert acknowledgment/mute via gateway.py.
- CoreIOT/fire_alarm_detection.json includes calibrated smoke threshold and a once-per-incident notification branch (T13) from Create Fire Alarm (Created), and CoreIOT/lab_fire_alarm_system.json fixes the LED unit/state naming; Root Rule Chain export is added.
- gateway/backend_bridge.py optionally syncs alerts and mute suppressions with existing be/ REST APIs without blocking the core 8.0-point pipeline when be/ is offline.
Out of scope: Modifying Spring Boot Java entities/DB schema in be/, rebuilding the Expo mobile app UI in fe/, self-deploying ThingsBoard locally (N07), and laboratory-grade ppm calibration of SEN0570.
Constraints: Exactly 2 YoloUNO (ESP32-S3) boards + 1 laptop; Arduino framework on YoloUNO #2; SEN0570 must use an ADC1 pin at 3.3V; WS2812 brightness must be capped to prevent USB brownout; preserve compatibility with CoreIOT RuleChain/Dashboard contracts; keep core 8.0-point pipeline independent of Docker/PostgreSQL/Spring Boot.
Stop and ask only if: an unexplained build/hardware failure occurs, a destructive/irreversible git or file action is needed, a change falls outside this repository or confirmed scope, or one of the unverified hardware facts (YoloUNO ADC1 silkscreen mapping, Tasmota prebuilt USE_AHT2x support, SEN0570 baseline/trigger mV values, WS2812 LED count, or CoreIOT tenant credentials/notification channel) is required to proceed.
```
