// Sensor node firmware. A safety task samples the smoke sensor, runs the alarm cycle and drives the
// buzzer, while the Arduino loop serves the web page and MQTT. A stalled network call can delay
// messages, never an alarm or the buzzer.
// Every decision lives in alarm_logic; this file only wires it to the hardware and the network.

#if !__has_include("secrets.h")
#error "secrets.h is missing: copy include/secrets.example.h to include/secrets.h and fill in the values"
#endif

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <WebServer.h>
#include <WiFi.h>
#include <ctype.h>
#include <esp_system.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <freertos/task.h>

#include <algorithm>
#include <string.h>

#include "alarm_logic.h"
#include "config.h"
#include "hardware_io.h"
#include "secrets.h"
#include "web_page.h"

#if !defined(MQTT_USERNAME) || !defined(MQTT_PASSWORD)
#error "secrets.h must define MQTT_USERNAME and MQTT_PASSWORD: see include/secrets.example.h"
#endif

// Web server port and the serial monitor baud rate.
constexpr uint16_t WEB_PORT = 80;
constexpr unsigned long SERIAL_BAUD = 115200;

// NVS namespace and key holding the broker host set from the web page.
constexpr char PREFS_NAMESPACE[] = "firealarm";
constexpr char PREFS_KEY_HOST[] = "mqtt_host";

// Longest broker host accepted from the web page, without the terminator.
constexpr size_t MQTT_HOST_LENGTH = 63;
// Length of the buzzer and LED self-test started from the web page, in milliseconds.
constexpr unsigned long SELF_TEST_MS = 2000;

constexpr char JSON_CONTENT_TYPE[] = "application/json";
// Room for the status document, the largest JSON the server sends.
constexpr size_t STATUS_JSON_SIZE = 384;
// Room for an ack whose id of MAX_ID_LENGTH bytes consists entirely of characters JSON escapes.
constexpr size_t ACK_SIZE = 160;

// Both tasks below must share the core of the loop task: a notification from the loop hands over at
// once, because each of them outranks or yields to the loop as described where they are created.
static_assert(SAFETY_TASK_CORE == ARDUINO_RUNNING_CORE && RING_TASK_CORE == ARDUINO_RUNNING_CORE,
              "the safety and ring tasks must run on the loop task's core");

AlarmConfig makeAlarmConfig() {
  return AlarmConfig{static_cast<int>(LOCAL_SMOKE_THRESHOLD_MV), GATEWAY_STALE_MS,
                     static_cast<uint8_t>(REQUIRED_CYCLES), static_cast<size_t>(MAX_ID_LENGTH)};
}

NetworkClient networkClient;
PubSubClient mqtt(networkClient);
WebServer server(WEB_PORT);
Preferences prefs;

// State shared by the safety task and the network loop. Every access takes stateMutex and holds it
// only for work that cannot block: never across a socket call, a Serial print, an NVS access or an
// ADC read. A reader copies the state under the lock and works on the copy.
SemaphoreHandle_t stateMutex = nullptr;

// The heartbeat timer starts at boot, when nothing else is running yet.
AlarmLogic alarmLogic(makeAlarmConfig(), 0);
// Latest smoke reading in millivolts, or -1 before the first sample and when it is not valid.
int smokeMv = -1;

bool selfTestActive = false;
uint32_t selfTestStartedMs = 0;

TaskHandle_t safetyTaskHandle = nullptr;
TaskHandle_t ringTaskHandle = nullptr;
// Carries the colour the safety task wants on the ring to the ring task. Writing never waits: a
// colour that was not taken yet is replaced by the newer one.
QueueHandle_t ringColorQueue = nullptr;

// What the safety task has last driven: the buzzer level, and the ring colour last handed over.
// Only the safety task uses them. The start values differ from the boot-time appearance (buzzer
// off, ring cleared, gateway online), which forces the first pass to set both.
bool buzzerDrawn = false;
RingColor ringColorDrawn = RingColor::Off;

// PubSubClient keeps the pointer handed to setServer, so the host lives here for good.
char mqttHost[MQTT_HOST_LENGTH + 1];
char clientId[20];

