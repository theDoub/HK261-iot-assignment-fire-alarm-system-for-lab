// Actuator firmware. The safety task evaluates peer smoke snapshots and drives the buzzer. Radio
// service, the web page, and MQTT run outside that task so a stalled network call cannot delay it.

#include <Arduino.h>
#include <ArduinoJson.h>
#include <PubSubClient.h>
#include <WebServer.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_system.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <freertos/task.h>

#include <algorithm>
#include <string.h>

#include <records.h>

#include "alarm_logic.h"
#include "config.h"
#include "hardware_io.h"
#include "peer_smoke.h"
#include "peer_transport.h"
#include "provision.h"
#include "setup_page.h"
#include "setup_wifi.h"
#include "web_page.h"

// Web server port and the serial monitor baud rate.
constexpr uint16_t WEB_PORT = 80;
constexpr unsigned long SERIAL_BAUD = 115200;

// Length of the buzzer and LED self-test started from the web page, in milliseconds.
constexpr unsigned long SELF_TEST_MS = 2000;
// Longest config body accepted on the setup AP, in bytes.
constexpr size_t MAX_CONFIG_BODY = 512;
// Time allowed for the reboot response to leave the socket before restarting.
constexpr unsigned long REBOOT_FLUSH_MS = 300;

constexpr char JSON_CONTENT_TYPE[] = "application/json";
// Room for the status document, the largest JSON the server sends.
constexpr size_t STATUS_JSON_SIZE = 512;
// Room for an ack whose id of MAX_ID_LENGTH bytes consists entirely of characters JSON escapes.
constexpr size_t ACK_SIZE = 160;
// The two cores: the safety task and the web task share the loop task's core, so a notification from
// the loop hands over at once; the MQTT task owns the other core, so a stalled socket never delays
// either of them.
static_assert(SAFETY_TASK_CORE == ARDUINO_RUNNING_CORE,
              "the safety task must run on the loop task's core");
static_assert(WEB_TASK_CORE == SAFETY_TASK_CORE, "the web task must run on the safety task's core");
static_assert(MQTT_TASK_CORE != ARDUINO_RUNNING_CORE,
              "the MQTT task must not share the loop task's core");

AlarmConfig makeAlarmConfig() {
  return AlarmConfig{static_cast<int>(LOCAL_SMOKE_THRESHOLD_MV), GATEWAY_STALE_MS,
                     static_cast<uint8_t>(REQUIRED_CYCLES), static_cast<size_t>(MAX_ID_LENGTH)};
}

// The MQTT task is the only code that touches the client; its socket and the web server's socket
// belong to the web task alone.
WiFiClientSecure networkClient;
PubSubClient mqtt(networkClient);
WebServer server(WEB_PORT);

// Shared state uses a short lock, never held across socket calls, Serial prints, or flash I/O.
SemaphoreHandle_t stateMutex = nullptr;

// The heartbeat timer starts at boot, when nothing else is running yet.
AlarmLogic alarmLogic(makeAlarmConfig(), 0);
PeerSmoke peerSmoke(alarmLogic, CYCLE_INTERVAL_MS, 0);

bool selfTestActive = false;
uint32_t selfTestStartedMs = 0;
// Increases on every mute. A publish compares it with the one it sent, so a mute is published even
// when no other value changes.
uint32_t muteCount = 0;

TaskHandle_t safetyTaskHandle = nullptr;
TaskHandle_t ringTaskHandle = nullptr;
TaskHandle_t mqttTaskHandle = nullptr;
// Carries the colour the safety task wants on the ring to the ring task. Writing never waits: a
// colour that was not taken yet is replaced by the newer one.
QueueHandle_t ringColorQueue = nullptr;

// What the safety task has last driven: the buzzer level, and the ring colour last handed over.
// Only the safety task uses them. The start values differ from the boot-time appearance (buzzer
// off, ring cleared, gateway online), which forces the first pass to set both.
bool buzzerDrawn = false;
RingColor ringColorDrawn = RingColor::Off;

// Written under the state lock by the MQTT task, so the web task reports connectivity without
// touching the MQTT socket.
bool mqttLinkUp = false;

