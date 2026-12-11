"""Entry point for the Local IoT Gateway (T08 + T15)."""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time
from typing import Any

import uvicorn

from api import create_app
from config import GatewayConfig
from coreiot_client import CoreIotGatewayClient
from local_client import LocalMqttClient
from parsers import Node2Ack, Node2State
from state import GatewayState, PendingRpc

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("gateway.main")


class GatewayService:
    """Coordinates Local MQTT, CoreIOT Gateway MQTT, heartbeat, and fault loops."""

    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self.state = GatewayState(temp_fault_timeout_sec=config.temp_fault_timeout_sec)
        self._stop_event = threading.Event()

        self.coreiot = CoreIotGatewayClient(
            config=config,
            state=self.state,
            on_rpc_request=self._handle_coreiot_rpc,
        )
        self.local = LocalMqttClient(
            config=config,
            state=self.state,
            on_sensor_telemetry=self._handle_sensor_telemetry,
            on_actuator_state=self._handle_actuator_state,
            on_node1_status=self._handle_node1_status,
            on_node2_status=self._handle_node2_status,
            on_rpc_ack=self._handle_rpc_ack,
        )
        self._bg_thread = threading.Thread(target=self._background_loop, daemon=True)

    def _handle_sensor_telemetry(self, values: dict[str, float]) -> None:
        self.coreiot.publish_telemetry(self.config.sensor_device_name, values)
        self.coreiot.publish_attributes(
            self.config.sensor_device_name,
            {"tempSensorFault": False},
        )

    def _handle_actuator_state(self, n2_state: Node2State) -> None:
        self.coreiot.publish_telemetry(
            self.config.actuator_device_name,
            {
                "buzzerStatus": n2_state.buzzer_status,
                "ledStatus": n2_state.led_status,
            },
        )
        self.coreiot.publish_attributes(
            self.config.actuator_device_name,
            {
                "fireStatus": n2_state.fire_status,
                "muted": n2_state.muted,
                "gatewayOnline": n2_state.gateway_online,
            },
        )

    def _handle_node1_status(self, online: bool) -> None:
        self.coreiot.publish_attributes(
            self.config.sensor_device_name,
            {"node1Online": online},
        )

    def _handle_node2_status(self, online: bool) -> None:
        self.coreiot.publish_attributes(
            self.config.actuator_device_name,
            {"node2Online": online},
        )

    def _handle_coreiot_rpc(self, device: str, rpc_id: Any, method: str, params: Any) -> None:
        cmd_id = self.state.next_cmd_id()
        try:
            self.local.send_command(
                cmd_id=cmd_id,
                method=method,
                params=params,
                coreiot_rpc_id=rpc_id,
                device_name=device,
            )
        except ValueError as exc:
            self.coreiot.publish_rpc_response(device, rpc_id, {"success": False, "error": str(exc)})

    def _handle_rpc_ack(self, pending: PendingRpc, ack: Node2Ack) -> None:
        if pending.coreiot_rpc_id is None:
            return
        response: dict[str, Any] = {"success": ack.success}
        if ack.buzzer_status is not None:
            response["buzzerStatus"] = ack.buzzer_status
        if ack.led_status is not None:
            response["ledStatus"] = ack.led_status
        if ack.error:
            response["error"] = ack.error
        self.coreiot.publish_rpc_response(pending.device_name, pending.coreiot_rpc_id, response)

    def _background_loop(self) -> None:
        next_heartbeat = 0.0
        while not self._stop_event.is_set():
            now = time.monotonic()

            # 1. Publish heartbeat every 5s ONLY while CoreIOT Cloud session is active
            if now >= next_heartbeat:
                if self.state.is_coreiot_connected():
                    self.local.publish_heartbeat()
                next_heartbeat = now + self.config.heartbeat_interval_sec

            # 2. Check Node 1 30s temperature freshness timeout
            is_fault, changed = self.state.evaluate_temp_fault(now)
            if changed:
                logger.warning("Node 1 temperature sensor fault state changed -> %s", is_fault)
                self.coreiot.publish_attributes(
                    self.config.sensor_device_name,
                    {"tempSensorFault": is_fault},
                )

            # 3. Check pending RPC ACK timeouts & retry up to rpc_max_retries
            timed_out = self.state.get_timed_out_rpcs(self.config.rpc_ack_timeout_sec, now)
            for rpc in timed_out:
                if rpc.retries < self.config.rpc_max_retries:
                    self.local.retry_command(rpc)
                else:
                    self.state.pop_pending_rpc(rpc.cmd_id)
                    logger.error("Command cmd_id=%s timed out after %d retries", rpc.cmd_id, rpc.retries)
                    if rpc.coreiot_rpc_id is not None:
                        self.coreiot.publish_rpc_response(
                            rpc.device_name,
                            rpc.coreiot_rpc_id,
                            {"success": False, "error": "Actuator ACK timeout"},
                        )

            self._stop_event.wait(0.5)

    def start(self) -> None:
        self.coreiot.start()
        self.local.start()
        self._bg_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.local.stop()
        self.coreiot.stop()


def main() -> None:
    config = GatewayConfig.from_env()
    service = GatewayService(config)
    service.start()

    def _shutdown(signum: int, frame: Any) -> None:
        logger.info("Shutting down Local IoT Gateway...")
        service.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    app = create_app(service.state, service.local)
    uvicorn.run(app, host=config.api_host, port=config.api_port, log_level="info")


if __name__ == "__main__":
    main()
