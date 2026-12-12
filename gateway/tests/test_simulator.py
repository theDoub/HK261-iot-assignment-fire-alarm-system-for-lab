"""Check simulator MQTT behavior without running a broker or sleeping."""

import sys
from unittest.mock import Mock

import pytest

import simulator
from config import TOPIC_ACTUATOR_CMD, TOPIC_NODE2_ACK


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
    assert transport.credentials == expected_credentials

    transport.connect_ok()
    transport.receive(TOPIC_ACTUATOR_CMD, b"{")
    transport.receive(TOPIC_ACTUATOR_CMD, [1, 2])
    transport.receive(TOPIC_ACTUATOR_CMD, {"id": 7, "method": "setAlarm", "params": {"buzzerStatus": True}})
    transport.receive(TOPIC_ACTUATOR_CMD, {"id": 8, "method": "setBuzzer", "params": False})
    assert transport.bodies(TOPIC_NODE2_ACK) == [
        {"id": None, "success": False, "error": "Invalid JSON request"},
        {"id": None, "success": False, "error": "Invalid JSON request"},
        {"id": 7, "success": False, "error": "Invalid RPC command"},
        {"id": 8, "success": True, "buzzerStatus": False, "ledStatus": False},
    ]