// Boot mode and setup-AP Wi-Fi test state. Web task owns the test state.
bool setupMode = false;
SetupWifi wifiTest;

// The MQTT task's own copy of the publish bookkeeping: the revision and mute last accepted, when, and
// the earliest retry after a refused publish.
uint32_t publishedRevision = 0;
PeerHealth publishedPeer;
uint32_t publishedMuteCount = 0;
uint32_t lastStatePublishMs = 0;
uint32_t nextPublishMs = 0;
// Starts one interval in the past, so the first attempt runs as soon as Wi-Fi is up.
uint32_t lastAttemptMs = 0u - RECONNECT_INTERVAL_MS;

char clientId[20];

// False when the MQTT packet buffer could not be allocated; MQTT then stays off.
bool mqttEnabled = false;

// Holds the state lock for a scope.
struct StateLock {
  StateLock() { xSemaphoreTake(stateMutex, portMAX_DELAY); }
  ~StateLock() { xSemaphoreGive(stateMutex); }
  StateLock(const StateLock&) = delete;
  StateLock& operator=(const StateLock&) = delete;
};

// One consistent copy of the shared state.
struct Snapshot {
  Outputs outputs;
  FireStatus fireStatus;
  bool muted;
  bool gatewayOnline;
  PeerHealth peer;
  bool selfTestActive;
  uint32_t revision;
  uint32_t muteCount;
  bool mqttConnected;
};

// The caller holds the state lock.
Snapshot snapshotLocked() {
  return {alarmLogic.outputs(), alarmLogic.fireStatus(), alarmLogic.muted(),
          alarmLogic.gatewayOnline(millis()), peerSmoke.health(), selfTestActive,
          alarmLogic.revision(), muteCount, mqttLinkUp};
}

Snapshot takeSnapshot() {
  StateLock lock;
  return snapshotLocked();
}

// Milliseconds left until last + interval, or 0 once that time has passed. Wrap-safe.
uint32_t remainingMs(uint32_t now, uint32_t last, uint32_t interval) {
  const uint32_t elapsed = now - last;
  return elapsed < interval ? interval - elapsed : 0;
}

const char* resetReasonName(esp_reset_reason_t reason) {
  switch (reason) {
    case ESP_RST_POWERON:
      return "POWERON";
    case ESP_RST_EXT:
      return "EXT";
    case ESP_RST_SW:
      return "SW";
    case ESP_RST_PANIC:
      return "PANIC";
    case ESP_RST_INT_WDT:
      return "INT_WDT";
    case ESP_RST_TASK_WDT:
      return "TASK_WDT";
    case ESP_RST_WDT:
      return "WDT";
    case ESP_RST_DEEPSLEEP:
      return "DEEPSLEEP";
    case ESP_RST_BROWNOUT:
      return "BROWNOUT";
    case ESP_RST_SDIO:
      return "SDIO";
    case ESP_RST_UNKNOWN:
    default:
      return "UNKNOWN";
  }
}

void addStateKeys(JsonDocument& doc, const Snapshot& state) {
  doc["linkFault"] = state.peer.linkFault;
  if (state.peer.sensorFault == rx::SmokeFault::None) doc["sensorFault"] = nullptr;
  else doc["sensorFault"] = rx::smokeFaultName(state.peer.sensorFault);
  doc["buzzerStatus"] = state.outputs.buzzer;
  doc["ledStatus"] = state.outputs.led;
  doc["fireStatus"] = fireStatusName(state.fireStatus);
  doc["muted"] = state.muted;
  doc["gatewayOnline"] = state.gatewayOnline;
}

size_t buildStateJson(const Snapshot& state, char* buf, size_t cap) {
  JsonDocument doc;
  addStateKeys(doc, state);
  return serializeJson(doc, buf, cap);
}

// The status document adds the network facts to the state document.
size_t buildStatusJson(const Snapshot& state, char* buf, size_t cap) {
  JsonDocument doc;
  addStateKeys(doc, state);
  doc["mqttConnected"] = state.mqttConnected;
  doc["mqttHost"] = provisionConfig().host;
  doc["ip"] = WiFi.localIP().toString();
  doc["rssi"] = WiFi.RSSI();
  doc["uptimeS"] = millis() / 1000;
  return serializeJson(doc, buf, cap);
}

