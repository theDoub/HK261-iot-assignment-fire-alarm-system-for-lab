"""Check simulator MQTT behavior without running a broker or sleeping."""

import json
import ssl
import sys
from unittest.mock import Mock

import pytest

import simulator
from config import (
    TOPIC_ACTUATOR_CMD,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_GATEWAY_LOCAL,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
)
from parsers import parse_node2_state, parse_tasmota_sensor


@pytest.mark.parametrize("arguments,env_user,expected_credentials", [
    ([], "", None),
    ([], "env-user", ("env-user", "fixture-password")),
    (["--username", "flag-user", "--password", "flag-password"], "env-user", ("flag-user", "flag-password")),
])
def test_simulator_credentials_and_invalid_command_acks(
    fake_mqtt, monkeypatch, arguments, env_user, expected_credentials,
):
    transport = fake_mqtt()
    monkeypatch.setattr(simulator.mqtt, "Client", lambda **kwargs: transport)
    monkeypatch.setattr(sys, "argv", ["simulator.py", *arguments])
    monkeypatch.setenv("LOCAL_MQTT_USERNAME", env_user)
    monkeypatch.setenv("LOCAL_MQTT_PASSWORD", "fixture-password")
    monkeypatch.setattr(simulator.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    simulator.main()
    assert ("tls", {"cert_reqs": ssl.CERT_NONE}) in transport.events
    assert ("tls_insecure", True) in transport.events
    assert transport.credentials == expected_credentials
    payload, = transport.bodies(TOPIC_NODE1_SENSOR)
    reading = parse_tasmota_sensor(json.dumps(payload))
    assert reading.smoke == 120 and reading.temperature == 28.0 and reading.aht_ms == reading.ms
    assert all(not retain for topic, _, _, retain in transport.published if topic == TOPIC_NODE1_SENSOR)

    transport.connect_ok()
    transport.receive(TOPIC_ACTUATOR_CMD, b"{")
    transport.receive(TOPIC_ACTUATOR_CMD, [1, 2])
    transport.receive(TOPIC_ACTUATOR_CMD, {"id": 7, "method": "setAlarm", "params": {"buzzerStatus": True}})
    transport.receive(TOPIC_ACTUATOR_CMD, {"id": 8, "method": "setBuzzer", "params": False})
    reports = transport.bodies(TOPIC_NODE2_STATE)
    assert reports and all(parse_node2_state(json.dumps(report)) for report in reports)
    assert all({"smoke", "sampleId"}.isdisjoint(report) for report in reports)
    assert transport.bodies(TOPIC_NODE2_ACK) == [
        {"id": None, "success": False, "error": "Invalid JSON request"},
        {"id": None, "success": False, "error": "Invalid JSON request"},
        {"id": 7, "success": False, "error": "Invalid RPC command"},
        {"id": 8, "success": True, "buzzerStatus": False, "ledStatus": False},
    ]

    def report_after(topic):
        transport.receive(topic, b"1")
        transport.receive(TOPIC_ACTUATOR_CMD, {"id": 9, "method": "setBuzzer", "params": False})
        return transport.bodies(TOPIC_NODE2_STATE)[-1]

    assert transport.bodies(TOPIC_NODE2_STATE)[0]["cloudDetectionReady"] is False
    # A local-only heartbeat proves the gateway link but not cloud detection.
    assert report_after(TOPIC_GATEWAY_LOCAL)["gatewayOnline"] is True
    assert transport.bodies(TOPIC_NODE2_STATE)[-1]["cloudDetectionReady"] is False
    assert report_after(TOPIC_GATEWAY_HEARTBEAT)["gatewayOnline"] is True
    assert transport.bodies(TOPIC_NODE2_STATE)[-1]["cloudDetectionReady"] is True


def test_simulator_dismiss_and_rearm():
    state = {"buzzerStatus": True, "ledStatus": True, "fireStatus": "LOCAL_ALARM",
             "muted": False, "dismissed": False}
    def command(method, params):
        return simulator.apply_command(state, json.dumps({"id": 1, "method": method, "params": params}).encode())
    assert command("dismissAlarm", {})["success"] is True
    assert state == {"buzzerStatus": False, "ledStatus": False, "fireStatus": "NORMAL",
                     "muted": False, "dismissed": True}
    command("dismissAlarm", {})
    assert state["dismissed"] is True
    command("setAlarm", {"buzzerStatus": True, "ledStatus": True})
    assert state["dismissed"] is False
