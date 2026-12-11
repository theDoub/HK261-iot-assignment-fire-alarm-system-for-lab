"""Configuration and MQTT contract constants for the Local IoT Gateway (T08)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

# Local MQTT Topics (Node 1: T01 Tasmota, Node 2: T07 YoloUNO)
TOPIC_NODE1_SENSOR = "tele/lab_node1/SENSOR"
TOPIC_NODE1_LWT = "tele/lab_node1/LWT"

TOPIC_NODE2_STATE = "lab/node2/state"
TOPIC_NODE2_ACK = "lab/node2/ack"
TOPIC_NODE2_STATUS = "lab/node2/status"
TOPIC_ACTUATOR_CMD = "lab/actuator/cmd"
TOPIC_GATEWAY_HEARTBEAT = "lab/gateway/heartbeat"

# CoreIOT Gateway MQTT API Topics
TOPIC_COREIOT_CONNECT = "v1/gateway/connect"
TOPIC_COREIOT_DISCONNECT = "v1/gateway/disconnect"
TOPIC_COREIOT_TELEMETRY = "v1/gateway/telemetry"
TOPIC_COREIOT_ATTRIBUTES = "v1/gateway/attributes"
TOPIC_COREIOT_RPC = "v1/gateway/rpc"

MAX_CMD_PAYLOAD_BYTES = 511


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class GatewayConfig:
    local_mqtt_host: str
    local_mqtt_port: int
    coreiot_host: str
    coreiot_port: int
    coreiot_use_tls: bool
    coreiot_gateway_token: str
    sensor_device_name: str
    actuator_device_name: str
    heartbeat_interval_sec: float
    temp_fault_timeout_sec: float
    rpc_ack_timeout_sec: float
    rpc_max_retries: int
    api_host: str
    api_port: int

    @classmethod
    def from_env(cls) -> "GatewayConfig":
        use_tls = _parse_bool(os.getenv("COREIOT_USE_TLS"), default=False)
        default_port = 8883 if use_tls else 1883
        return cls(
            local_mqtt_host=os.getenv("LOCAL_MQTT_HOST", "127.0.0.1"),
            local_mqtt_port=int(os.getenv("LOCAL_MQTT_PORT", "1883")),
            coreiot_host=os.getenv("COREIOT_HOST", "app.coreiot.io"),
            coreiot_port=int(os.getenv("COREIOT_PORT", str(default_port))),
            coreiot_use_tls=use_tls,
            coreiot_gateway_token=os.getenv("COREIOT_GATEWAY_TOKEN", "").strip(),
            sensor_device_name=os.getenv("COREIOT_SENSOR_DEVICE", "Fire_Sensor_Test"),
            actuator_device_name=os.getenv("COREIOT_ACTUATOR_DEVICE", "Fire_Actuator_Test"),
            heartbeat_interval_sec=float(os.getenv("HEARTBEAT_INTERVAL_SEC", "5.0")),
            temp_fault_timeout_sec=float(os.getenv("TEMP_FAULT_TIMEOUT_SEC", "30.0")),
            rpc_ack_timeout_sec=float(os.getenv("RPC_ACK_TIMEOUT_SEC", "3.0")),
            rpc_max_retries=int(os.getenv("RPC_MAX_RETRIES", "3")),
            api_host=os.getenv("GATEWAY_API_HOST", "0.0.0.0"),
            api_port=int(os.getenv("GATEWAY_API_PORT", "8000")),
        )