void sendStatus(int code, const Snapshot& state) {
  char buf[STATUS_JSON_SIZE];
  buildStatusJson(state, buf, sizeof buf);
  server.send(code, JSON_CONTENT_TYPE, buf);
}

// Publishes the state document built from one snapshot and reports whether the write succeeded. Its
// revision and mute are recorded only on success, so a state that failed to go out is published
// again. Runs in the MQTT task only.
bool publishState(const Snapshot& state) {
  char buf[MQTT_BUFFER_SIZE];
  buildStateJson(state, buf, sizeof buf);
  if (!mqtt.publish(TOPIC_STATE, buf)) {
    Serial.printf("mqtt: publish to %s failed (state %d)\n", TOPIC_STATE, mqtt.state());
    nextPublishMs = millis() + MQTT_PUBLISH_RETRY_MS;
    return false;
  }
  publishedRevision = state.revision;
  publishedPeer = state.peer;
  publishedMuteCount = state.muteCount;
  lastStatePublishMs = millis();
  return true;
}

// Publishes the state once per cycle, whenever it changed since the last successful publish, and
// after every mute. A state that changed twice between two passes is published once, in its latest
// form. Runs in the MQTT task only.
void publishStateIfDue() {
  if (!mqtt.connected()) {
    return;  // The current state goes out when the next connect succeeds.
  }
  if ((int32_t)(millis() - nextPublishMs) < 0) {
    return;  // A refused publish is retried after the backoff, not on every pass.
  }
  const Snapshot state = takeSnapshot();
  if (state.revision != publishedRevision || state.muteCount != publishedMuteCount ||
      state.peer != publishedPeer ||
      (uint32_t)(millis() - lastStatePublishMs) >= CYCLE_INTERVAL_MS) {
    publishState(state);
  }
}

void logFailure(const char* action, const char* topic, bool ok) {
  if (!ok) {
    Serial.printf("mqtt: %s on %s failed (state %d)\n", action, topic, mqtt.state());
  }
}

// Connects to the broker.
void connectMqtt() {
  const provision::Config& cfg = provisionConfig();
  if (!mqtt.connect(clientId, cfg.user, cfg.mpass, TOPIC_STATUS, 0, true, "offline",
                    true)) {
    // -2 is a failed TCP connect and -4 a CONNACK that did not arrive in time.
    Serial.printf("mqtt: connect to %s failed (state %d)\n", cfg.host, mqtt.state());
    return;
  }
  Serial.printf("mqtt: connected to %s\n", cfg.host);
  logFailure("subscribe", TOPIC_COMMAND, mqtt.subscribe(TOPIC_COMMAND, 1));
  logFailure("subscribe", TOPIC_GATEWAY_HEARTBEAT, mqtt.subscribe(TOPIC_GATEWAY_HEARTBEAT));
  logFailure("publish", TOPIC_STATUS, mqtt.publish(TOPIC_STATUS, "online", true));
  pairConnected(mqtt);
  // A reconnect republishes the current state at once.
  nextPublishMs = 0;
  publishState(takeSnapshot());
}

// The safety task owns the outputs; ring writes are handed off separately.
void wakeSafetyTask() { xTaskNotifyGive(safetyTaskHandle); }

void onPairInstalled(uint32_t generation) {
  {
    StateLock lock;
    peerSmoke.install(generation);
  }
  wakeSafetyTask();
}

// Writes one sanitized rx record as a single nonblocking serial write, so serial backpressure cannot
// stall the radio loop and other task logs cannot split the line.
void emitRxRecord(const rx::Frame& frame, uint32_t arrivalMs, uint32_t gapMs, bool ahtNew) {
  char line[512];
  if (!rx::formatRxRecord(frame, arrivalMs, gapMs, ahtNew, line, sizeof line)) return;
  const size_t len = strlen(line);
  if (len + 1 >= sizeof line) return;
  line[len] = '\n';
  Serial.write(reinterpret_cast<const uint8_t*>(line), len + 1);
}

