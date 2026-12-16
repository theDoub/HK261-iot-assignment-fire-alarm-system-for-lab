"""Brokerless tests: drive real client callbacks over an in-memory transport."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import paho.mqtt.client as mqtt
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import (  # noqa: E402
    GatewayConfig,
    TOPIC_ACTUATOR_CMD,
    TOPIC_COREIOT_ATTRIBUTES,
    TOPIC_COREIOT_RPC,
    TOPIC_COREIOT_TELEMETRY,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
    TOPIC_NODE2_STATUS,
)
from main import GatewayService  # noqa: E402


class FakeMqtt:
    def __init__(self, **kwargs):
        self.connected = False
        self.events = []
        self.published = []
        self.credentials = None

    def tls_set(self, **kwargs):
        self.events.append(("tls", kwargs))

    def tls_insecure_set(self, value):
        self.events.append(("tls_insecure", value))

    def username_pw_set(self, user, password=None):
        self.credentials = user, password

    def connect_async(self, host, port, *, keepalive):
        self.events.append(("connect_async", host, port, keepalive))

    def connect(self, host, port, *, keepalive):
        self.connect_async(host, port, keepalive=keepalive)
        self.connect_ok()

    def connect_ok(self):
        self.connected = True
        self.on_connect(self, None, None, SimpleNamespace(is_failure=False), None)

    def disconnect(self):
        self.events.append(("disconnect",))
        self.connected = False
        if hasattr(self, "on_disconnect"):
            self.on_disconnect(self, None, None, "test disconnect", None)

    def loop_start(self):
        self.events.append(("loop_start",))

    def loop_stop(self):
        self.events.append(("loop_stop",))

    def is_connected(self):
        return self.connected

    def subscribe(self, topic, qos):
        self.events.append(("subscribe", topic, qos))

    def will_set(self, *args, **kwargs):
        pass

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload, qos, retain))
        self.events.append(("publish", topic))
        return SimpleNamespace(
            rc=mqtt.MQTT_ERR_SUCCESS if self.connected else mqtt.MQTT_ERR_NO_CONN,
            wait_for_publish=lambda timeout: self.events.append(("wait_for_publish", timeout)),
            is_published=lambda: True,
        )

    def receive(self, topic, data):
        payload = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.on_message(self, None, SimpleNamespace(topic=topic, payload=payload, retain=False))

    def bodies(self, topic):
        return [json.loads(payload) for name, payload, _, _ in self.published if name == topic]


class Harness:
    def __init__(self, config):
        self.now = 0.0
        self.seq = 0
        self.service = GatewayService(config, clock=lambda: self.now)
        self.local = self.service.local._client
        self.cloud = self.service.coreiot._client
        self.local.connect_ok()
        if config.coreiot_gateway_token:
            self.cloud.connect_ok()

    def tick(self, now):
        self.now = now
        self.service._tick()

    def sensor(self, smoke=100, *, boot="7ab032cf", seq=None, ms=None, aht_ms=None, temp=42.5):
        self.seq += 1
        if ms is None:
            ms = int(self.now * 1000)
        fire = {"v": 1, "boot": boot, "seq": self.seq if seq is None else seq, "ms": ms}
        fire["smokeFault" if isinstance(smoke, str) else "smoke"] = smoke
        payload = {"Fire": fire}
        if temp is not None:
            fire["ahtMs"] = ms if aht_ms is None else aht_ms
            payload.update(TempUnit="C", AHT2X={"Temperature": temp, "Humidity": 55.0})
        self.local.receive(TOPIC_NODE1_SENSOR, payload)

    def node2(self, buzzer=False, led=False, muted=False, status=None, dismissed=False):
        self.local.receive(TOPIC_NODE2_STATE, {
            "buzzerStatus": buzzer, "ledStatus": led, "muted": muted,
            "fireStatus": status or ("FIRE_ALARM" if buzzer or led else "NORMAL"), "gatewayOnline": True,
            "dismissed": dismissed,
        })

    def presence(self, online):
        self.local.receive(TOPIC_NODE2_STATUS, b"online" if online else b"offline")

    def rpc(self, rpc_id, method, params):
        self.cloud.receive(TOPIC_COREIOT_RPC, {
            "device": self.service.config.actuator_device_name,
            "data": {"id": rpc_id, "method": method, "params": params},
        })

    def alarm(self, rpc_id, active=True):
        self.rpc(rpc_id, "setAlarm", {"buzzerStatus": active, "ledStatus": active})

    def ack(self, command, **outputs):
        self.local.receive(TOPIC_NODE2_ACK, {"id": command["id"], "success": True, **outputs})

    @property
    def commands(self):
        return self.local.bodies(TOPIC_ACTUATOR_CMD)

    @property
    def replies(self):
        return {body["id"]: body["data"] for body in self.cloud.bodies(TOPIC_COREIOT_RPC)}

    @property
    def sensor_records(self):
        sensor = self.service.config.sensor_device_name
        records = [body[sensor][0]["values"] for body in self.cloud.bodies(TOPIC_COREIOT_TELEMETRY) if sensor in body]
        return [{key: value for key, value in record.items() if key != "sampleTs"} for record in records]

    @property
    def sensor_timestamps(self):
        sensor = self.service.config.sensor_device_name
        return [body[sensor][0]["values"].get("sampleTs")
                for body in self.cloud.bodies(TOPIC_COREIOT_TELEMETRY) if sensor in body]

    @property
    def sensor_attributes(self):
        sensor = self.service.config.sensor_device_name
        return [body[sensor] for body in self.cloud.bodies(TOPIC_COREIOT_ATTRIBUTES)
                if sensor in body and "tempValid" in body[sensor]]


@pytest.fixture
def fake_mqtt(monkeypatch):
    monkeypatch.setattr(mqtt, "Client", FakeMqtt)
    return FakeMqtt


@pytest.fixture
def config(tmp_path):
    with patch.dict(os.environ, {"COREIOT_GATEWAY_TOKEN": "fixture", "GATEWAY_STATE_FILE": str(tmp_path / "alarm.json")}, clear=True):
        return GatewayConfig.from_env()


@pytest.fixture
def gateway(fake_mqtt, config):
    return Harness(config)
