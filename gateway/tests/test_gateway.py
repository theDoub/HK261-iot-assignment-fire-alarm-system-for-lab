"""Unit tests for the gateway's board message contracts."""

from __future__ import annotations

import json

import pytest

from config import MAX_CMD_PAYLOAD_BYTES
from parsers import (
    TasmotaReading,
    build_actuator_command,
    parse_node2_ack,
    parse_node2_state,
    parse_tasmota_sensor,
    validate_rpc_command,
)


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


@pytest.mark.parametrize("bad_number", [float("nan"), float("inf"), 10**400])
def test_sensors_reject_values_that_cannot_be_forwarded_as_finite_numbers(bad_number) -> None:
    assert parse_tasmota_sensor(json.dumps({"AHT2X": {"Temperature": bad_number}, "TempUnit": "C"})) is None
    assert parse_node2_state(json.dumps({
        "smoke": bad_number, "buzzerStatus": False, "ledStatus": False,
        "fireStatus": "NORMAL", "muted": False, "gatewayOnline": True,
    })) is None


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


def test_parse_node2_ack() -> None:
    ack = parse_node2_ack(
        json.dumps({"id": 17, "success": True, "buzzerStatus": False, "ledStatus": True})
    )
    assert ack is not None
    assert ack.cmd_id == 17
    assert ack.success is True
    assert ack.buzzer_status is False
    assert ack.led_status is True

def test_parse_node2_state_carries_optional_sample_id() -> None:
    base = {
        "smoke": 420, "buzzerStatus": False, "ledStatus": False,
        "fireStatus": "NORMAL", "muted": False, "gatewayOnline": True,
    }
    assert parse_node2_state(json.dumps(base)).sample_id is None
    assert parse_node2_state(json.dumps({**base, "sampleId": "a1b2-7"})).sample_id == "a1b2-7"
    assert parse_node2_state(json.dumps({**base, "sampleId": ""})) is None
    assert parse_node2_state(json.dumps({**base, "sampleId": 7})) is None


def test_validate_rpc_command_accepts_legacy_muted_and_revision() -> None:
    assert validate_rpc_command("setAlarm", {"buzzerStatus": True, "ledStatus": False}) == (True, None)
    assert validate_rpc_command(
        "setAlarm", {"buzzerStatus": True, "ledStatus": False, "muted": True, "revision": 1_700_000_000_000},
    ) == (True, None)
    assert validate_rpc_command("setBuzzer", False) == (True, None)
    assert validate_rpc_command(
        "setAlarm", {"buzzerStatus": True, "ledStatus": False, "revision": 0},
    )[0] is False
    assert validate_rpc_command(
        "setAlarm", {"buzzerStatus": True, "ledStatus": False, "muted": "yes"},
    )[0] is False