void onPeerFrame(const rx::Frame& frame, uint32_t generation, uint32_t arrivalMs) {
  bool accepted;
  bool ahtNew = false;
  uint32_t gapMs = 0;
  {
    StateLock lock;
    accepted = peerSmoke.accept(frame, generation, arrivalMs, millis(), &ahtNew, &gapMs);
  }
  if (!accepted) return;
  wakeSafetyTask();
  emitRxRecord(frame, arrivalMs, gapMs, ahtNew);
}

// Applies one MQTT command under the lock and writes its ack, empty when it did not fit. Reports
// whether the command was applied. A rejected command ends nothing, so a running self-test keeps
// showing its outputs; an applied one ends the self-test, so the outputs show its effect.
bool applyCommand(const char* command, size_t length, char* ack, size_t ackCap) {
  StateLock lock;
  const bool applied = alarmLogic.handleCommand(command, length, ack, ackCap);
  if (applied) {
    selfTestActive = false;
  }
  return applied;
}

// Replaces the outputs in a success ack with those of the snapshot and reports whether the result is
// complete. The id and success fields are kept; an ack that cannot be parsed, or does not fit the
// buffer afterwards, stays unpublished rather than going out with stale outputs.
bool setAckOutputs(char* ack, size_t ackCap, const Snapshot& state) {
  JsonDocument doc;
  if (deserializeJson(doc, ack)) {
    return false;
  }
  doc["buzzerStatus"] = state.outputs.buzzer;
  doc["ledStatus"] = state.outputs.led;
  if (measureJson(doc) >= ackCap) {  // serializeJson would truncate instead
    return false;
  }
  serializeJson(doc, ack, ackCap);
  return true;
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  if (strcmp(topic, TOPIC_PAIR_CONFIG) == 0) {
    pairConfig(payload, length);
    return;
  }
  if (strcmp(topic, TOPIC_GATEWAY_HEARTBEAT) == 0) {
    {
      StateLock lock;
      // The heartbeat counts from the moment the MQTT task reads it, which is when it arrived.
      alarmLogic.onGatewayHeartbeat(millis());
    }
    wakeSafetyTask();
    return;
  }
  if (strcmp(topic, TOPIC_COMMAND) != 0) {
    return;
  }
  // The contract keeps command payloads under 512 bytes; a longer one is dropped without an ack.
  if (length >= static_cast<unsigned int>(MAX_COMMAND_PAYLOAD) + 1) {
    Serial.printf("mqtt: command of %u bytes dropped\n", length);
    return;
  }

  // The callback payload is not null-terminated, so copy it with its length.
  char command[MAX_COMMAND_PAYLOAD + 1];
  memcpy(command, payload, length);
  command[length] = '\0';

  char ack[ACK_SIZE];
  const bool applied = applyCommand(command, length, ack, sizeof ack);
  // Every reply describes the state after the safety pass that services this command, so an alarm
  // that this pass raises appears in the state and in the ack.
  wakeSafetyTask();
  const Snapshot state = takeSnapshot();
  // The ack follows a successful state publish only; otherwise the gateway retry or replay covers
  // the command.
  if (publishState(state)) {
    // The ack is empty when it did not fit the buffer.
    if (ack[0] != '\0') {
      if (applied && !setAckOutputs(ack, sizeof ack, state)) {
        Serial.println("mqtt: ack withheld because its outputs could not be updated");
      } else {
        logFailure("publish", TOPIC_ACK, mqtt.publish(TOPIC_ACK, ack));
      }
    }
  } else {
    Serial.println("mqtt: ack withheld because the state was not published");
  }
}

// True when the media type of the Content-Type header is application/json. The comparison ignores
// case, and parameters such as "; charset=utf-8" may follow the media type.
bool hasJsonContentType() {
  String mediaType = server.header("Content-Type");
  // Without a parameter, the cut leaves the whole header value.
  mediaType = mediaType.substring(0, mediaType.indexOf(';'));
  mediaType.trim();
  return mediaType.equalsIgnoreCase(JSON_CONTENT_TYPE);
}

