# Rules for every dispatched worker

Read this file first, then your work-package spec.

## Context

- Repository root: the root of this checkout. Timezone: Asia/Bangkok. Write code comments and docs in English.
- Plan index: `plans/261210-1834-t01-t07-sensor-and-actuator-nodes/plan.md`. Your spec names the phase sections that hold the detailed requirements; read them in full.
- Toolchain: PlatformIO Core at `~/.platformio/penv/bin/pio`, which is not on `PATH`; call it by its full path. Platform `espressif32` 9.0.0 with Arduino-ESP32 core 4.x is installed.
- For any library or tool API you are unsure of (Arduino-ESP32, PubSubClient, ArduinoJson 7, Adafruit NeoPixel, Tasmota, PlatformIO), look it up with Context7 before writing code.

## Constraints

- Edit only the files your spec lists under **You own**. You may read anything. If you need a change in a file you do not own, ask the coordinator and do not edit it.
- Other workers edit other files in this same checkout at the same time. Never revert, reformat or delete files you do not own.
- Do not commit, push, create branches, or open pull requests. The coordinator reviews and commits.
- Never write real Wi-Fi passwords, tokens or IP addresses into tracked files. For a local firmware build you may copy `hw/firmware/include/secrets.example.h` to `hw/firmware/include/secrets.h`; that file is gitignored, and placeholder values are enough.
- No hardware is attached. Do not try to flash, open serial monitors, or start long-running servers. If you start a process, stop it before you finish.
- Do not put plan, phase or work-package identifiers in code, comments, file names or test names. Describe the behaviour instead.
- If PlatformIO reports a package-manager lock or a download race (another worker may be installing packages), wait about 30 s and rerun once.
- Deliver real behaviour. No mocks or fake data in production code; test doubles are fine inside `test/`.

## Finish

End with this block, and include the exact verification commands you ran and their results:

```text
Status: DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT
Summary: one or two sentences
Files changed: list
Verification: commands and results
Concerns/Blockers: optional
```
