# Alarm logic library with native unit tests

Read `dispatch/00-common-rules.md` first.

**Model:** GLM-5.4, effort high. **Depends on:** the firmware skeleton (`platformio.ini` with `[env:native]`, and `include/config.h`).

## Requirements

Phase 3 in `phase-03-t07-firmware-core-io-mqtt-fallback.md`: sections "MQTT contract", "Alarm state and rules" (the state table is authoritative), step 2, and "Verification" (the native test list). Command parsing must match `CoreIOT/actuator_simulator.py:12-23` and `:62-74`. In particular, a JSON root that is not an object returns "Invalid JSON request".

## You own

- `hw/firmware/lib/alarm_logic/alarm_logic.h` (new)
- `hw/firmware/lib/alarm_logic/alarm_logic.cpp` (new)
- `hw/firmware/test/test_alarm_logic/test_main.cpp` (new)

## Interface (the integration worker codes against this; keep it)

```cpp
enum class FireStatus { Normal, FireAlarm, LocalAlarm };
const char* fireStatusName(FireStatus s);           // "NORMAL" | "FIRE_ALARM" | "LOCAL_ALARM"
struct Outputs { bool buzzer; bool led; };
struct AlarmConfig {
  int localThresholdMv; uint32_t gatewayStaleMs; uint8_t requiredCycles; size_t maxIdLength;
};

class AlarmLogic {
 public:
  AlarmLogic(const AlarmConfig& cfg, uint32_t bootMs);   // all off; lastHeartbeat = bootMs
  // Parses one lab/actuator/cmd payload and applies it per the state table.
  // Writes the ack JSON into ackOut:
  //   {"id":..,"success":true,"buzzerStatus":..,"ledStatus":..}
  //   {"id":..,"success":false,"error":"Invalid JSON request"|"Invalid RPC command"}
  // buzzerStatus/ledStatus are the effective outputs after applying.
  // id: an integer or a string of up to maxIdLength characters is echoed;
  // a missing id gives null; any other id makes the command fail with id null.
  bool handleCommand(const char* payload, size_t len, char* ackOut, size_t ackCap);
  void mute();                                         // web mute: same event as setBuzzer(false)
  void onGatewayHeartbeat(uint32_t nowMs);
  void onSmokeCycle(int smokeMv, uint32_t nowMs);      // once per 5 s cycle; also re-evaluates gatewayOnline
  bool gatewayOnline(uint32_t nowMs) const;
  Outputs outputs() const;                             // effective outputs
  FireStatus fireStatus() const;
  bool muted() const;
  uint32_t revision() const;  // increments on every change to outputs, fireStatus, muted or the
                              // gatewayOnline value last evaluated in onSmokeCycle/onGatewayHeartbeat
};
```

Pure C++17 with ArduinoJson only; no Arduino headers. Use wrap-safe elapsed time, `(uint32_t)(now - since)`. Do not add a clear-on-read flag; consumers compare `revision()` values.

## Done when

- `cd hw/firmware && ~/.platformio/penv/bin/pio test -e native` passes. It must include at least one test per state-table row and every case listed in Phase 3 "Verification", including:
  - non-object JSON;
  - `id` bounds;
  - mute in `NORMAL` followed by a local alarm that sounds;
  - cloud mute, then cloud clear, then a local alarm that sounds;
  - cloud mute, then gateway lost, then a local alarm that sounds;
  - boot with no heartbeat, then a local alarm after 15 s;
  - a local clear during a cloud alarm keeps the LED on;
  - `millis()` wrap.
- The library compiles for ESP32 too. `pio run -e yolo_uno` alone does not prove this: PlatformIO compiles a `lib/` library only when `src/` includes it, and the stub `main.cpp` does not. Write a probe `.cpp` in a scratch directory outside the repo that includes `alarm_logic.h` and calls every public method, then from `hw/firmware` run `~/.platformio/penv/bin/pio ci <probe.cpp> --lib lib/alarm_logic --project-conf platformio.ini -e yolo_uno`. It builds in a temporary directory, so it does not collide with other workers' builds.
- `[env:native]` builds with `-std=gnu++17`, matching the C++17 features the device toolchain accepts.