void sendError(int code, const char* error) {
  char buf[64];
  JsonDocument doc;
  doc["error"] = error;
  serializeJson(doc, buf, sizeof buf);
  server.send(code, JSON_CONTENT_TYPE, buf);
}

// Answers a known path reached with the wrong method.
void rejectMethod(const char* allowed) {
  server.sendHeader("Allow", allowed);
  sendError(405, "method not allowed");
}

// A POST must carry a JSON content type; otherwise 415 is sent and false returned.
bool acceptJsonPost() {
  if (!hasJsonContentType()) {
    sendError(415, "unsupported media type");
    return false;
  }
  return true;
}

void routeRoot() {
  if (server.method() != HTTP_GET) {
    return rejectMethod("GET");
  }
  server.send_P(200, "text/html", WEB_PAGE_HTML);
}

void routeStatus() {
  if (server.method() != HTTP_GET) {
    return rejectMethod("GET");
  }
  sendStatus(200, takeSnapshot());
}

void routeMute() {
  if (server.method() != HTTP_POST) {
    return rejectMethod("POST");
  }
  if (!acceptJsonPost()) {
    return;
  }
  {
    StateLock lock;
    // A mute ends a running self-test.
    selfTestActive = false;
    alarmLogic.mute();
    muteCount++;
  }
  // The buzzer is silenced before the response, so the page sees the muted state at once. The MQTT
  // task is woken to publish it, and compares the mute count even without the notification.
  wakeSafetyTask();
  if (mqttTaskHandle != nullptr) {
    xTaskNotifyGive(mqttTaskHandle);
  }
  sendStatus(200, takeSnapshot());
}

// Starts the self-test and reports false when an alarm is active.
bool startSelfTest() {
  StateLock lock;
  if (alarmLogic.fireStatus() != FireStatus::Normal) {
    return false;
  }
  selfTestActive = true;
  selfTestStartedMs = millis();
  return true;
}

void routeTest() {
  if (server.method() != HTTP_POST) {
    return rejectMethod("POST");
  }
  if (!acceptJsonPost()) {
    return;
  }
  if (!startSelfTest()) {
    return sendError(409, "alarm active");
  }
  wakeSafetyTask();
  sendStatus(200, takeSnapshot());
}

void routeNotFound() { sendError(404, "not found"); }

// Sends the reboot ack, lets it leave the socket, then restarts.
void respondRebooting() {
  server.send(200, JSON_CONTENT_TYPE, "{\"rebooting\":true}");
  server.client().flush();
  delay(REBOOT_FLUSH_MS);
  ESP.restart();
}

// Setup-mode routes only.

void routeSetupRoot() {
  if (server.method() != HTTP_GET) {
    return rejectMethod("GET");
  }
  server.send_P(200, "text/html", SETUP_PAGE_HTML);
}

void routeConfig() {
  if (server.method() != HTTP_POST) {
    return rejectMethod("POST");
  }
  if (!acceptJsonPost()) {
    return;
  }
  const String body = server.hasArg("plain") ? server.arg("plain") : String();
  if (body.length() > MAX_CONFIG_BODY) {
    return sendError(413, "payload too large");
  }
  wifiTest.invalidate();
  provision::Config cfg;
  char err[64];
  if (!provision::fromJson(body.c_str(), body.length(), cfg, err, sizeof err)) {
    return sendError(400, err);
  }
  if (!provisionSaveConfig(cfg)) {
    return sendError(500, "save failed");
  }
  // Ack before the mode switch: joining the hotspot can move the AP channel and drop the client.
  server.send(200, JSON_CONTENT_TYPE, "{\"saved\":true}");
  wifiTest.start(cfg);
}

void routeSetupStatus() {
  if (server.method() != HTTP_GET) {
    return rejectMethod("GET");
  }
  server.send(200, JSON_CONTENT_TYPE, wifiTest.statusJson());
}

