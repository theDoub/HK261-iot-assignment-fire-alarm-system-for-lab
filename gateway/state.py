"""Thread-safe gateway readings, alarm intent, health, and local acknowledgement."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from config import GatewayConfig
from desired_state import DesiredAlarm
from parsers import Node2State, TasmotaReading, is_valid_revision


SMOKE_STALE_SEC = 15  # Three missed five-second publications, independent of actuator status.


def _newer(value: int, previous: int) -> bool:
    return 0 < (value - previous) % 2**32 < 2**31


class GatewayState:
    def __init__(self, config: GatewayConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._config = config
        self._started_at = clock()
        self._boot: str | None = None
        self._retired_boots: set[str] = set()
        self._seq = 0
        self._last_node1_at: float | None = None
        self._reading: TasmotaReading | None = None
        self._aht: TasmotaReading | None = None
        self._aht_ms: int | None = None
        self._last_temp_at: float | None = None
        self._new_temp = False
        self._temp_fault = False
        self._node1_online = False
        self._node1_ip: str | None = None
        self._node1_ip_at = 0.0
        self._node2_ip: str | None = None
        self._node2_state: Node2State | None = None
        self._last_node2_at: float | None = None
        self._new_smoke = False
        self._node2_online: bool | None = None
        self._coreiot_connected = False
        self._local_mqtt_connected = False
        self._last_cloud_activity: float | None = None
        self._desired = DesiredAlarm.load(config.state_file)
        self._ack_at: float | None = None

    def set_coreiot_connected(self, connected: bool) -> None:
        with self._lock:
            self._coreiot_connected = connected
            self._last_cloud_activity = self._clock() if connected else None

    def set_local_mqtt_connected(self, connected: bool) -> None:
        with self._lock:
            self._local_mqtt_connected = connected

    def is_local_mqtt_connected(self) -> bool:
        with self._lock:
            return self._local_mqtt_connected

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
            if not online:
                self._node1_ip = None
                # Keep the identifiers so reconnect cannot replay pre-outage samples.
                self._reading = self._aht = None
                self._new_temp = self._new_smoke = False

    def update_node1_ip(self, ip: str | None) -> None:
        # STATE reports network status, not a new sensor sample.
        with self._lock:
            self._node1_ip = ip
            self._node1_ip_at = self._clock()

    def update_node1_reading(self, reading: TasmotaReading) -> None:
        with self._lock:
            if reading.boot == self._boot:
                if not _newer(reading.seq, self._seq):
                    return
            else:
                if reading.boot in self._retired_boots:
                    return
                if self._boot is not None:
                    self._retired_boots.add(self._boot)
                self._boot = reading.boot
                self._aht_ms = None

            now = self._clock()
            self._seq = reading.seq
            self._node1_online = True
            self._last_node1_at = now
            self._reading = reading
            self._new_smoke = reading.smoke is not None or reading.smoke_fault == "saturated"
            stamp = reading.aht_ms
            if stamp is None:
                self._aht = None
                self._new_temp = False
            elif self._aht_ms is None or _newer(stamp, self._aht_ms):
                self._aht_ms = stamp
                self._aht = reading
                # Only compare sender times with each other, including across millis() wrap.
                self._last_temp_at = now - ((reading.ms - stamp) % 2**32) / 1000
                self._new_temp = True

    def _fresh_aht(self, now: float) -> TasmotaReading | None:
        if self._last_temp_at is None or now - self._last_temp_at >= min(30, self._config.temp_fault_timeout_sec):
            return None
        return self._aht

    def _fresh_snapshot(self, now: float) -> TasmotaReading | None:
        if self._last_node1_at is None or now - self._last_node1_at > SMOKE_STALE_SEC:
            return None
        return self._reading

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
                self._node2_ip = None
            return online and not was_online

    def update_node2_state(self, state: Node2State) -> None:
        with self._lock:
            self._node2_state = state
            self._node2_ip = state.ip
            self._last_node2_at = self._clock()
            if self._node2_online is None:
                self._node2_online = True
            if (state.fire_status == "FIRE_ALARM" and state.muted and self._desired.active
                    and not self._desired.muted):
                # A mute made on the board survives a gateway restart like a cloud/gateway mute.
                self._set_desired(self._desired.save(self._config.state_file, muted=True))
            self._clear_ack_if_inactive()

    def is_stale_revision(self, revision: Any) -> bool:
        """True when a valid cloud revision was already superseded. Command handling is serialized."""
        return is_valid_revision(revision) and revision < self._desired.revision

    def is_repeat_revision(self, revision: Any) -> bool:
        """True when the cloud resent the revision already applied. Command handling is serialized."""
        return is_valid_revision(revision) and revision == self._desired.revision

    def apply_cloud_command(self, method: str, params: Any, revision: Any = None) -> bool:
        """Record a validated cloud command and report whether the desired outputs changed.

        A revision at or below the stored one is a cloud repeat: the mute latch from the original
        command is kept, so a resend cannot undo a local mute or a delivered clear.
        """
        with self._lock:
            before = (self._desired.alarm, self._desired.muted)
            if method != "setAlarm":
                self._apply_local_desired(params)
                self._clear_ack_if_inactive()
                return before != (self._desired.alarm, self._desired.muted)

            newer = is_valid_revision(revision)
            if newer and revision < self._desired.revision:
                return False
            repeat = newer and revision == self._desired.revision
            target = DesiredAlarm(
                (bool(params["buzzerStatus"]), bool(params["ledStatus"])),
                self._desired.muted if repeat else bool(params.get("muted", False)),
                revision if newer else self._desired.revision,
                self._desired.dismissed_revision,
            )
            if target != self._desired:
                self._set_desired(self._desired.save(
                    self._config.state_file, alarm=target.alarm, muted=target.muted, revision=target.revision,
                ))
            self._clear_ack_if_inactive()
            return before != (target.alarm, target.muted)

    def apply_local_dismissal(self) -> bool:
        """End the desired alarm and report whether one was active."""
        with self._lock:
            if self._desired.active:
                self._set_desired(self._desired.save(
                    self._config.state_file, alarm=(False, False), muted=False,
                    dismissed_revision=self._desired.revision,
                ))
                self._clear_ack_if_inactive()
                return True
            return False

    def outstanding_dismissal(self) -> int:
        """Dismissed revision the cloud has not replaced with a newer one yet, or 0."""
        with self._lock:
            desired = self._desired
            return desired.dismissed_revision if desired.dismissed_revision == desired.revision else 0

    def is_dismissed_revision(self, revision: Any) -> bool:
        with self._lock:
            return is_valid_revision(revision) and revision <= self._desired.dismissed_revision

    def unmute_params(self, now: float) -> dict[str, bool] | None:
        with self._lock:
            board = self._node2_state
            if not (board and board.muted and self._node2_online and self._node2_is_fresh(now)):
                return None
            if board.fire_status != "LOCAL_ALARM" and not (board.fire_status == "FIRE_ALARM" and self._desired.active):
                return None
            # A local-only episode must not latch cloud outputs after smoke clears.
            _, led = self._desired.alarm or (False, False)
            return {"buzzerStatus": self._desired.active, "ledStatus": led, "muted": False}

    def apply_local_mute(self) -> None:
        """Mute a fully active alarm, keeping its LED intent."""
        with self._lock:
            self._apply_local_desired(False)
            self._clear_ack_if_inactive()

    def _apply_local_desired(self, buzzer: bool) -> None:
        if buzzer:
            self._set_desired(self._desired.save(
                self._config.state_file, alarm=(True, self._desired.alarm[1] if self._desired.alarm else False),
                muted=False,
            ))
        elif self._desired.active:
            self._set_desired(self._desired.save(self._config.state_file, muted=True))

    def _set_desired(self, desired: DesiredAlarm) -> None:
        self._desired = desired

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

    def desired_outputs(self) -> tuple[bool, bool, bool]:
        """Desired (buzzer, LED, muted) with the mute applied to the buzzer."""
        with self._lock:
            alarm, muted = self._desired.alarm, self._desired.muted
            return (alarm[0] and not muted, alarm[1], muted) if alarm else (False, False, False)

    def confirmed_outputs(self, now: float) -> tuple[bool, bool, bool] | None:
        """Outputs from a fresh online board report, or None when the board cannot confirm them."""
        with self._lock:
            n2 = self._node2_state
            if n2 is None or not self._node2_online or not self._node2_is_fresh(now):
                return None
            return (n2.buzzer_status, n2.led_status, n2.muted)

    def _node2_is_fresh(self, now: float) -> bool:
        return self._last_node2_at is not None and now - self._last_node2_at <= self._config.node2_state_stale_sec

    def take_sensor_telemetry(
        self, now: float, sample_ts: int,
    ) -> tuple[dict[str, Any], dict[str, bool]]:
        """Consume new samples once.

        Returns this tick's record for the cloud and the client attributes that mark each channel
        valid. Stale or offline channels are omitted from the record and marked invalid.
        """
        with self._lock:
            values: dict[str, Any] = {}
            aht = self._fresh_aht(now)
            reading = self._fresh_snapshot(now)
            if self._new_temp and aht is not None:
                values["temperature"] = aht.temperature
                values["humidity"] = aht.humidity
            if self._new_smoke and reading is not None:
                if reading.smoke_fault == "saturated":
                    values["smokeFault"] = "saturated"
                else:
                    values["smoke"] = reading.smoke
            self._new_temp = self._new_smoke = False
            if values:
                values["sampleTs"] = sample_ts
            return values, {"tempValid": "temperature" in values, "smokeValid": "smoke" in values}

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
            reading = self._fresh_snapshot(now)
            aht = self._fresh_aht(now)
            n2 = self._node2_state
            return {
                "coreiotConnected": self._coreiot_connected,
                "alarmActive": self._alarm_active(),
                **self._ack_snapshot(now),
                "node1": {
                    "online": self._node1_online,
                    "ip": self._node1_ip if self._node1_online and now - self._node1_ip_at <= SMOKE_STALE_SEC else None,
                    "temperature": aht.temperature if aht else None,
                    "humidity": aht.humidity if aht else None,
                    "smoke": reading.smoke if reading else None,
                    "smokeFault": reading.smoke_fault if reading else None,
                    "sensorFault": self._temp_fault,
                    "lastSeenAgoSec": _age(now, self._last_node1_at),
                },
                "node2": {
                    "online": bool(self._node2_online),
                    "ip": self._node2_ip if self._node2_online and self._node2_is_fresh(now) else None,
                    "buzzerStatus": n2.buzzer_status if n2 else False,
                    "ledStatus": n2.led_status if n2 else False,
                    "fireStatus": n2.fire_status if n2 else "UNKNOWN",
                    "muted": n2.muted if n2 else False,
                    "gatewayOnline": n2.gateway_online if n2 else False,
                    "cloudDetectionReady": n2.cloud_detection_ready if n2 else None,
                    "lastSeenAgoSec": _age(now, self._last_node2_at),
                },
            }


def _age(now: float, last_seen: float | None) -> float | None:
    return None if last_seen is None else round(now - last_seen, 1)
