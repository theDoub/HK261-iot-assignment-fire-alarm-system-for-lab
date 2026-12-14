#pragma once

// Template for the receiver's local configuration. Copy this file to secrets.h in the same
// directory and fill in every field from the operator's bench record. secrets.h is gitignored, so
// real keys never reach the repository. The placeholder values below only name the fields: the radio
// refuses to start on them and there is no plaintext or broadcast fallback.

// Sender station MAC address, exactly six bytes.
#define RX_PEER_MAC {0x00, 0x00, 0x00, 0x00, 0x00, 0x00}

// 16-byte primary master key, the same value on both endpoints.
#define RX_PMK {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}

// 16-byte local master key for this pair, different from the PMK and the same value on both endpoints.
#define RX_LMK {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}

// Fixed 2.4 GHz demo AP channel (1-13). Both boards listen here until the receiver associates, then
// both follow the AP's associated channel.
#define RX_FALLBACK_CHANNEL 6

// Demo AP the receiver associates with to learn the current channel. An empty name keeps the radio
// on RX_FALLBACK_CHANNEL, which is the AP-off case.
#define RX_WIFI_SSID ""
#define RX_WIFI_PASS ""