uint32_t lastAttemptMs = 0;
// Revision of the last state document that the broker accepted, and when that was.
uint32_t publishedRevision = 0;
uint32_t lastStatePublishMs = 0;

bool webStarted = false;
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
  int smokeMv;
  bool selfTestActive;
  uint32_t revision;
};

// The caller holds the state lock.
Snapshot snapshotLocked() {
  return Snapshot{alarmLogic.outputs(), alarmLogic.fireStatus(), alarmLogic.muted(),
                  alarmLogic.gatewayOnline(millis()), smokeMv, selfTestActive, alarmLogic.revision()};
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

// Adds the keys of the published state document.
void addStateKeys(JsonDocument& doc, const Snapshot& state) {
  doc["smoke"] = state.smokeMv;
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
  doc["mqttConnected"] = mqtt.connected();
  doc["mqttHost"] = mqttHost;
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

// Publishes the state document built from one snapshot and reports whether the write succeeded.
// Its revision is recorded only on success, so a state that failed to go out is published again.
bool publishState(const Snapshot& state) {
  char buf[MQTT_BUFFER_SIZE];
  buildStateJson(state, buf, sizeof buf);
  if (!mqtt.publish(TOPIC_STATE, buf)) {
    Serial.printf("mqtt: publish to %s failed (state %d)\n", TOPIC_STATE, mqtt.state());
    return false;
  }
  publishedRevision = state.revision;
  lastStatePublishMs = millis();
  return true;
}

// Publishes the state once per cycle and whenever it changed since the last successful publish. A
// state that changed twice between two loop passes is published once, in its latest form.
void publishStateIfDue() {
  if (!mqtt.connected()) {
    return;  // The current state goes out when the next connect succeeds.
  }
  const Snapshot state = takeSnapshot();
  if (state.revision != publishedRevision ||
      (uint32_t)(millis() - lastStatePublishMs) >= CYCLE_INTERVAL_MS) {
    publishState(state);
  }
}

void logFailure(const char* action, const char* topic, bool ok) {
  if (!ok) {
    Serial.printf("mqtt: %s on %s failed (state %d)\n", action, topic, mqtt.state());
  }
}

// About 2 s when the broker is down: DNS for a host that is not an IP literal, then the TCP
// connect (MQTT_CONNECT_TIMEOUT_MS), then the CONNACK wait (MQTT_SOCKET_TIMEOUT_S). Not a hard
// bound: every socket write waits up to 10 s when the peer accepts nothing, and the connect
// packet, two subscribes and two publishes each add one such write.
void connectMqtt() {
  lastAttemptMs = millis();
  const char* username = MQTT_USERNAME[0] ? MQTT_USERNAME : nullptr;
  if (!mqtt.connect(clientId, username, username ? MQTT_PASSWORD : nullptr, TOPIC_STATUS, 0, true,
                    "offline")) {
    // -2 is a failed TCP connect and -4 a CONNACK that did not arrive in time.
    Serial.printf("mqtt: connect to %s failed (state %d)\n", mqttHost, mqtt.state());
    return;
  }
  Serial.printf("mqtt: connected to %s\n", mqttHost);
  logFailure("subscribe", TOPIC_COMMAND, mqtt.subscribe(TOPIC_COMMAND, 1));
  logFailure("subscribe", TOPIC_GATEWAY_HEARTBEAT, mqtt.subscribe(TOPIC_GATEWAY_HEARTBEAT));
  logFailure("publish", TOPIC_STATUS, mqtt.publish(TOPIC_STATUS, "online", true));
  publishState(takeSnapshot());
}

// Hands the outputs to the safety task. It has the higher priority on this core, so it preempts the
// loop at once and sets the buzzer while the loop is still in this call; the ring is drawn by the
// ring task a moment later. The one exception is a safety task that is inside a short ADC driver
// lock: a notification only wakes a task that waits for one, so the reply can then precede the
// buzzer write by the length of that lock.
void wakeSafetyTask() { xTaskNotifyGive(safetyTaskHandle); }

// Applies one MQTT command under the lock and writes its ack, empty when it did not fit. Reports
// whether the command was applied.
bool applyCommand(const char* command, size_t length, char* ack, size_t ackCap) {
  StateLock lock;
  const bool applied = alarmLogic.handleCommand(command, length, ack, ackCap);
  // Any command ends a running self-test, so the outputs show the command's effect.
  selfTestActive = false;
  return applied;
}

// Replaces the outputs in a success ack with those of the snapshot and reports whether the result
// is complete. The id and success fields are kept; an ack that cannot be parsed, or does not fit
// the buffer afterwards, stays unpublished rather than going out with stale outputs.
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
  if (strcmp(topic, TOPIC_GATEWAY_HEARTBEAT) == 0) {
    {
      StateLock lock;
      // The heartbeat counts from the moment the loop reads it. A loop stalled by a web request or
      // a socket wait can therefore make a heartbeat look younger than it is.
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
  }
  wakeSafetyTask();
  // The reply describes the state after the safety pass that applies the mute.
  const Snapshot state = takeSnapshot();
  if (mqtt.connected()) {
    publishState(state);
  }
  sendStatus(200, state);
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

// Reports how far the JSON parser got, so text after the JSON value can be rejected.
struct CountingReader {
  const char* data;
  size_t len;
  size_t pos = 0;

  int read() { return pos < len ? static_cast<unsigned char>(data[pos++]) : -1; }
};

bool isBlank(const char* s, size_t len) {
  for (size_t i = 0; i < len; i++) {
    const char c = s[i];
    if (c != ' ' && c != '\t' && c != '\n' && c != '\r') {
      return false;
    }
  }
  return true;
}

// Copies the requested broker host, or the compiled-in default for an exactly empty string. A host
// has 1 to MQTT_HOST_LENGTH characters from letters, digits, dots and hyphens. A NUL inside the
// decoded string is rejected: string handling would otherwise see only the characters before it.
bool copyHost(const JsonString& requested, char* host) {
  const size_t length = requested.size();
  if (requested.isNull() || length > MQTT_HOST_LENGTH ||
      memchr(requested.c_str(), '\0', length) != nullptr) {
    return false;
  }
  if (length == 0) {
    strlcpy(host, MQTT_HOST_DEFAULT, MQTT_HOST_LENGTH + 1);
    return true;
  }
  for (size_t i = 0; i < length; i++) {
    const unsigned char c = static_cast<unsigned char>(requested.c_str()[i]);
    if (!isalnum(c) && c != '.' && c != '-') {
      return false;
    }
  }
  memcpy(host, requested.c_str(), length);
  host[length] = '\0';
  return true;
}

// Ends the session on the current broker before the host changes. A graceful disconnect cancels the
// will, so the retained offline marker is published first. When that write fails, the socket closes
// without a disconnect packet and the broker publishes the will instead.
void leaveBroker() {
  if (!mqtt.connected()) {
    return;
  }
  if (mqtt.publish(TOPIC_STATUS, "offline", true)) {
    mqtt.disconnect();
  } else {
    networkClient.stop();
  }
}

void routeConfig() {
  if (server.method() != HTTP_POST) {
    return rejectMethod("POST");
  }
  if (!acceptJsonPost()) {
    return;
  }
  // The web server parses the query string first and then adds the body as an argument named
  // "plain", so a query argument would be found by name first. The body alone is accepted, and it
  // must be the whole request body: an absent body leaves only query arguments, and a body with an
  // embedded NUL byte reaches the handler shortened.
  const String body = server.arg("plain");
  const int bodyLength = server.clientContentLength();
  if (server.args() != 1 || bodyLength <= 0 || static_cast<size_t>(bodyLength) != body.length()) {
    return sendError(400, "invalid host");
  }
  // The whole body must be the one JSON object: nothing may follow it.
  CountingReader reader{body.c_str(), body.length()};
  JsonDocument doc;
  char host[MQTT_HOST_LENGTH + 1];
  if (deserializeJson(doc, reader) || !doc.is<JsonObjectConst>() ||
      !isBlank(body.c_str() + reader.pos, body.length() - reader.pos) ||
      !copyHost(doc["mqttHost"].as<JsonString>(), host)) {
    return sendError(400, "invalid host");
  }

  // The host is stored before anything live changes, so a failed write leaves both the live host and
  // the MQTT session as they are. putString returns the stored length, or 0 when the write or its
  // commit failed; the stored host is never empty.
  const bool stored =
      prefs.begin(PREFS_NAMESPACE, false) && prefs.putString(PREFS_KEY_HOST, host) > 0;
  prefs.end();
  if (!stored) {
    return sendError(500, "storage failed");
  }
  if (strcmp(host, mqttHost) != 0) {
    leaveBroker();
    // The MQTT client keeps a pointer to the host, so it is replaced in place.
    strlcpy(mqttHost, host, sizeof mqttHost);
    Serial.printf("mqtt: broker host set to %s\n", mqttHost);
  }
  sendStatus(200, takeSnapshot());
}

void routeNotFound() { sendError(404, "not found"); }

void registerRoutes() {
  // Only the collected header is available to the handlers.
  const char* headerKeys[] = {"Content-Type"};
  server.collectHeaders(headerKeys, 1);

  // One handler per path, so each can answer other methods with 405 itself.
  server.on("/", HTTP_ANY, routeRoot);
  server.on("/api/status", HTTP_ANY, routeStatus);
  server.on("/api/mute", HTTP_ANY, routeMute);
  server.on("/api/test", HTTP_ANY, routeTest);
  server.on("/api/config", HTTP_ANY, routeConfig);
  server.onNotFound(routeNotFound);
}

void loadMqttHost() {
  // A read-only open fails when the namespace does not exist yet, which leaves the default.
  if (prefs.begin(PREFS_NAMESPACE, true)) {
    const String stored = prefs.getString(PREFS_KEY_HOST, MQTT_HOST_DEFAULT);
    prefs.end();
    strlcpy(mqttHost, stored.c_str(), sizeof mqttHost);
    return;
  }
  strlcpy(mqttHost, MQTT_HOST_DEFAULT, sizeof mqttHost);
}

void startWeb() {
  server.begin();
  Serial.printf("wifi: connected ip=%s broker_host=%s\n", WiFi.localIP().toString().c_str(),
                mqttHost);
}

// Drives the buzzer from one snapshot and hands the ring its colour. The buzzer write only happens
// on change. The ring colour goes to the ring task without waiting for it, and only on change.
void render(const Snapshot& state) {
  const bool buzzer = state.selfTestActive || state.outputs.buzzer;
  if (buzzer != buzzerDrawn) {
    setBuzzer(buzzer);
    buzzerDrawn = buzzer;
  }
  const RingColor color =
      (state.selfTestActive || state.outputs.led)
          ? RingColor::Red
          : state.gatewayOnline ? RingColor::Green : RingColor::Yellow;
  if (color != ringColorDrawn) {
    xQueueOverwrite(ringColorQueue, &color);
    ringColorDrawn = color;
  }
}

// Lights the ring in the colour the safety task last asked for. The ring driver waits for the end of
// its data transfer with no timeout, so a stalled ring can freeze only this task. It runs at the
// priority of the network loop and below the safety task, on the same core. It never writes to Serial.
void ringTask(void*) {
  // Prepares the ring. A stalled clear holds only this task; the buzzer and the smoke input are
  // already prepared by setup().
  ringBegin();
  for (;;) {
    RingColor color;
    if (xQueueReceive(ringColorQueue, &color, portMAX_DELAY) == pdTRUE) {
      setRing(color);
    }
  }
}

// Samples the smoke sensor, runs the alarm cycle and drives the buzzer. It is the only code that
// reads the ADC and writes the buzzer, so a stalled web or MQTT call in the loop, or a stalled ring,
// cannot delay an alarm. It never writes to Serial: a USB serial write can block for about two
// seconds.
void safetyTask(void*) {
  uint32_t lastSampleMs = 0;
  uint32_t lastCycleMs = 0;
  for (;;) {
    // The sample schedule may use a time taken outside the lock.
    const uint32_t sampledAt = millis();
    const bool sampleDue = (uint32_t)(sampledAt - lastSampleMs) >= SAMPLE_INTERVAL_MS;
    const bool cycleDue = (uint32_t)(sampledAt - lastCycleMs) >= CYCLE_INTERVAL_MS;
    // The read is the slowest step of a pass and writes nothing shared, so it runs outside the lock.
    const int reading = sampleDue ? readSmokeMv() : 0;
    uint32_t waitMs;
    Snapshot state;
    {
      StateLock lock;
      // Every decision time is read under the lock, right before use: a time taken earlier can be
      // older than a heartbeat the loop recorded meanwhile, and the age would wrap.
      const uint32_t now = millis();
      if (sampleDue) {
        lastSampleMs = sampledAt;
        smokeMv = reading;
      }
      if (cycleDue) {
        lastCycleMs = now;
        alarmLogic.onSmokeCycle(smokeMv, now);
      }
      alarmLogic.refreshGateway(now);
      // The self-test ends after SELF_TEST_MS, and at once when an alarm starts.
      if (selfTestActive &&
          ((uint32_t)(now - selfTestStartedMs) >= SELF_TEST_MS ||
           alarmLogic.fireStatus() != FireStatus::Normal)) {
        selfTestActive = false;
      }
      state = snapshotLocked();
      // Sleeps until the next sample, the next cycle or the end of the self-test, whichever is first.
      waitMs = std::min(remainingMs(now, lastSampleMs, SAMPLE_INTERVAL_MS),
                        remainingMs(now, lastCycleMs, CYCLE_INTERVAL_MS));
      if (selfTestActive) {
        waitMs = std::min(waitMs, remainingMs(now, selfTestStartedMs, SELF_TEST_MS));
      }
    }
    render(state);
    // A notification from the network loop ends the wait early; otherwise the next deadline does.
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(waitMs));
  }
}

void setup() {
  Serial.begin(SERIAL_BAUD);

  // The alarm work starts first, before anything that can stall: storage, Wi-Fi and the boot log.
  // Without it the board would have no local alarm, so a failure restarts the board.
  // The buzzer is ready before any task can drive it.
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
  loadMqttHost();
  mqtt.setServer(mqttHost, MQTT_PORT);
  mqtt.setCallback(onMqttMessage);
  // Without the buffer the client would write through a null pointer, so MQTT stays off while the
  // safety task, the ring task and the web server keep running.
  mqttEnabled = mqtt.setBufferSize(MQTT_BUFFER_SIZE);
  if (!mqttEnabled) {
    Serial.println("boot: mqtt buffer could not be allocated, mqtt disabled");
  }
  mqtt.setSocketTimeout(MQTT_SOCKET_TIMEOUT_S);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);
  // Bounds the TCP connect that PubSubClient's connect() waits for.
  networkClient.setConnectionTimeout(MQTT_CONNECT_TIMEOUT_MS);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  // The station MAC exists once the station interface is up, and the broker uses it to
  uint8_t mac[6];
  WiFi.macAddress(mac);
  snprintf(clientId, sizeof clientId, "node2-%02x%02x%02x%02x%02x%02x", mac[0], mac[1], mac[2],
           mac[3], mac[4], mac[5]);

  registerRoutes();

  Serial.printf("boot: reset_reason=%s smoke_pin=%d buzzer_pin=%d led_ring_pin=%d "
                "wifi_sleep=%s broker_host=%s built=%s %s\n",
                resetReasonName(esp_reset_reason()), SMOKE_PIN, BUZZER_PIN, LED_RING_PIN,
                WiFi.getSleep() == WIFI_PS_NONE ? "off" : "on", mqttHost, __DATE__, __TIME__);
}

void loop() {
  if (WiFi.status() == WL_CONNECTED && !webStarted) {
    webStarted = true;
    startWeb();
    // Lets the first connection attempt run as soon as Wi-Fi is up.
    lastAttemptMs = millis() - RECONNECT_INTERVAL_MS;
  }
  server.handleClient();
  mqtt.loop();

  // Waits RECONNECT_INTERVAL_MS between attempts, measured from the start of the last one.
  if (mqttEnabled && WiFi.status() == WL_CONNECTED && !mqtt.connected() &&
      (uint32_t)(millis() - lastAttemptMs) >= RECONNECT_INTERVAL_MS) {
    connectMqtt();
  }

  publishStateIfDue();
}
