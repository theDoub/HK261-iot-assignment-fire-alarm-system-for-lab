"""Local Mosquitto MQTT client handling Node 1 (T01) and Node 2 (T07) contracts."""

from __future__ import annotations

import logging
import ssl
from typing import Any, Callable

import paho.mqtt.client as mqtt

from config import (
    GatewayConfig,
    TOPIC_ACTUATOR_CMD,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_GATEWAY_LOCAL,
    TOPIC_NODE1_LWT,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE1_STATE,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
    TOPIC_NODE2_STATUS,
)
from parsers import Node2Ack, Node2State, parse_node2_ack, parse_node2_state, parse_tasmota_ip, parse_tasmota_sensor
from state import GatewayState
from pairing import TOPICS, Pairing

logger = logging.getLogger("gateway.local")


class LocalMqttClient:
    """Manages local MQTT pub/sub with Node 1 and Node 2."""

    def __init__(
        self,
        config: GatewayConfig,
        state: GatewayState,
        on_actuator_state: Callable[[Node2State], None],
        on_node1_status: Callable[[bool], None],
        on_node2_status: Callable[[bool], None],
        on_rpc_ack: Callable[[Node2Ack], None],
        pairing: Pairing,
    ) -> None:
        self._config = config
        self._state = state
        self._on_actuator_state = on_actuator_state
        self._on_node1_status = on_node1_status
        self._on_node2_status = on_node2_status
        self._on_rpc_ack = on_rpc_ack
        self._pairing = pairing

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="lab-iot-gateway-local",
        )
        self._client.tls_set(cert_reqs=ssl.CERT_NONE)
        self._client.tls_insecure_set(True)
        if config.local_mqtt_username:
            self._client.username_pw_set(config.local_mqtt_username, config.local_mqtt_password or None)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def start(self) -> None:
        self._client.connect_async(self._config.local_mqtt_host, self._config.local_mqtt_port, keepalive=30)
        self._client.loop_start()

    def stop(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()

    def _on_connect(
        self, client: mqtt.Client, userdata: Any, flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode, properties: Any,
    ) -> None:
        self._state.set_local_mqtt_connected(not reason_code.is_failure)
        if reason_code.is_failure:
            logger.error("Local MQTT connection failed: %s", reason_code)
            return
        logger.info("Connected to local Mosquitto at %s:%s",
                    self._config.local_mqtt_host, self._config.local_mqtt_port)
        self._pairing.sessions.clear()
        for topic in (TOPIC_NODE1_LWT, TOPIC_NODE1_SENSOR, TOPIC_NODE1_STATE,
                      TOPIC_NODE2_STATUS, TOPIC_NODE2_STATE, TOPIC_NODE2_ACK, *TOPICS):
            client.subscribe(topic, qos=0)

    def _on_disconnect(
        self, client: mqtt.Client, userdata: Any, disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode, properties: Any,
    ) -> None:
        self._state.set_local_mqtt_connected(False)
        logger.warning("Disconnected from local Mosquitto: %s", reason_code)
        self._on_node2_status(False)
        self._on_node1_status(False)

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        try:
            topic, payload = message.topic, message.payload
            if topic in TOPICS:
                if not message.retain:
                    for reply, body in self._pairing.receive(topic, payload):
                        client.publish(reply, body, qos=0, retain=False)
            elif topic == TOPIC_NODE1_SENSOR and not message.retain:
                reading = parse_tasmota_sensor(payload)
                if reading is None:
                    logger.warning("Malformed Tasmota SENSOR payload dropped")
                else:
                    self._state.update_node1_reading(reading)
            elif topic == TOPIC_NODE1_STATE and not message.retain:
                self._state.update_node1_ip(parse_tasmota_ip(payload))
            elif topic == TOPIC_NODE2_STATE and not message.retain:
                state = parse_node2_state(payload)
                if state is None:
                    logger.warning("Malformed Node 2 state payload dropped")
                else:
                    self._on_actuator_state(state)
            elif topic == TOPIC_NODE2_ACK:
                ack = parse_node2_ack(payload)
                if ack is None:
                    logger.warning("Malformed Node 2 ack payload dropped")
                else:
                    self._on_rpc_ack(ack)
            elif topic == TOPIC_NODE1_LWT:
                self._on_node1_status(payload.strip().lower() == b"online")
            elif topic == TOPIC_NODE2_STATUS:
                self._on_node2_status(payload.strip().lower() == b"online")
        except Exception:
            logger.exception("Error handling local MQTT message")

    def publish_heartbeat(self, cloud_ready: bool) -> None:
        # The shared topic stays healthy-cloud-only so boards that predate it still fall back locally.
        topic = TOPIC_GATEWAY_HEARTBEAT if cloud_ready else TOPIC_GATEWAY_LOCAL
        if self._client.is_connected():
            result = self._client.publish(topic, "1", qos=0, retain=False)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                logger.warning("Failed to publish heartbeat to %s: rc=%s", topic, result.rc)

    def publish_command(self, payload: str) -> bool:
        if not self._client.is_connected():
            logger.warning("Skipped actuator command: local MQTT is disconnected")
            return False
        # QoS 0 keeps lost commands out of Paho's reconnect queue.
        result = self._client.publish(TOPIC_ACTUATOR_CMD, payload, qos=0, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning("Failed to publish actuator command: rc=%s", result.rc)
            return False
        logger.info("Sent actuator command: %s", payload)
        return True
