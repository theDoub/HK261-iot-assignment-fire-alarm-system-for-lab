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
from backend_bridge import BackendBridge
from config import GatewayConfig
from coreiot_client import CoreIotGatewayClient
from local_client import LocalMqttClient
from pairing import Pairing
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
        self._previous_node2: Node2State | None = None
        self._stop_event = threading.Event()
        self._bg_thread = threading.Thread(target=self._background_loop, daemon=True)
        now = clock()
        self._next_heartbeat = now
        self._next_telemetry = now + config.telemetry_interval_sec
        self._next_reconcile = now + config.reconcile_interval_sec
        self.pairing = Pairing()
        self.coreiot = CoreIotGatewayClient(config, self.state, self._handle_coreiot_rpc, self._on_cloud_ready)
        self.local = LocalMqttClient(
            config=config,
            state=self.state,
            on_actuator_state=self._handle_actuator_state,
            on_node1_status=self._handle_node1_status,
            on_node2_status=self._handle_node2_status,
            on_rpc_ack=self._handle_rpc_ack,
            pairing=self.pairing,
        )
        self.bridge = BackendBridge.from_env(self.state.snapshot, self.mute)

    def _handle_actuator_state(self, report: Node2State) -> None:
        with self._lock:
            self._expire_pending(self._clock())
            # Only the first report with the flag is a dismissal made on the board page. The flag stays set
            # until the next alarm starts, so a later report may predate a new alarm still being delivered.
            edge = report.dismissed and (self._previous_node2 is None or not self._previous_node2.dismissed)
            self._previous_node2 = report
            if (edge and not any(pending.sent for pending in self._pending.values())
                    and self.state.apply_local_dismissal()):
                self._publish_dismissal()
            self.state.update_node2_state(report)
            self.coreiot.publish_telemetry(
                self.config.actuator_device_name,
                {"buzzerStatus": report.buzzer_status, "ledStatus": report.led_status},
            )
            attributes: dict[str, Any] = {
                "fireStatus": report.fire_status, "muted": report.muted, "gatewayOnline": report.gateway_online,
            }
            if report.cloud_detection_ready is not None:
                # Boards without the field never report it, so the cloud keeps showing no value.
                attributes["cloudDetectionReady"] = report.cloud_detection_ready
            self.coreiot.publish_attributes(self.config.actuator_device_name, attributes)

    def _publish_health(self) -> None:
        with self._lock:
            sensor, actuator = self.state.health_attributes()
            self.coreiot.publish_attributes(self.config.sensor_device_name, sensor)
            self.coreiot.publish_attributes(self.config.actuator_device_name, actuator)

    def _on_cloud_ready(self) -> None:
        self._publish_health()
        with self._lock:
            self._publish_dismissal()
        # The cloud may have cleared or muted while this gateway was offline.
        self._reconcile(self._clock())

    def _handle_node1_status(self, online: bool) -> None:
        with self._lock:
            self.state.set_node1_online(online)
            attributes = {"node1Online": online}
            if not online:
                attributes.update(tempValid=False, smokeValid=False)
            self.coreiot.publish_attributes(self.config.sensor_device_name, attributes)

    def _handle_node2_status(self, online: bool) -> None:
        with self._lock:
            self.state.update_node2_status(online)
            self.coreiot.publish_attributes(self.config.actuator_device_name, {"node2Online": online})
            if online:
                now = self._clock()
                self._expire_pending(now)
                self._reconcile(now)

    def _handle_coreiot_rpc(self, device: str, rpc_id: Any, method: str, params: Any) -> None:
        try:
            self._request_command(method, params, rpc_id)
        except ValueError as exc:
            self.coreiot.publish_rpc_response(device, rpc_id, {"success": False, "error": str(exc)})

    def mute(self) -> dict[str, object]:
        with self._lock:
            self.state.apply_local_mute()
            cmd_id, sent = self._send("setBuzzer", False)
        return {"queued": sent, "cmdId": cmd_id, "method": "setBuzzer", "params": False}

    def unmute(self) -> dict[str, object] | None:
        with self._lock:
            params = self.state.unmute_params(self._clock())
            if params is None:
                return None
            cmd_id, sent = self._send("setAlarm", params)
            if sent and params["buzzerStatus"]:
                self.state.apply_cloud_command("setBuzzer", True)
            return {"queued": sent, "cmdId": cmd_id, "method": "setAlarm", "params": params}

    def _publish_dismissal(self) -> None:
        revision = self.state.outstanding_dismissal()
        if revision:
            self.coreiot.publish_telemetry(self.config.sensor_device_name, {"dismissedRevision": revision})

    def dismiss(self) -> dict[str, object]:
        with self._lock:
            self.state.apply_local_dismissal()
            cmd_id, sent = self._send("dismissAlarm", {})
            self._publish_dismissal()
        return {"queued": sent, "cmdId": cmd_id, "method": "dismissAlarm", "params": {}}

    def _request_command(self, method: str, params: Any, rpc_id: Any = None) -> tuple[str, bool]:
        """Apply a validated cloud command and answer a repeat without resending it."""
        with self._lock:
            if method == "dismissAlarm":
                self.state.apply_local_dismissal()
                result = self._send(method, {}, rpc_id)
                self._publish_dismissal()
                return result
            if method != "setAlarm":
                self.state.apply_cloud_command(method, params)
                return self._send(method, params, rpc_id)

            revision = params.get("revision")
            # Checked before the stale rule: the cloud is still in the dismissed alarm and cannot detect a new
            # one until it processes the dismissal, so tell it again instead of only refusing the command.
            if (params["buzzerStatus"] or params["ledStatus"]) and self.state.is_dismissed_revision(revision):
                self._reply_repeat(rpc_id, {
                    "success": False, "dismissed": True, "revision": revision, "error": "Alarm already dismissed",
                })
                self._publish_dismissal()
                return "", False
            if self.state.is_stale_revision(revision):
                self._reply_repeat(rpc_id, {
                    "success": False, "stale": True, "revision": revision,
                    "error": "Stale revision ignored",
                })
                return "", False
            changed = self.state.apply_cloud_command(method, params, revision)
            if not changed and self.state.is_repeat_revision(revision):
                # The cloud repeats setAlarm every accepted record; never resend it, reset the mute
                # latch, or supersede a pending command.
                self._confirm_repeat(rpc_id, revision)
                return "", False
            return self._send(method, self._board_params(method, params), rpc_id)

    def _confirm_repeat(self, rpc_id: Any, revision: Any) -> None:
        """Answer a repeat with observed state only; otherwise reconcile and report it unconfirmed."""
        now = self._clock()
        confirmed = self.state.confirmed_outputs(now)
        if confirmed is not None and confirmed == self.state.desired_outputs():
            self._reply_repeat(rpc_id, {"success": True, "buzzerStatus": confirmed[0], "ledStatus": confirmed[1]})
            return
        # Offline, pending, or a differing report: reconcile (which never supersedes a sent command)
        # and tell the cloud the outputs are not confirmed yet.
        self._reconcile(now)
        self._reply_repeat(rpc_id, {
            "success": False, "pending": True, "revision": revision,
            "error": "Actuator outputs not confirmed yet",
        })

    def _reply_repeat(self, rpc_id: Any, data: dict[str, Any]) -> None:
        if rpc_id is not None:
            self.coreiot.publish_rpc_response(self.config.actuator_device_name, rpc_id, data)

    @staticmethod
    def _board_params(method: str, params: Any) -> Any:
        """Drop cloud-only fields; the board only honors its own command contract."""
        if method == "setAlarm":
            return {key: value for key, value in params.items() if key != "revision"}
        return params

    def _send(self, method: str, params: Any, rpc_id: Any = None) -> tuple[str, bool]:
        cmd_id = uuid4().hex
        payload = build_actuator_command(cmd_id, method, params)
        return cmd_id, self._send_command(cmd_id, payload, rpc_id=rpc_id, supersede=True)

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
        params: dict[str, Any] = {"buzzerStatus": buzzer, "ledStatus": led}
        if desired.muted:
            params["muted"] = True  # One atomic command, so a gettimeofday-free board ack cannot race a mute.
        cmd_id = uuid4().hex
        self._send_command(cmd_id, build_actuator_command(cmd_id, "setAlarm", params), supersede=True)

    def _tick(self) -> None:
        with self._lock:
            now = self._clock()
            if now >= self._next_heartbeat:
                self._next_heartbeat = now + self.config.heartbeat_interval_sec
                # A cloud still replaying a dismissed alarm cannot detect a new episode.
                cloud_ready = self.state.cloud_is_alive(now) and not self.state.outstanding_dismissal()
                self.local.publish_heartbeat(cloud_ready)

            telemetry_due = now >= self._next_telemetry
            if telemetry_due:
                self._next_telemetry = now + self.config.telemetry_interval_sec
            if self.state.is_coreiot_connected() and telemetry_due:
                record, sensor_attributes = self.state.take_sensor_telemetry(now, int(time.time() * 1000))
                if record:
                    self.coreiot.publish_telemetry(self.config.sensor_device_name, record)
                self.coreiot.publish_attributes(self.config.sensor_device_name, sensor_attributes)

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
        if self.bridge is not None:
            self.bridge.start()

    def stop(self) -> None:
        if self.bridge is not None:
            self.bridge.stop()
        self._stop_event.set()
        self._bg_thread.join()
        self.local.stop()
        self.coreiot.stop()


def main() -> None:
    load_dotenv()
    config = GatewayConfig.from_env()
    service = GatewayService(config)
    app = create_app(service.state, config, service.mute, service.unmute, service.dismiss, service.pairing)
    service.start()
    try:
        uvicorn.run(app, host=config.api_host, port=config.api_port, log_level="info")
    finally:
        service.stop()


if __name__ == "__main__":
    main()