void routeProduction() {
  if (server.method() != HTTP_POST) {
    return rejectMethod("POST");
  }
  if (!acceptJsonPost()) {
    return;
  }
  if (!wifiTest.connected()) {
    return sendError(409, "wifi test not ok");
  }
  if (!provisionSetForce(false)) {
    return sendError(500, "save failed");
  }
  respondRebooting();
}

// Production-mode route: reboot into setup mode without accepting any credential from the LAN.

void routeSetup() {
  if (server.method() != HTTP_POST) {
    return rejectMethod("POST");
  }
  if (!acceptJsonPost()) {
    return;
  }
  if (!provisionSetForce(true)) {
    return sendError(500, "save failed");
  }
  respondRebooting();
}

void registerRoutes() {
  // Only the collected header is available to the handlers.
  const char* headerKeys[] = {"Content-Type"};
  server.collectHeaders(headerKeys, 1);

  // One handler per path, so each can answer other methods with 405 itself.
  if (setupMode) {
    // AP+STA listens on both interfaces during a test. Never serve setup over the LAN.
    auto apOnly = [](void (*handler)()) {
      return [handler]() {
        if (server.client().localIP() != WiFi.softAPIP()) return routeNotFound();
        handler();
      };
    };
    server.on("/", HTTP_ANY, apOnly(routeSetupRoot));
    server.on("/api/config", HTTP_ANY, apOnly(routeConfig));
    server.on("/api/setup-status", HTTP_ANY, apOnly(routeSetupStatus));
    server.on("/api/production", HTTP_ANY, apOnly(routeProduction));
  } else {
    server.on("/", HTTP_ANY, routeRoot);
    server.on("/api/status", HTTP_ANY, routeStatus);
    server.on("/api/mute", HTTP_ANY, routeMute);
    server.on("/api/test", HTTP_ANY, routeTest);
    server.on("/api/setup", HTTP_ANY, routeSetup);
  }
  server.onNotFound(routeNotFound);
}

// Drives the buzzer from one snapshot and hands the ring its colour. The buzzer write only happens
// on change. The ring colour goes to the ring task without waiting for it, and only on change.
void render(const Snapshot& state) {
  const bool buzzer = state.selfTestActive || state.outputs.buzzer;
  if (buzzer != buzzerDrawn) {
    setBuzzer(buzzer);
    buzzerDrawn = buzzer;
  }
  const bool healthy = state.gatewayOnline && !state.peer.linkFault &&
                       state.peer.sensorFault == rx::SmokeFault::None;
  const RingColor color = (state.selfTestActive || state.outputs.led) ? RingColor::Red
                          : healthy ? RingColor::Green : RingColor::Yellow;
  if (color != ringColorDrawn) {
    xQueueOverwrite(ringColorQueue, &color);
    ringColorDrawn = color;
  }
}

// Lights the ring in the colour the safety task last asked for. The ring driver waits for the end of
// its data transfer with no timeout, so a stalled ring can freeze only this task. It runs at the
// priority of the network loop and below the safety task, on the same core. It never writes to Serial.
void ringTask(void*) {
  // A stalled ring clear holds only this task; setup already prepared the buzzer.
  ringBegin();
  for (;;) {
    RingColor color;
    if (xQueueReceive(ringColorQueue, &color, portMAX_DELAY) == pdTRUE) {
      setRing(color);
    }
  }
}

// Runs decisions and drives the buzzer without radio, network, ring or serial I/O.
void safetyTask(void*) {
  for (;;) {
    uint32_t waitMs;
    Snapshot state;
    {
      StateLock lock;
      const uint32_t now = millis();
      peerSmoke.tick(now);
      // The self-test ends after SELF_TEST_MS, and at once when an alarm starts.
      if (selfTestActive &&
          ((uint32_t)(now - selfTestStartedMs) >= SELF_TEST_MS ||
           alarmLogic.fireStatus() != FireStatus::Normal)) {
        selfTestActive = false;
      }
      state = snapshotLocked();
      waitMs = std::min<uint32_t>(SAFETY_POLL_MS, peerSmoke.nextDeadlineIn(now));
      if (selfTestActive) {
        waitMs = std::min(waitMs, remainingMs(now, selfTestStartedMs, SELF_TEST_MS));
      }
    }
    render(state);
    // A notification from a network task ends the wait early; otherwise the next deadline does.
    ulTaskNotifyTake(pdTRUE, std::max<TickType_t>(1, pdMS_TO_TICKS(waitMs)));
  }
}

