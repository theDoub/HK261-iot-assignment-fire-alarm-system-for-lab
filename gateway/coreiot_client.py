"""CoreIOT Gateway MQTT API client (v1/gateway/*) supporting T08 and T15."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

import paho.mqtt.client as mqtt

from config import (
    GatewayConfig,
    TOPIC_COREIOT_ATTRIBUTES,
    TOPIC_COREIOT_CONNECT,
    TOPIC_COREIOT_DISCONNECT,
    TOPIC_COREIOT_RPC,
    TOPIC_COREIOT_TELEMETRY,
)
from parsers import validate_rpc_command
from state import GatewayState

logger = logging.getLogger("gateway.coreiot")


class CoreIotGatewayClient:
    """Connects the laptop gateway to CoreIOT and syncs both child devices."""

    def __init__(
        self,
        config: GatewayConfig,
        state: GatewayState,
        on_rpc_request: Callable[[str, Any, str, Any], None],
        on_ready: Callable[[], None],
    ) -> None:
        self._config = config
        self._state = state
        self._on_rpc_request = on_rpc_request
        self._on_ready = on_ready

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="lab-iot-gateway-coreiot",
        )
        if config.coreiot_gateway_token:
            self._client.tls_set()
            self._client.username_pw_set(config.coreiot_gateway_token)

        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.on_publish = self._on_publish

    def start(self) -> None:
        if not self._config.coreiot_gateway_token:
            logger.warning("COREIOT_GATEWAY_TOKEN is empty; running in local-only mode without Cloud sync")
            return
        self._client.connect_async(
            self._config.coreiot_host,
            self._config.coreiot_port,
            keepalive=self._config.coreiot_keepalive_sec,
        )
        self._client.loop_start()

    def stop(self) -> None:
        if not self._config.coreiot_gateway_token:
            return
        try:
            if self._state.is_coreiot_connected():
                publications = [
                    self._client.publish(TOPIC_COREIOT_DISCONNECT, json.dumps({"device": device}), qos=1)
                    for device in (self._config.sensor_device_name, self._config.actuator_device_name)
                ]
                for publication in publications:
                    if publication.rc == mqtt.MQTT_ERR_SUCCESS:
                        try:
                            publication.wait_for_publish(timeout=0.5)
                            if publication.is_published():
                                continue
                        except RuntimeError:
                            pass
                    logger.warning("CoreIOT child disconnect was not acknowledged")
        finally:
            self._client.disconnect()
            self._client.loop_stop()

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        if reason_code.is_failure:
            self._state.set_coreiot_connected(False)
            logger.error("CoreIOT Gateway connection rejected: %s", reason_code)
            return

        logger.info(
            "Connected to CoreIOT Gateway at %s:%s",
            self._config.coreiot_host,
            self._config.coreiot_port,
        )
        client.subscribe(TOPIC_COREIOT_RPC, qos=1)

        # Register both child devices on CoreIOT (T15)
        for device in (self._config.sensor_device_name, self._config.actuator_device_name):
            client.publish(TOPIC_COREIOT_CONNECT, json.dumps({"device": device}), qos=1)
            logger.info("Registered child device on CoreIOT: %s", device)

        self._state.set_coreiot_connected(True)
        self._on_ready()

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        self._state.set_coreiot_connected(False)
        logger.warning("Disconnected from CoreIOT: %s (cloud detection paused, local heartbeat continues)",
                       reason_code)

    def _on_publish(
        self, client: mqtt.Client, userdata: Any, mid: int, reason_code: mqtt.ReasonCode, properties: Any,
    ) -> None:
        self._state.mark_cloud_activity()

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        try:
            self._state.mark_cloud_activity()
            if message.topic == TOPIC_COREIOT_RPC:
                self._handle_rpc_payload(message.payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.warning("Malformed JSON on %s", TOPIC_COREIOT_RPC)
        except Exception:
            logger.exception("Error handling CoreIOT MQTT message")

    def _handle_rpc_payload(self, raw_payload: bytes) -> None:
        payload = json.loads(raw_payload.decode("utf-8"))
        if not isinstance(payload, dict):
            logger.warning("Invalid gateway RPC envelope: expected an object")
            return
        device = payload.get("device")
        data = payload.get("data")
        if not isinstance(device, str) or not isinstance(data, dict):
            logger.warning("Invalid gateway RPC envelope")
            return

        rpc_id = data.get("id")
        method = data.get("method")
        params = data.get("params")

        if device != self._config.actuator_device_name:
            self.publish_rpc_response(
                device,
                rpc_id,
                {"success": False, "error": f"Unknown target device: {device}"},
            )
            return

        valid, err = validate_rpc_command(method, params)
        if not valid:
            self.publish_rpc_response(device, rpc_id, {"success": False, "error": err})
            return

        logger.info("Received CoreIOT RPC for %s (id=%s): %s", device, rpc_id, method)
        self._on_rpc_request(device, rpc_id, method, params)

    def publish_telemetry(self, device_name: str, values: dict[str, Any]) -> None:
        if not self._state.is_coreiot_connected():
            return
        ts_ms = int(time.time() * 1000)
        body = {device_name: [{"ts": ts_ms, "values": values}]}
        result = self._client.publish(TOPIC_COREIOT_TELEMETRY, json.dumps(body), qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning("Failed to publish telemetry for %s: rc=%s", device_name, result.rc)

    def publish_attributes(self, device_name: str, attributes: dict[str, Any]) -> None:
        if not self._state.is_coreiot_connected():
            return
        body = {device_name: attributes}
        result = self._client.publish(TOPIC_COREIOT_ATTRIBUTES, json.dumps(body), qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning("Failed to publish attributes for %s: rc=%s", device_name, result.rc)

    def publish_rpc_response(self, device_name: str, rpc_id: Any, data: dict[str, Any]) -> None:
        if not self._state.is_coreiot_connected() or rpc_id is None:
            return
        body = {"device": device_name, "id": rpc_id, "data": data}
        result = self._client.publish(TOPIC_COREIOT_RPC, json.dumps(body), qos=1)
        logger.info("Sent CoreIOT RPC response (id=%s, rc=%s): %s", rpc_id, result.rc, data)
