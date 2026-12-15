#pragma once

#include <frame_v1.h>

class PubSubClient;

constexpr char TOPIC_PAIR_CONFIG[] = "lab/pair/v1/node2/config";

// Setup and Arduino loop own Wi-Fi association and ESP-NOW registration.
void peerBegin(uint8_t mac[6]);
void peerPoll();

// The single production MQTT task owns enrollment and the authenticated broker session.
void pairConnected(PubSubClient& mqtt);
void pairPoll(PubSubClient& mqtt);
void pairConfig(uint8_t* payload, size_t len);

// Hooks into the production safety state, called without performing network or flash I/O there.
void onPairInstalled(uint32_t generation);
void onPeerFrame(const rx::Frame& frame, uint32_t generation, uint32_t arrivalMs);
