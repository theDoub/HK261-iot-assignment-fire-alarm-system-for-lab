# Tasmota build kit with the AHT2x driver

Read `dispatch/00-common-rules.md` first.

**Model:** DeepSeek V4.1 Flash 1017, effort medium. **Depends on:** nothing.

## Requirements

Phase 2: "Key Insights", "Files to Create / Modify", and steps 1, 2 and 7 in `phase-02-t01-tasmota-temperature-node.md`. Use Context7 (`/websites/tasmota_github_io`, topics "Compile your build", "AHT2x", "Commands") to confirm syntax.

## You own

- `hw/tasmota/user_config_override.h`
- `hw/tasmota/platformio_override.ini`
- `hw/tasmota/build.sh` (executable)
- `hw/tasmota/setup-commands.txt`

## Deliverable

1. `user_config_override.h`: include guard, a `#warning` banner, `#ifndef USE_AHT2x` / `#define USE_AHT2x`, and `CODE_IMAGE_STR "firealarm"`. No Wi-Fi or MQTT settings.
2. `platformio_override.ini`: `default_envs = tasmota32s3`.
3. `build.sh` (`set -euo pipefail`):
   - Pin a Tasmota release tag and its commit SHA in two variables. Take the latest stable tag from `git ls-remote --tags https://github.com/arendst/Tasmota`; for an annotated tag, use the `^{}` peeled commit.
   - Clone with `--depth 1 --branch <tag>` into `${TASMOTA_SRC:-$HOME/.cache/firealarm-tasmota}`, never inside the repo. Reuse an existing clone only if its `git rev-parse HEAD` equals the pinned SHA. Refuse to build on a mismatch, and print how to delete the cache.
   - Copy the two override files into the clone's `tasmota/` and root.
   - Run `pio run -e tasmota32s3`, finding `pio` on `PATH` or at `~/.platformio/penv/bin/pio`.
   - Copy `build_output/firmware/tasmota32s3.factory.bin` (adjust to the real path) into `hw/tasmota/dist/`, and print its path and SHA-256.
4. `setup-commands.txt`: the console commands from Phase 2 steps 4 (serial Wi-Fi provisioning with `<SSID>` and `<PASSWORD>` placeholders), 5, 6 and 7. Use `<LAPTOP_IP>`, `<SDA_GPIO>` and `<SCL_GPIO>` placeholders, add a note to confirm component IDs with `GPIOs`, and add one comment line per command.

## Done when

- `bash -n hw/tasmota/build.sh` passes; `shellcheck` is clean if installed.
- `hw/tasmota/build.sh` runs to completion and produces `hw/tasmota/dist/tasmota32s3.factory.bin`. The build log shows the override `#warning`. The first run downloads a large toolchain, so let it run.
- If the build cannot finish in this environment, report `DONE_WITH_CONCERNS` with the failing step and log excerpt. Do not change the approach.