// Serves the page. Only this task touches the web server and its socket, so an MQTT connect or a
// packet write never delays a browser.
void webTask(void*) {
  bool started = false;
  for (;;) {
    if (!started && (setupMode || WiFi.status() == WL_CONNECTED)) {
      if (setupMode && !WiFi.softAP(provisionApSsid().c_str(), nullptr, 1, 0, 4)) {
        Serial.println("setup: softAP start failed; retrying");
        vTaskDelay(pdMS_TO_TICKS(1000));
        continue;
      }
      started = true;
      server.begin();
      if (setupMode) {
        Serial.printf("setup: ap_ssid=%s ip=%s\n", provisionApSsid().c_str(),
                      WiFi.softAPIP().toString().c_str());
      } else {
        Serial.printf("wifi: connected ip=%s broker_host=%s\n",
                      WiFi.localIP().toString().c_str(), provisionConfig().host);
      }
    }
    if (started) {
      if (setupMode) wifiTest.connected();
      server.handleClient();
    }
    vTaskDelay(pdMS_TO_TICKS(NETWORK_POLL_INTERVAL_MS));
  }
}

// Connects, loops and publishes. Only this task touches the MQTT client and its socket, so the web
// task never waits for, or disturbs, an MQTT connection attempt, and a mute or a command wakes it
// at once.
void mqttTask(void*) {
  const TickType_t idle = pdMS_TO_TICKS(NETWORK_POLL_INTERVAL_MS);
  bool hadWifi = false;
  for (;;) {
    const bool wifiUp = WiFi.status() == WL_CONNECTED;
    if (!mqttEnabled || !wifiUp) {
      if (hadWifi && !wifiUp) networkClient.stop();
      hadWifi = false;
      {
        StateLock lock;
        mqttLinkUp = false;
      }
      ulTaskNotifyTake(pdTRUE, idle);
      continue;
    }
    hadWifi = true;
    if (mqtt.connected()) {
      if (mqtt.loop()) {
        pairPoll(mqtt);
        publishStateIfDue();
      }
    } else if ((uint32_t)(millis() - lastAttemptMs) >= RECONNECT_INTERVAL_MS) {
      lastAttemptMs = millis();
      connectMqtt();
    }
    // The socket can block, including in connected(); never ask while holding the safety lock.
    const bool connected = mqtt.connected();
    {
      StateLock lock;
      mqttLinkUp = connected;
    }
    // A notification from a mute ends the wait early; otherwise the poll interval does.
    ulTaskNotifyTake(pdTRUE, idle);
  }
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  // Serial is diagnostic only; backpressure from a missing or slow host must never block a task.
  Serial.setTxTimeoutMs(0);
  provisionBegin();
  setupMode = provisionIsSetupMode();

  // The alarm work starts first, before anything that can stall: the Wi-Fi association and the boot
  // log. Without it the board would have no local alarm, so a failure restarts the board. The buzzer
  // is ready before any task can drive it.
  buzzerBegin();

  stateMutex = xSemaphoreCreateMutex();
  ringColorQueue = xQueueCreate(1, sizeof(RingColor));
  const bool started = stateMutex != nullptr && ringColorQueue != nullptr &&
                       xTaskCreatePinnedToCore(safetyTask, "safety", SAFETY_TASK_STACK_BYTES,
                                               nullptr, SAFETY_TASK_PRIORITY, &safetyTaskHandle,
                                               SAFETY_TASK_CORE) == pdPASS &&
                       xTaskCreatePinnedToCore(ringTask, "ring", RING_TASK_STACK_BYTES, nullptr,
                                               RING_TASK_PRIORITY, &ringTaskHandle,
                                               RING_TASK_CORE) == pdPASS;
  if (!started) {
    Serial.println("boot: could not start the alarm tasks, restarting");
    ESP.restart();
  }

  if (setupMode) {
    WiFi.persistent(false);
    WiFi.setAutoReconnect(false);
    WiFi.mode(WIFI_AP);
    const String apSsid = provisionApSsid();
    registerRoutes();
    const bool webStarted =
        xTaskCreatePinnedToCore(webTask, "web", WEB_TASK_STACK_BYTES, nullptr, 1, nullptr,
                                WEB_TASK_CORE) == pdPASS;
    if (!webStarted) {
      Serial.println("boot: could not start the web task, restarting");
      ESP.restart();
    }
    Serial.printf("boot: mode=setup wifi_ssid=%s built=%s %s\n", apSsid.c_str(), __DATE__, __TIME__);
    return;
  }

  uint8_t mac[6];
  peerBegin(mac);  // Load the installed pair and start listening before any AP or TLS attempt.
  snprintf(clientId, sizeof clientId, "node2-%02x%02x%02x%02x%02x%02x", mac[0], mac[1], mac[2],
           mac[3], mac[4], mac[5]);
  networkClient.setInsecure();
  networkClient.setHandshakeTimeout(MQTT_TLS_HANDSHAKE_TIMEOUT_S);
  networkClient.setTimeout(MQTT_CONNECT_TIMEOUT_MS);
  mqtt.setServer(provisionConfig().host, BROKER_TLS_PORT);
  mqtt.setCallback(onMqttMessage);
  // Without the buffer the client would write through a null pointer, so MQTT stays off while the
  // safety task, the ring task and the web server keep running.
  mqttEnabled = mqtt.setBufferSize(MQTT_BUFFER_SIZE);
  if (!mqttEnabled) {
    Serial.println("boot: mqtt buffer could not be allocated, mqtt disabled");
  }
  mqtt.setSocketTimeout(MQTT_SOCKET_TIMEOUT_S);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);

  registerRoutes();
  const bool networkStarted =
      xTaskCreatePinnedToCore(webTask, "web", WEB_TASK_STACK_BYTES, nullptr, 1, nullptr,
                              WEB_TASK_CORE) == pdPASS &&
      xTaskCreatePinnedToCore(mqttTask, "mqtt", MQTT_TASK_STACK_BYTES, nullptr, MQTT_TASK_PRIORITY,
                              &mqttTaskHandle, MQTT_TASK_CORE) == pdPASS;
  if (!networkStarted) {
    Serial.println("boot: could not start the network tasks, restarting");
    ESP.restart();
  }

  Serial.printf("boot: mode=production wifi_ssid=%s reset_reason=%s smoke_source=peer "
                "buzzer_pin=%d led_ring_pin=%d wifi_sleep=%s broker_host=%s broker_port=%d "
                "tls=certificate_unverified built=%s %s\n",
                provisionConfig().ssid, resetReasonName(esp_reset_reason()), BUZZER_PIN,
                LED_RING_PIN, WiFi.getSleep() == WIFI_PS_NONE ? "off" : "on",
                provisionConfig().host, BROKER_TLS_PORT, __DATE__, __TIME__);
}

// Cumulative counts survive lost USB lines. Snapshot under the lock, print outside it.
void reportPeerStats() {
  static uint32_t last = 0;
  if (millis() - last < 10000) return;
  uint32_t accepted, firstAt, gaps, age;
  {
    StateLock lock;
    last = millis();
    const auto& session = peerSmoke.session();
    const auto& counts = session.counters();
    accepted = counts.accepted;
    firstAt = counts.firstAt;
    gaps = counts.gaps;
    age = session.peerAgeMs(last);
  }
  Serial.printf("{\"ev\":\"stats\",\"at\":%lu,\"firstAt\":%lu,\"peerAgeMs\":%lu,"
                "\"n\":{\"accepted\":%lu,\"gaps\":%lu}}\n",
                (unsigned long)last, (unsigned long)firstAt, (unsigned long)age,
                (unsigned long)accepted, (unsigned long)gaps);
}

void loop() {
  if (!setupMode) {
    peerPoll();
    reportPeerStats();
  }
  vTaskDelay(pdMS_TO_TICKS(NETWORK_POLL_INTERVAL_MS));
}
