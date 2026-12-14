#pragma once

// Compile-time settings for the sensor node. Header-only and Arduino-free so native tests can include it.

// GPIO for the SEN0570 smoke sensor analog output (ADC1, 11 dB attenuation); confirm against hw/hardware_docs/pin_mapping.
constexpr int SMOKE_PIN = 1;
// GPIO driving the MKE-M03 buzzer; confirm against hw/hardware_docs/pin_mapping.
constexpr int BUZZER_PIN = 5;
// GPIO driving the WS2812 ring data line; confirm against hw/hardware_docs/pin_mapping.
constexpr int LED_RING_PIN = 7;

// Number of pixels on the WS2812 ring.
constexpr int NUM_LEDS = 12;
// Buzzer drive polarity: 1 for active-high modules, 0 for active-low ones.
constexpr int BUZZER_ACTIVE_HIGH = 1;
// Ring master brightness, 0-255, capped to keep current draw and heat down.
constexpr int LED_BRIGHTNESS = 40;
// ADC readings averaged per smoke sample.
constexpr int SMOKE_SAMPLES = 10;

// Smoke level treated as an alarm by the local fallback, in millivolts (provisional until hardware calibration).
constexpr unsigned long LOCAL_SMOKE_THRESHOLD_MV = 400;

// Wake-up period of the safety task and the delay between smoke samples, in milliseconds.
constexpr unsigned long SAMPLE_INTERVAL_MS = 1000;
// Delay between alarm decisions and periodic state publishes, in milliseconds. Gateway liveness is
// re-evaluated on every wake of the safety task, so at least once per SAMPLE_INTERVAL_MS.
constexpr unsigned long CYCLE_INTERVAL_MS = 5000;
// Priority of the safety task, which samples the smoke sensor, runs the alarm cycle and drives the
// buzzer. Every network task runs at priority 1.
constexpr int SAFETY_TASK_PRIORITY = 2;
// Stack of the safety task in bytes. The ADC reads keep their buffers off the stack.
constexpr int SAFETY_TASK_STACK_BYTES = 4096;
// Core the safety and ring tasks run on: the one the Arduino loop task runs on. Sharing the core
// lets the safety task take over as soon as a network task notifies it.
constexpr int SAFETY_TASK_CORE = 1;
// Priority of the MQTT task, which connects, loops and publishes. It runs on the other core and
// shares it with the web task, which runs at priority 1. The CONNACK wait and the packet writes of
// a dead broker can stall it for a few seconds; the web page keeps answering meanwhile, and the
// safety task samples and alarms unchanged.
constexpr int MQTT_TASK_PRIORITY = 1;
// Stack of the MQTT task in bytes. It resolves the broker host and formats packets.
constexpr int MQTT_TASK_STACK_BYTES = 8192;
// Core of the MQTT task: not the loop task's, so a stalled socket never delays the web server's polls.
constexpr int MQTT_TASK_CORE = 0;
// Stack of the web task in bytes. It parses one request and serialises one response at a time.
constexpr int WEB_TASK_STACK_BYTES = 8192;
// Core of the web task: the loop task's, so the two network tasks never starve each other.
constexpr int WEB_TASK_CORE = 1;
// Longest sleep between two web-server polls and between two MQTT loop passes, in milliseconds. A
// mute notification wakes the MQTT task sooner; polling keeps both off the CPU.
constexpr unsigned long NETWORK_POLL_INTERVAL_MS = 10;
// Priority of the ring task, which writes the ring. It is below the safety task, so a stalled ring
// write cannot delay an alarm.
constexpr int RING_TASK_PRIORITY = 1;
// Stack of the ring task in bytes. The ring driver keeps its waveform data on the heap.
constexpr int RING_TASK_STACK_BYTES = 2048;
constexpr int RING_TASK_CORE = 1;
// No heartbeat for this long means the gateway is offline, in milliseconds.
constexpr unsigned long GATEWAY_STALE_MS = 15000;
// Delay between MQTT reconnect attempts, in milliseconds.
constexpr unsigned long RECONNECT_INTERVAL_MS = 5000;
// TCP connect timeout used by the MQTT network client, in milliseconds. It also bounds every socket
// read and write, because the TLS client derives both from this one timeout.
constexpr unsigned long MQTT_CONNECT_TIMEOUT_MS = 1000;
// TLS handshake limit, in seconds. A local broker completes RSA-2048 ECDHE in well under a second;
// the bound only stops a half-open or hostile peer from parking the MQTT task. The safety task never
// waits for it.
constexpr unsigned long MQTT_TLS_HANDSHAKE_TIMEOUT_S = 10;
// Earliest wall-clock time treated as trusted before the first TLS attempt: 2024-01-01T00:00:00Z.
// Before SNTP, time() reads 1970 and no certificate could be current.
constexpr long long MQTT_TRUSTED_TIME_MIN_EPOCH = 1704067200;
// SNTP servers used to obtain that trusted time. They are queried in the background after Wi-Fi
// associates. A hotspot without internet needs a local NTP server: define MQTT_NTP_SERVER_1/2 in
// secrets.h (which must be included before this header) or change the defaults here.
#ifndef MQTT_NTP_SERVER_1
#define MQTT_NTP_SERVER_1 "pool.ntp.org"
#endif
#ifndef MQTT_NTP_SERVER_2
#define MQTT_NTP_SERVER_2 "time.google.com"
#endif

// PubSubClient socket timeout, in seconds. It bounds the CONNACK wait and every packet write and
// read, including the keep-alive ping's reply, so a packet keeps flowing from a sleeping laptop.
constexpr unsigned int MQTT_SOCKET_TIMEOUT_S = 1;
// PubSubClient keep-alive interval, in seconds. Above the gateway's 5 s heartbeat and telemetry.
constexpr unsigned int MQTT_KEEPALIVE_S = 5;
// Delay before retrying a state publish the broker refused, in milliseconds, so a half-open socket
// is not spun on every pass. A successful publish or a reconnect resets it.
constexpr unsigned long MQTT_PUBLISH_RETRY_MS = 250;

// Consecutive high or normal cycles needed to set or clear the local alarm.
constexpr int REQUIRED_CYCLES = 3;
// MQTT packet buffer size in bytes. The client ignores an inbound packet whose header and body do not
// both fit. A QoS 1 command on lab/actuator/cmd carries 23 bytes around its payload: 1 fixed header
// byte, 2 remaining-length bytes (the packet is at least 128 bytes long), 2 topic-length bytes, the
// 16-character topic and 2 packet-id bytes. So 511 + 23 = 534 carries every payload under 512 bytes,
// where 512 left room for 489 bytes only.
constexpr int MQTT_BUFFER_SIZE = 534;
// Longest command payload accepted on lab/actuator/cmd, in bytes. The contract keeps payloads
// under 512 bytes; a longer one is dropped without an ack.
constexpr int MAX_COMMAND_PAYLOAD = 511;
// Longest command id echoed back in an ack; longer ids are rejected.
constexpr int MAX_ID_LENGTH = 32;

// Published state and commands, acked commands, presence, and gateway liveness.
constexpr char TOPIC_STATE[] = "lab/node2/state";
constexpr char TOPIC_COMMAND[] = "lab/actuator/cmd";
constexpr char TOPIC_ACK[] = "lab/node2/ack";
constexpr char TOPIC_STATUS[] = "lab/node2/status";
constexpr char TOPIC_GATEWAY_HEARTBEAT[] = "lab/gateway/heartbeat";
