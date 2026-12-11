"""Local Mosquitto MQTT client handling Node 1 (T01) and Node 2 (T07) contracts."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

import paho.mqtt.client as mqtt

from config import (
    GatewayConfig,
    TOPIC_ACTUATOR_CMD,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_NODE1_LWT,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
    TOPIC_NODE2_STATUS,
)
from parsers import (
    Node2Ack,
    Node2State,
    build_actuator_command,
    parse_node2_ack,
    parse_node2_state,
    parse_tasmota_sensor,
)
from state import GatewayState, PendingRpc

logger = logging.getLogger("gateway.local")


class LocalMqttClient:
    """Manages local MQTT pub/sub with Node 1 and Node 2."""

    def __init__(
        self,
        config: GatewayConfig,
        state: GatewayState,
        on_sensor_telemetry: Callable[[dict[str, float]], None] | None = None,
        on_actuator_state: Callable[[Node2State], None] | None = None,
        on_node1_status: Callable[[bool], None] | None = None,
        on_node2_status: Callable[[bool], None] | None = None,
        on_rpc_ack: Callable[[PendingRpc, Node2Ack], None] | None = None,
    ) -> None:
        self._config = config
        self._state = state
        self._on_sensor_telemetry = on_sensor_telemetry
        self._on_actuator_state = on_actuator_state
        self._on_node1_status = on_node1_status
        self._on_node2_status = on_node2_status
        self._on_rpc_ack = on_rpc_ack

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="lab-iot-gateway-local",
        )
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def start(self) -> None:
        self._client.connect_async(
            self._config.local_mqtt_host,
            self._config.local_mqtt_port,
            keepalive=30,
        )
        self._client.loop_start()

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        if reason_code.is_failure:
            logger.error("Local MQTT connection failed: %s", reason_code)
            return
        logger.info(
            "Connected to local Mosquitto at %s:%s",
            self._config.local_mqtt_host,
            self._config.local_mqtt_port,
        )
        # Subscribe exact Node 1 topics (never tele/+/SENSOR wildcard)
        client.subscribe(TOPIC_NODE1_SENSOR, qos=0)
        client.subscribe(TOPIC_NODE1_LWT, qos=0)
        # Subscribe Node 2 topics
        client.subscribe(TOPIC_NODE2_STATE, qos=0)
        client.subscribe(TOPIC_NODE2_ACK, qos=0)
        client.subscribe(TOPIC_NODE2_STATUS, qos=0)

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        logger.warning("Disconnected from local Mosquitto: %s", reason_code)

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        topic = message.topic
        payload = message.payload

        if topic == TOPIC_NODE1_SENSOR:
            self._handle_node1_sensor(payload)
        elif topic == TOPIC_NODE1_LWT:
            text = payload.decode("utf-8", errors="replace")
            self._state.set_node1_lwt(text)
            if self._on_node1_status:
                self._on_node1_status(text.strip().lower() == "online")
        elif topic == TOPIC_NODE2_STATE:
            self._handle_node2_state(payload)
        elif topic == TOPIC_NODE2_ACK:
            self._handle_node2_ack(payload)
        elif topic == TOPIC_NODE2_STATUS:
            text = payload.decode("utf-8", errors="replace")
            just_came_online = self._state.update_node2_status(text)
            if self._on_node2_status:
                self._on_node2_status(text.strip().lower() == "online")
            if just_came_online:
                self._replay_last_alarm_state()

    def _handle_node1_sensor(self, payload: bytes) -> None:
        reading = parse_tasmota_sensor(payload)
        if reading is None:
            logger.warning("Malformed or non-Celsius Tasmota SENSOR payload dropped")
            return

        self._state.update_node1_reading(reading)
        logger.debug("Node 1 reading: temp=%.2f°C hum=%s", reading.temperature, reading.humidity)
        aggregated = self._state.get_aggregated_sensor_telemetry()
        if aggregated and self._on_sensor_telemetry:
            self._on_sensor_telemetry(aggregated)

    def _handle_node2_state(self, payload: bytes) -> None:
        n2_state = parse_node2_state(payload)
        if n2_state is None:
            logger.warning("Malformed Node 2 state payload dropped")
            return

        self._state.update_node2_state(n2_state)
        if n2_state.smoke is None:
            logger.warning("Node 2 reported invalid smoke reading (-1); skipping sensor telemetry")
        else:
            aggregated = self._state.get_aggregated_sensor_telemetry()
            if aggregated and self._on_sensor_telemetry:
                self._on_sensor_telemetry(aggregated)

        if self._on_actuator_state:
            self._on_actuator_state(n2_state)

    def _handle_node2_ack(self, payload: bytes) -> None:
        ack = parse_node2_ack(payload)
        if ack is None:
            logger.warning("Malformed Node 2 ack payload dropped")
            return

        pending = self._state.pop_pending_rpc(ack.cmd_id)
        if pending is None:
            logger.info("Received unsolicited/late Node 2 ack: %s", ack)
            return

        logger.info("Node 2 ACK cmd_id=%s success=%s", ack.cmd_id, ack.success)
        if self._on_rpc_ack:
            self._on_rpc_ack(pending, ack)

    def _replay_last_alarm_state(self) -> None:
        commands = self._state.get_replay_commands()
        if not commands:
            return
        logger.info("Node 2 came online; replaying %d command(s)", len(commands))
        for method, params in commands:
            cmd_id = self._state.next_cmd_id()
            self.send_command(
                cmd_id=cmd_id,
                method=method,
                params=params,
                is_replay=True,
                record_for_replay=False,
            )

    def publish_heartbeat(self) -> None:
        result = self._client.publish(TOPIC_GATEWAY_HEARTBEAT, "1", qos=0, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning("Failed to publish heartbeat: rc=%s", result.rc)

    def send_command(
        self,
        cmd_id: int | str,
        method: str,
        params: Any,
        coreiot_rpc_id: Any = None,
        device_name: str | None = None,
        is_replay: bool = False,
        record_for_replay: bool = True,
    ) -> PendingRpc:
        payload = build_actuator_command(cmd_id, method, params)
        if record_for_replay:
            self._state.record_forwarded_command(method, params)

        now = time.monotonic()
        pending = PendingRpc(
            cmd_id=cmd_id,
            coreiot_rpc_id=coreiot_rpc_id,
            device_name=device_name or self._config.actuator_device_name,
            method=method,
            params=params,
            payload=payload,
            created_at=now,
            last_sent_at=now,
            retries=0,
            is_replay=is_replay,
        )
        self._state.add_pending_rpc(pending)
        # Contract: QoS 1, non-retained, < 512 bytes
        result = self._client.publish(TOPIC_ACTUATOR_CMD, payload, qos=1, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.error("Failed to publish command cmd_id=%s rc=%s", cmd_id, result.rc)
        else:
            logger.info("Sent %s to %s: %s", "replay" if is_replay else "cmd", TOPIC_ACTUATOR_CMD, payload)
        return pending

    def retry_command(self, rpc: PendingRpc) -> None:
        rpc.retries += 1
        rpc.last_sent_at = time.monotonic()
        result = self._client.publish(TOPIC_ACTUATOR_CMD, rpc.payload, qos=1, retain=False)
        logger.warning(
            "Retrying cmd_id=%s (attempt %d, rc=%s)",
            rpc.cmd_id,
            rpc.retries,
            result.rc,
        )
