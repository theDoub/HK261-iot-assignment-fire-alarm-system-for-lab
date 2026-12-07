# Original simulation evidence — 8 December 2026

Based on the user-provided dashboard screenshots and terminal logs, not on a new live test.

| Item | Observed evidence | Assessment |
|---|---|---|
| Sensor telemetry and history | 28/100, 45/150, 46/200, 47/500 displayed or sent | Telemetry path demonstrated |
| Warning | Dashboard showed WARNING at 47/500 during an earlier test | Warning demonstrated; individual final-run warning counts not separately recorded |
| Activation | setAlarm with true/true; telemetry true/true; RPC response success true | Simulator pass |
| Remote mute | setBuzzer false; telemetry false/true; response success true | Simulator pass |
| Recovery | setAlarm with false/false; telemetry false/false; response success true | Simulator pass |
| Alarm history | Critical alarm shown Active earlier and Cleared Unacknowledged after recovery | Alarm lifecycle demonstrated |

The final PowerShell sequence ended with TEST SEQUENCE COMPLETED. This is evidence of sequence completion, not automatic assertion of every expected result. Screenshots are cropped to remove account headers and browser chrome.
