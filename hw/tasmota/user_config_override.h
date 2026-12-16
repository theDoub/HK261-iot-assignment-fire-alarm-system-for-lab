/*
 * Custom compile-time settings for the lab temperature node firmware.
 *
 * Tasmota includes this file at the end of tasmota/my_user_config.h, so every
 * define here overrides the stock value. Enter Wi-Fi credentials, MQTT login and
 * broker IPv4 on the device. The kit fixes the transport and port.
 */
#ifndef FIREALARM_USER_CONFIG_OVERRIDE_H
#define FIREALARM_USER_CONFIG_OVERRIDE_H

// Keep the S3 board and partition layout, not the general-purpose ESP32
// bundle. That bundle would re-enable Matter and dozens of drivers later.
#undef FIRMWARE_TASMOTA32
#undef USE_AUTOCONF
#undef USE_EXTENSION_MANAGER
#undef USE_BERRY

// Base-image sensors and peripherals not fitted to Node 1. ADE7953 shares
// the AHT20 address (0x38); die temperature is not an ambient reading.
#undef USE_ADE7953
#undef USE_ENERGY_SENSOR
#undef USE_ESP32_SENSORS
#undef USE_DHT
#undef USE_DS18x20
#undef USE_COUNTER
#undef USE_IR_REMOTE
#undef USE_SERIAL_BRIDGE
#undef USE_SONOFF_SC
#undef USE_SONOFF_RF
#undef USE_RF_FLASH
#undef USE_SONOFF_IFAN
#undef USE_BUZZER
#undef USE_SHUTTER

// These integrations and dimmers otherwise pull lighting back in.
#undef USE_EMULATION_HUE
#undef USE_EMULATION_WEMO
#undef USE_TUYA_MCU
#undef USE_ARILUX_RF
#undef USE_PWM_DIMMER
#undef USE_PWM_DIMMER_REMOTE
#undef USE_AC_ZERO_CROSS_DIMMER
#undef USE_ARMTRONIX_DIMMERS
#undef USE_PS_16_DZ
#undef USE_EXS_DIMMER
#undef USE_SONOFF_D1
#undef USE_SHELLY_DIMMER
#undef USE_DEVICE_GROUPS
#undef USE_NETWORK_LIGHT_SCHEMES
#undef USE_WS2812
#undef USE_LIGHT
#undef USE_DOMOTICZ
#undef USE_TASMOTA_DISCOVERY

#define USE_FIREALARM_NODE
#ifndef FIRE_ADC_GPIO
#error "Build with FIRE_ADC_GPIO set to the verified ADC1 pin"
#endif
#undef USE_ADC  // Firealarm owns ADC1 exclusively.
#ifndef USE_MQTT_TLS
#define USE_MQTT_TLS
#endif
#undef MQTT_PORT
#define MQTT_PORT 8883

#warning **** firealarm build: AHT2x driver enabled, image string "firealarm" ****

// AHT20/AM2301B temperature and humidity sensor at I2C address 0x38.
// The driver is not part of precompiled binaries, so it must be compiled in.
#ifndef USE_AHT2x
#define USE_AHT2x
#endif

// Node 1 I2C bus for the AM2301B: GPIO11 = I2C SDA, GPIO12 = I2C SCL.
// Tasmota runs USER_BACKLOG only when it creates default settings: the first
// boot after an erased flash, or Reset 1/2. A wiped board therefore gets the
// pins back without the console, and settings that already hold a pin map are
// never overwritten. 640 and 608 are this pinned Tasmota tag's component IDs
// for "I2C SDA" and "I2C SCL" (bus 1), as listed by the GPIOs command. Each
// Gpio command restarts the board once.
#undef USER_BACKLOG
#define USER_BACKLOG "Gpio11 640; Gpio12 608"

// Shown in the web UI and in MQTT status, so the running image is identifiable.
#undef CODE_IMAGE_STR
#define CODE_IMAGE_STR  "firealarm"

#endif  // FIREALARM_USER_CONFIG_OVERRIDE_H
