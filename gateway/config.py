"""Configuration and MQTT contract constants for the Local IoT Gateway (T08)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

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

DEFAULT_STATE_FILE = Path(__file__).with_name(".gateway_state.json")
DEFAULT_LOCAL_CA = str(Path(__file__).with_name("tls") / "ca.crt")
DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class GatewayConfig:
    local_mqtt_host: str
    local_mqtt_port: int
    local_mqtt_ca_file: str
    local_mqtt_username: str
    local_mqtt_password: str
    coreiot_host: str
    coreiot_port: int
    coreiot_keepalive_sec: int
    cloud_alive_window_sec: float
    coreiot_gateway_token: str
    sensor_device_name: str
    actuator_device_name: str
    heartbeat_interval_sec: float
    temp_fault_timeout_sec: float
    telemetry_interval_sec: float
    node2_state_stale_sec: float
    reconcile_interval_sec: float
    rpc_reply_timeout_sec: float
    state_file: Path
    api_host: str
    api_port: int
    api_cors_origins: tuple[str, ...]
    api_token: str

    @classmethod
    def from_env(cls) -> "GatewayConfig":
        cors_origins = os.getenv("GATEWAY_API_CORS_ORIGINS", DEFAULT_CORS_ORIGINS).split(",")
        coreiot_port = int(os.getenv("COREIOT_PORT", "8883"))
        if coreiot_port == 1883:
            logging.getLogger("gateway.config").warning(
                "COREIOT_PORT=1883 is the legacy plaintext port; TLS remains required. "
                "Use COREIOT_PORT=8883 unless your endpoint serves verified TLS on 1883."
            )
        return cls(
            local_mqtt_host=os.getenv("LOCAL_MQTT_HOST", "127.0.0.1"),
            local_mqtt_port=int(os.getenv("LOCAL_MQTT_PORT", "8883")),
            local_mqtt_ca_file=os.getenv("LOCAL_MQTT_CA_FILE", DEFAULT_LOCAL_CA),
            local_mqtt_username=os.getenv("LOCAL_MQTT_USERNAME", ""),
            local_mqtt_password=os.getenv("LOCAL_MQTT_PASSWORD", ""),
            coreiot_host=os.getenv("COREIOT_HOST", "app.coreiot.io"),
            coreiot_port=coreiot_port,
            coreiot_keepalive_sec=int(os.getenv("COREIOT_KEEPALIVE_SEC", "10")),
            cloud_alive_window_sec=float(os.getenv("CLOUD_ALIVE_WINDOW_SEC", "12")),
            coreiot_gateway_token=os.getenv("COREIOT_GATEWAY_TOKEN", "").strip(),
            sensor_device_name=os.getenv("COREIOT_SENSOR_DEVICE", "Fire_Sensor_Test"),
            actuator_device_name=os.getenv("COREIOT_ACTUATOR_DEVICE", "Fire_Actuator_Test"),
            heartbeat_interval_sec=float(os.getenv("HEARTBEAT_INTERVAL_SEC", "5.0")),
            temp_fault_timeout_sec=float(os.getenv("TEMP_FAULT_TIMEOUT_SEC", "30.0")),
            telemetry_interval_sec=float(os.getenv("TELEMETRY_INTERVAL_SEC", "5.0")),
            node2_state_stale_sec=float(os.getenv("NODE2_STATE_STALE_SEC", "15")),
            reconcile_interval_sec=float(os.getenv("RECONCILE_INTERVAL_SEC", "3")),
            rpc_reply_timeout_sec=float(os.getenv("RPC_REPLY_TIMEOUT_SEC", "4.0")),
            state_file=Path(os.getenv("GATEWAY_STATE_FILE", str(DEFAULT_STATE_FILE))),
            api_host=os.getenv("GATEWAY_API_HOST", "127.0.0.1"),
            api_port=int(os.getenv("GATEWAY_API_PORT", "8000")),
            api_cors_origins=tuple(origin for origin in map(str.strip, cors_origins) if origin not in ("", "*")),
            api_token=os.getenv("GATEWAY_API_TOKEN", ""),
        )
