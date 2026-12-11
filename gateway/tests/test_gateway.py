"""Unit tests for T08 Local IoT Gateway parsers, state aggregation, faults, and replay."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import MAX_CMD_PAYLOAD_BYTES  # noqa: E402
from parsers import (  # noqa: E402
    Node2State,
    TasmotaReading,
    build_actuator_command,
    parse_node2_ack,
    parse_node2_state,
    parse_tasmota_sensor,
)
from state import GatewayState  # noqa: E402


def test_parse_tasmota_ignores_global_and_accepts_any_sensor_key() -> None:
    payload = json.dumps(
        {
            "Time": "2026-12-12T00:00:00",
            "Global": {"Temperature": 99.9, "Humidity": 99.9},
            "AHT2X-0x38": {"Temperature": 31.4, "Humidity": 61.2},
            "TempUnit": "C",
        }
    )
    reading = parse_tasmota_sensor(payload)
    assert reading == TasmotaReading(temperature=31.4, humidity=61.2)


def test_parse_tasmota_rejects_non_celsius_and_missing_temp() -> None:
    bad_unit = json.dumps({"AHT2X": {"Temperature": 80.0}, "TempUnit": "F"})
    assert parse_tasmota_sensor(bad_unit) is None

    global_only = json.dumps({"Global": {"Temperature": 25.0}, "TempUnit": "C"})
    assert parse_tasmota_sensor(global_only) is None


def test_parse_node2_state_treats_negative_smoke_as_invalid() -> None:
    payload = json.dumps(
        {
            "smoke": -1,
            "buzzerStatus": False,
            "ledStatus": False,
            "fireStatus": "NORMAL",
            "muted": False,
            "gatewayOnline": True,
        }
    )
    parsed = parse_node2_state(payload)
    assert parsed is not None
    assert parsed.smoke is None
    assert parsed.raw_smoke == -1.0


def test_aggregation_requires_fresh_temp_and_valid_smoke() -> None:
    state = GatewayState(temp_fault_timeout_sec=30.0)
    state.update_node1_reading(TasmotaReading(temperature=42.5, humidity=55.0), now=100.0)
    state.update_node2_state(
        Node2State(
            smoke=450.0,
            raw_smoke=450.0,
            buzzer_status=False,
            led_status=False,
            fire_status="NORMAL",
            muted=False,
            gateway_online=True,
        ),
        now=101.0,
    )

    assert state.get_aggregated_sensor_telemetry(now=110.0) == {
        "temperature": 42.5,
        "smoke": 450.0,
        "humidity": 55.0,
    }

    # After > 30s without Node 1 reading, fault triggers and stale temp is not sent
    is_fault, changed = state.evaluate_temp_fault(now=131.0)
    assert is_fault is True
    assert changed is True
    assert state.get_aggregated_sensor_telemetry(now=131.0) is None
    assert state.snapshot(now=131.0)["node1"]["temperature"] is None

    # Recovery clears fault automatically upon valid reading arrival
    state.update_node1_reading(TasmotaReading(temperature=29.0), now=132.0)
    assert state.snapshot(now=132.0)["node1"]["sensorFault"] is False
    is_fault, changed = state.evaluate_temp_fault(now=132.0)
    assert is_fault is False
    assert changed is False


def test_build_actuator_command_enforces_contract_and_size() -> None:
    cmd = build_actuator_command(17, "setAlarm", {"buzzerStatus": True, "ledStatus": True})
    assert len(cmd.encode("utf-8")) <= MAX_CMD_PAYLOAD_BYTES
    assert json.loads(cmd) == {
        "id": 17,
        "method": "setAlarm",
        "params": {"buzzerStatus": True, "ledStatus": True},
    }

    with pytest.raises(ValueError):
        build_actuator_command("x" * 33, "setBuzzer", False)

    with pytest.raises(ValueError):
        build_actuator_command(1, "explode", {})


def test_replay_restores_alarm_and_mute_state_on_node2_reconnect() -> None:
    state = GatewayState()
    state.record_forwarded_command("setAlarm", {"buzzerStatus": True, "ledStatus": True})
    state.record_forwarded_command("setBuzzer", False)

    # Node 2 goes offline then comes back online
    assert state.update_node2_status("offline") is False
    assert state.update_node2_status("online") is True

    replay = state.get_replay_commands()
    assert replay == [
        ("setAlarm", {"buzzerStatus": True, "ledStatus": True}),
        ("setBuzzer", False),
    ]


def test_parse_node2_ack() -> None:
    ack = parse_node2_ack(
        json.dumps({"id": 17, "success": True, "buzzerStatus": False, "ledStatus": True})
    )
    assert ack is not None
    assert ack.cmd_id == 17
    assert ack.success is True
    assert ack.buzzer_status is False
    assert ack.led_status is True
