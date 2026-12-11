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
// buzzer. The Arduino loop task, which serves the web page and MQTT, runs at priority 1.
constexpr int SAFETY_TASK_PRIORITY = 2;
// Stack of the safety task in bytes. The ADC reads keep their buffers off the stack.
constexpr int SAFETY_TASK_STACK_BYTES = 4096;
// Core the safety task and the ring task run on: the one the Arduino loop task runs on. Sharing
// the core lets the safety task take over as soon as the loop task notifies it.
constexpr int SAFETY_TASK_CORE = 1;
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
// TCP connect timeout used by the MQTT network client, in milliseconds.
constexpr unsigned long MQTT_CONNECT_TIMEOUT_MS = 1000;

// PubSubClient socket timeout, in seconds.
constexpr unsigned int MQTT_SOCKET_TIMEOUT_S = 1;
// PubSubClient keep-alive interval, in seconds.
constexpr unsigned int MQTT_KEEPALIVE_S = 5;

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
