"""Thread-safe gateway readings, alarm intent, health, and local acknowledgement."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from config import GatewayConfig
from desired_state import DesiredAlarm
from parsers import Node2State, TasmotaReading


class GatewayState:
    def __init__(self, config: GatewayConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._config = config
        self._started_at = clock()
        self._reading: TasmotaReading | None = None
        self._last_temp_at: float | None = None
        self._new_temp = False
        self._temp_fault = False
        self._node1_online = False
        self._node2_state: Node2State | None = None
        self._last_node2_at: float | None = None
        self._new_smoke = False
        self._node2_online: bool | None = None
        self._coreiot_connected = False
        self._last_cloud_activity: float | None = None
        self._desired = DesiredAlarm.load(config.state_file)
        self._ack_at: float | None = None

    def set_coreiot_connected(self, connected: bool) -> None:
        with self._lock:
            self._coreiot_connected = connected
            self._last_cloud_activity = self._clock() if connected else None

    def is_coreiot_connected(self) -> bool:
        with self._lock:
            return self._coreiot_connected

    def mark_cloud_activity(self) -> None:
        with self._lock:
            self._last_cloud_activity = self._clock()

    def cloud_is_alive(self, now: float) -> bool:
        with self._lock:
            return (self._coreiot_connected and self._last_cloud_activity is not None
                    and now - self._last_cloud_activity <= self._config.cloud_alive_window_sec)

    def set_node1_online(self, online: bool) -> None:
        with self._lock:
            self._node1_online = online

    def update_node1_reading(self, reading: TasmotaReading) -> None:
        with self._lock:
            self._reading = reading
            self._last_temp_at = self._clock()
            self._new_temp = True
            self._node1_online = True

    def evaluate_temp_fault(self, now: float) -> tuple[bool, bool]:
        with self._lock:
            last_temp = self._started_at if self._last_temp_at is None else self._last_temp_at
            is_fault = now - last_temp >= self._config.temp_fault_timeout_sec
            changed = is_fault != self._temp_fault
            self._temp_fault = is_fault
            return is_fault, changed

    def update_node2_status(self, online: bool) -> bool:
        with self._lock:
            was_online = self._node2_online
            self._node2_online = online
            if not online:
                self._new_smoke = False
            return online and not was_online

    def update_node2_state(self, state: Node2State) -> None:
        with self._lock:
            self._node2_state = state
            self._last_node2_at = self._clock()
            if self._node2_online is None:
                self._node2_online = True
            self._new_smoke = True
            if state.fire_status == "FIRE_ALARM" and state.muted and self._desired.active:
                self._set_desired(DesiredAlarm(self._desired.alarm, muted=True))
            self._clear_ack_if_inactive()

    def update_desired(self, method: str, params: Any) -> None:
        """Apply a validated cloud command or local mute, even if the board is unreachable."""
        with self._lock:
            if method == "setAlarm":
                self._set_desired(DesiredAlarm((params["buzzerStatus"], params["ledStatus"])))
            elif params:
                led = self._desired.alarm[1] if self._desired.alarm is not None else False
                self._set_desired(DesiredAlarm((True, led)))
            elif self._desired.active:
                self._set_desired(DesiredAlarm(self._desired.alarm, muted=True))
            self._clear_ack_if_inactive()

    def _set_desired(self, desired: DesiredAlarm) -> None:
        if desired != self._desired:
            self._desired = desired
            desired.save(self._config.state_file)

    def desired_mismatch(self, now: float) -> DesiredAlarm | None:
        with self._lock:
            n2, desired = self._node2_state, self._desired
            if (desired.alarm is None or not self._node2_online or n2 is None
                    or not self._node2_is_fresh(now) or n2.fire_status == "LOCAL_ALARM"):
                return None
            buzzer, led = desired.alarm
            if (n2.buzzer_status, n2.led_status, n2.muted) != (buzzer and not desired.muted, led, desired.muted):
                return desired
            return None

    def _node2_is_fresh(self, now: float) -> bool:
        return self._last_node2_at is not None and now - self._last_node2_at <= self._config.node2_state_stale_sec

    def take_sensor_telemetry(self, now: float) -> dict[str, float]:
        """Consume new samples once, omitting stale, offline, and invalid channels."""
        with self._lock:
            values: dict[str, float] = {}
            if (self._new_temp and self._reading is not None and self._last_temp_at is not None
                    and now - self._last_temp_at < self._config.temp_fault_timeout_sec):
                values["temperature"] = self._reading.temperature
                if self._reading.humidity is not None:
                    values["humidity"] = self._reading.humidity
            if self._new_smoke and self._node2_online and self._node2_is_fresh(now):
                smoke = self._node2_state.smoke if self._node2_state is not None else None
                if smoke is not None:
                    values["smoke"] = smoke
            self._new_temp = self._new_smoke = False
            return values

    def _alarm_active(self) -> bool:
        return self._desired.active or (self._node2_state is not None and self._node2_state.fire_status != "NORMAL")

    def _clear_ack_if_inactive(self) -> None:
        if not self._alarm_active():
            self._ack_at = None

    def acknowledge(self) -> dict[str, Any]:
        with self._lock:
            now = self._clock()
            if self._alarm_active() and self._ack_at is None:
                self._ack_at = now
            return self._ack_snapshot(now)

    def _ack_snapshot(self, now: float) -> dict[str, Any]:
        return {"acknowledged": self._ack_at is not None, "ackAgoSec": _age(now, self._ack_at)}

    def health_attributes(self) -> tuple[dict[str, bool], dict[str, bool]]:
        with self._lock:
            return (
                {"tempSensorFault": self._temp_fault, "node1Online": self._node1_online},
                {"node2Online": bool(self._node2_online)},
            )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = self._clock()
            reading, n2 = self._reading, self._node2_state
            return {
                "coreiotConnected": self._coreiot_connected,
                **self._ack_snapshot(now),
                "node1": {
                    "online": self._node1_online,
                    "temperature": reading.temperature if reading and not self._temp_fault else None,
                    "humidity": reading.humidity if reading and not self._temp_fault else None,
                    "sensorFault": self._temp_fault,
                    "lastSeenAgoSec": _age(now, self._last_temp_at),
                },
                "node2": {
                    "online": bool(self._node2_online),
                    "smoke": n2.smoke if n2 else None,
                    "rawSmoke": n2.raw_smoke if n2 else None,
                    "buzzerStatus": n2.buzzer_status if n2 else False,
                    "ledStatus": n2.led_status if n2 else False,
                    "fireStatus": n2.fire_status if n2 else "UNKNOWN",
                    "muted": n2.muted if n2 else False,
                    "gatewayOnline": n2.gateway_online if n2 else False,
                    "lastSeenAgoSec": _age(now, self._last_node2_at),
                },
            }


def _age(now: float, last_seen: float | None) -> float | None:
    return None if last_seen is None else round(now - last_seen, 1)
