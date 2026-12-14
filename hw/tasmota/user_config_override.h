/*
 * Custom compile-time settings for the lab temperature node firmware.
 *
 * Tasmota includes this file at the end of tasmota/my_user_config.h, so every
 * define here overrides the stock value. Wi-Fi and MQTT settings are not set
 * here: they are entered on the device with console commands.
 */
#ifndef FIREALARM_USER_CONFIG_OVERRIDE_H
#define FIREALARM_USER_CONFIG_OVERRIDE_H

#define USE_FIREALARM_NODE

#warning **** firealarm build: AHT2x driver enabled, image string "firealarm" ****

// AHT20/AM2301B temperature and humidity sensor at I2C address 0x38.
// The driver is not part of precompiled binaries, so it must be compiled in.
#ifndef USE_AHT2x
#define USE_AHT2x
#endif

// Shown in the web UI and in MQTT status, so the running image is identifiable.
#undef CODE_IMAGE_STR
#define CODE_IMAGE_STR  "firealarm"

#endif  // FIREALARM_USER_CONFIG_OVERRIDE_H
