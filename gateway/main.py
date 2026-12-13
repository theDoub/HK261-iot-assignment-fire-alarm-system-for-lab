"""Entry point for the Local IoT Gateway (T08 + T15)."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable
from uuid import uuid4

import uvicorn
from dotenv import load_dotenv

from api import create_app
from config import GatewayConfig
from coreiot_client import CoreIotGatewayClient
from local_client import LocalMqttClient
from parsers import Node2Ack, Node2State, build_actuator_command
from state import GatewayState

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("gateway.main")


@dataclass(frozen=True)
class PendingCommand:
    deadline: float
    sent: bool
    rpc_id: Any


class GatewayService:
    """Coordinates MQTT, alarm commands, and periodic telemetry and health checks."""

    def __init__(self, config: GatewayConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self.state = GatewayState(config, clock)
        self._clock = clock
        # Serialize command sends, ACKs and state observations across both MQTT loops and HTTP.
        self._lock = threading.Lock()
        self._pending: dict[str, PendingCommand] = {}
        self._stop_event = threading.Event()
        self._bg_thread = threading.Thread(target=self._background_loop, daemon=True)
        now = clock()
        self._next_heartbeat = now
        self._next_telemetry = now + config.telemetry_interval_sec
        self._next_reconcile = now + config.reconcile_interval_sec
        self.coreiot = CoreIotGatewayClient(config, self.state, self._handle_coreiot_rpc, self._publish_health)
        self.local = LocalMqttClient(
            config=config,
            state=self.state,
            on_actuator_state=self._handle_actuator_state,
            on_node1_status=self._handle_node1_status,
            on_node2_status=self._handle_node2_status,
            on_rpc_ack=self._handle_rpc_ack,
        )

    def _handle_actuator_state(self, state: Node2State) -> None:
        with self._lock:
            self.state.update_node2_state(state)
            self.coreiot.publish_telemetry(
                self.config.actuator_device_name,
                {"buzzerStatus": state.buzzer_status, "ledStatus": state.led_status},
            )
            self.coreiot.publish_attributes(
                self.config.actuator_device_name,
                {"fireStatus": state.fire_status, "muted": state.muted, "gatewayOnline": state.gateway_online},
            )

    def _publish_health(self) -> None:
        with self._lock:
            sensor, actuator = self.state.health_attributes()
            self.coreiot.publish_attributes(self.config.sensor_device_name, sensor)
            self.coreiot.publish_attributes(self.config.actuator_device_name, actuator)

    def _handle_node1_status(self, online: bool) -> None:
        with self._lock:
            self.state.set_node1_online(online)
            self.coreiot.publish_attributes(self.config.sensor_device_name, {"node1Online": online})

    def _handle_node2_status(self, online: bool) -> None:
        with self._lock:
            just_online = self.state.update_node2_status(online)
            self.coreiot.publish_attributes(self.config.actuator_device_name, {"node2Online": online})
            if just_online:
                now = self._clock()
                self._expire_pending(now)
                self._reconcile(now)

    def _handle_coreiot_rpc(self, device: str, rpc_id: Any, method: str, params: Any) -> None:
        try:
            self._request_command(method, params, rpc_id)
        except ValueError as exc:
            self.coreiot.publish_rpc_response(device, rpc_id, {"success": False, "error": str(exc)})

    def mute(self) -> dict[str, object]:
        cmd_id, sent = self._request_command("setBuzzer", False)
        return {"queued": sent, "cmdId": cmd_id, "method": "setBuzzer", "params": False}

    def _request_command(self, method: str, params: Any, rpc_id: Any = None) -> tuple[str, bool]:
        cmd_id = uuid4().hex
        payload = build_actuator_command(cmd_id, method, params)
        with self._lock:
            self.state.update_desired(method, params)
            sent = self._send_command(cmd_id, payload, rpc_id=rpc_id, supersede=True)
            return cmd_id, sent

    def _send_command(self, cmd_id: str, payload: str, rpc_id: Any = None, *, supersede: bool) -> bool:
        now = self._clock()
        self._expire_pending(now)
        sent = self.local.publish_command(payload)
        if sent and supersede:
            for pending in self._pending.values():
                self._rpc_error(pending, "Superseded by a newer command")
            self._pending.clear()
        if sent or rpc_id is not None:
            self._pending[cmd_id] = PendingCommand(now + self.config.rpc_reply_timeout_sec, sent, rpc_id)
        return sent

    def _handle_rpc_ack(self, ack: Node2Ack) -> None:
        with self._lock:
            if not isinstance(ack.cmd_id, str):
                return
            self._expire_pending(self._clock())
            pending = self._pending.get(ack.cmd_id)
            if pending is None or not pending.sent:
                return
            del self._pending[ack.cmd_id]
            if pending.rpc_id is None:
                return
            response: dict[str, Any] = {"success": ack.success}
            if ack.buzzer_status is not None:
                response["buzzerStatus"] = ack.buzzer_status
            if ack.led_status is not None:
                response["ledStatus"] = ack.led_status
            if ack.error:
                response["error"] = ack.error
            self.coreiot.publish_rpc_response(self.config.actuator_device_name, pending.rpc_id, response)

    def _rpc_error(self, pending: PendingCommand, error: str) -> None:
        if pending.rpc_id is not None:
            self.coreiot.publish_rpc_response(
                self.config.actuator_device_name, pending.rpc_id, {"success": False, "error": error},
            )

    def _expire_pending(self, now: float) -> None:
        expired = [cmd_id for cmd_id, pending in self._pending.items() if now >= pending.deadline]
        for cmd_id in expired:
            self._rpc_error(self._pending.pop(cmd_id), "Actuator ACK timeout")

    def _reconcile(self, now: float) -> None:
        if any(pending.sent for pending in self._pending.values()):
            return
        desired = self.state.desired_mismatch(now)
        if desired is None or desired.alarm is None:
            return
        buzzer, led = desired.alarm
        cmd_id = uuid4().hex
        payload = build_actuator_command(cmd_id, "setAlarm", {"buzzerStatus": buzzer, "ledStatus": led})
        if self._send_command(cmd_id, payload, supersede=True) and desired.muted:
            cmd_id = uuid4().hex
            self._send_command(cmd_id, build_actuator_command(cmd_id, "setBuzzer", False), supersede=False)

    def _tick(self) -> None:
        with self._lock:
            now = self._clock()
            if now >= self._next_heartbeat:
                self._next_heartbeat = now + self.config.heartbeat_interval_sec
                if self.state.cloud_is_alive(now):
                    self.local.publish_heartbeat()

            if now >= self._next_telemetry:
                self._next_telemetry = now + self.config.telemetry_interval_sec
                if self.state.is_coreiot_connected():
                    values = self.state.take_sensor_telemetry(now)
                    if values:
                        self.coreiot.publish_telemetry(self.config.sensor_device_name, values)

            fault, changed = self.state.evaluate_temp_fault(now)
            if changed:
                logger.info("Node 1 temperature sensor fault: %s", fault)
                self.coreiot.publish_attributes(self.config.sensor_device_name, {"tempSensorFault": fault})

            self._expire_pending(now)
            if now >= self._next_reconcile:
                self._next_reconcile = now + self.config.reconcile_interval_sec
                self._reconcile(now)

    def _background_loop(self) -> None:
        while not self._stop_event.is_set():
            self._tick()
            self._stop_event.wait(0.25)

    def start(self) -> None:
        self.coreiot.start()
        self.local.start()
        self._bg_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._bg_thread.join()
        self.local.stop()
        self.coreiot.stop()


def main() -> None:
    load_dotenv()
    config = GatewayConfig.from_env()
    service = GatewayService(config)
    app = create_app(service.state, config, service.mute)
    service.start()
    try:
        uvicorn.run(app, host=config.api_host, port=config.api_port, log_level="info")
    finally:
        service.stop()


if __name__ == "__main__":
    main()
