"""Thread-safe gateway state: dual-node aggregation, fault detection, and replay."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from parsers import Node2State, TasmotaReading


@dataclass
class PendingRpc:
    cmd_id: int | str
    coreiot_rpc_id: Any
    device_name: str
    method: str
    params: Any
    payload: str
    created_at: float
    last_sent_at: float
    retries: int = 0
    is_replay: bool = False


class GatewayState:
    """Holds latest readings, health flags, pending RPCs, and replay memory."""

    def __init__(self, temp_fault_timeout_sec: float = 30.0) -> None:
        self._lock = threading.Lock()
        self._temp_fault_timeout_sec = temp_fault_timeout_sec

        # Node 1 (T01 Tasmota)
        self._temperature: float | None = None
        self._humidity: float | None = None
        self._last_temp_at: float | None = None
        self._temp_fault: bool = False
        self._node1_online: bool = False

        # Node 2 (T07 YoloUNO)
        self._node2_state: Node2State | None = None
        self._last_node2_at: float | None = None
        self._node2_online: bool = False

        # Cloud session & replay memory
        self._coreiot_connected: bool = False
        self._last_set_alarm: tuple[bool, bool] | None = None
        self._alarm_muted: bool = False

        # Pending RPC commands waiting for lab/node2/ack
        self._next_cmd_seq: int = 1
        self._pending_rpcs: dict[str, PendingRpc] = {}

    def next_cmd_id(self) -> int:
        with self._lock:
            seq = self._next_cmd_seq
            self._next_cmd_seq += 1
            return seq

    def set_coreiot_connected(self, connected: bool) -> None:
        with self._lock:
            self._coreiot_connected = connected

    def is_coreiot_connected(self) -> bool:
        with self._lock:
            return self._coreiot_connected

    def set_node1_lwt(self, payload: str) -> None:
        with self._lock:
            self._node1_online = payload.strip().lower() == "online"

    def update_node1_reading(self, reading: TasmotaReading, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            self._temperature = reading.temperature
            self._humidity = reading.humidity
            self._last_temp_at = ts
            self._temp_fault = False
            self._node1_online = True

    def evaluate_temp_fault(self, now: float | None = None) -> tuple[bool, bool]:
        """Return (is_fault, changed) without repeating or zero-filling stale values."""
        ts = time.monotonic() if now is None else now
        with self._lock:
            if self._last_temp_at is None:
                return self._temp_fault, False
            is_fault = (ts - self._last_temp_at) > self._temp_fault_timeout_sec
            changed = is_fault != self._temp_fault
            self._temp_fault = is_fault
            return is_fault, changed

    def update_node2_status(self, payload: str) -> bool:
        """Update Node 2 LWT status; return True if node2 just transitioned to online."""
        is_online = payload.strip().lower() == "online"
        with self._lock:
            was_online = self._node2_online
            self._node2_online = is_online
            return is_online and not was_online

    def update_node2_state(self, state: Node2State, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            self._node2_state = state
            self._last_node2_at = ts
            self._node2_online = True

    def record_forwarded_command(self, method: str, params: Any) -> None:
        """Track the latest cloud alarm state for replay after Node 2 reboot."""
        with self._lock:
            if method == "setAlarm" and isinstance(params, dict):
                b = bool(params["buzzerStatus"])
                l = bool(params["ledStatus"])
                self._last_set_alarm = (b, l)
                self._alarm_muted = False
            elif method == "setBuzzer" and isinstance(params, bool):
                if params is False and self._last_set_alarm is not None and any(self._last_set_alarm):
                    self._alarm_muted = True
                elif params is True:
                    self._alarm_muted = False

    def get_replay_commands(self) -> list[tuple[str, Any]]:
        """Return commands to replay when Node 2 comes online after a reset."""
        with self._lock:
            if self._last_set_alarm is None:
                return []
            buzzer, led = self._last_set_alarm
            cmds: list[tuple[str, Any]] = [
                ("setAlarm", {"buzzerStatus": buzzer, "ledStatus": led})
            ]
            if self._alarm_muted and (buzzer or led):
                cmds.append(("setBuzzer", False))
            return cmds

    def get_aggregated_sensor_telemetry(self, now: float | None = None) -> dict[str, float] | None:
        """Return {temperature, smoke} only when both values are fresh and valid."""
        ts = time.monotonic() if now is None else now
        with self._lock:
            if self._temperature is None or self._last_temp_at is None:
                return None
            if (ts - self._last_temp_at) > self._temp_fault_timeout_sec:
                return None
            if self._node2_state is None or self._node2_state.smoke is None:
                return None
            payload: dict[str, float] = {
                "temperature": self._temperature,
                "smoke": self._node2_state.smoke,
            }
            if self._humidity is not None:
                payload["humidity"] = self._humidity
            return payload

    def add_pending_rpc(self, pending: PendingRpc) -> None:
        with self._lock:
            self._pending_rpcs[str(pending.cmd_id)] = pending

    def pop_pending_rpc(self, cmd_id: Any) -> PendingRpc | None:
        if cmd_id is None:
            return None
        with self._lock:
            return self._pending_rpcs.pop(str(cmd_id), None)

    def get_timed_out_rpcs(self, timeout_sec: float, now: float | None = None) -> list[PendingRpc]:
        ts = time.monotonic() if now is None else now
        with self._lock:
            return [
                rpc
                for rpc in self._pending_rpcs.values()
                if (ts - rpc.last_sent_at) >= timeout_sec
            ]

    def snapshot(self, now: float | None = None) -> dict[str, Any]:
        """Thread-safe snapshot for T10 Local UI, Mobile App, and diagnostics."""
        ts = time.monotonic() if now is None else now
        with self._lock:
            temp_age = None if self._last_temp_at is None else round(ts - self._last_temp_at, 1)
            n2_age = None if self._last_node2_at is None else round(ts - self._last_node2_at, 1)
            n2 = self._node2_state
            return {
                "coreiotConnected": self._coreiot_connected,
                "node1": {
                    "online": self._node1_online,
                    "temperature": None if self._temp_fault else self._temperature,
                    "humidity": None if self._temp_fault else self._humidity,
                    "sensorFault": self._temp_fault,
                    "lastSeenAgoSec": temp_age,
                },
                "node2": {
                    "online": self._node2_online,
                    "smoke": n2.smoke if n2 else None,
                    "rawSmoke": n2.raw_smoke if n2 else None,
                    "buzzerStatus": n2.buzzer_status if n2 else False,
                    "ledStatus": n2.led_status if n2 else False,
                    "fireStatus": n2.fire_status if n2 else "UNKNOWN",
                    "muted": n2.muted if n2 else False,
                    "gatewayOnline": n2.gateway_online if n2 else False,
                    "lastSeenAgoSec": n2_age,
                },
            }
