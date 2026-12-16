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


FIRE = {"v": 1, "boot": "7ab032cf", "seq": 42, "ms": 42000, "smoke": 420}
AHT = {"Temperature": 31.4, "Humidity": 61.2}


def test_parse_tasmota_ignores_global_and_accepts_any_sensor_key() -> None:
    payload = {
        "Time": "2026-12-12T00:00:00",
        "Global": {"Temperature": 99.9, "Humidity": 99.9},
        "AHT2X-0x38": AHT, "TempUnit": "C", "Fire": dict(FIRE, ahtMs=40000),
    }
    assert parse_tasmota_sensor(json.dumps(payload)) == TasmotaReading(
        "7ab032cf", 42, 42000, 420, aht_ms=40000, temperature=31.4, humidity=61.2,
    )


@pytest.mark.parametrize("extra", [
    {}, {"TempUnit": "C", "Global": AHT}, {"TempUnit": "F", "AHT2X": AHT},
    {"TempUnit": "C", "AHT2X": {"Temperature": True, "Humidity": 55}},
    {"TempUnit": "C", "AHT2X": dict(AHT, Humidity=101)},
    *({"TempUnit": "C", "AHT2X": dict(AHT, Temperature=n)} for n in (float("nan"), float("inf"), 10**400)),
])
def test_bad_or_missing_aht_does_not_hide_smoke(extra):
    payload = {"Fire": dict(FIRE, ahtMs=40000), **extra}
    assert parse_tasmota_sensor(json.dumps(payload)) == TasmotaReading("7ab032cf", 42, 42000, 420)


@pytest.mark.parametrize("stamp", [None, True, 42001, 12000, -1, 2**32])
def test_temperature_requires_fresh_uint32_timestamp(stamp):
    fire = dict(FIRE)
    if stamp is not None:
        fire["ahtMs"] = stamp
    payload = {"Fire": fire, "TempUnit": "C", "AHT2X": AHT}
    assert parse_tasmota_sensor(json.dumps(payload)).temperature is None


@pytest.mark.parametrize("change", [
    {"v": True}, {"v": 1.0}, {"v": 2}, {"boot": "ABCDEFGH"}, {"boot": "abc"},
    {"ms": -1}, {"seq": 2**32}, {"seq": False}, {"smokeFault": "invalid"},
    *({"smoke": n} for n in (None, -1, 420.5, True, float("nan"), float("inf"), 10**400)),
])
def test_reject_malformed_fire(change):
    assert parse_tasmota_sensor(json.dumps({"Fire": dict(FIRE, **change)})) is None


@pytest.mark.parametrize("mv,valid", [(0, False), (1, True), (3099, True), (3100, False)])
def test_smoke_only_matches_sender_adc_limits(mv, valid):
    reading = parse_tasmota_sensor(json.dumps({"Fire": dict(FIRE, smoke=mv)}))
    if valid:
        assert reading == TasmotaReading("7ab032cf", 42, 42000, mv)
    else:
        assert reading is None


def test_no_fallback_for_missing_fire_or_missing_smoke_status():
    assert parse_tasmota_sensor(json.dumps({"TempUnit": "C", "AHT2X": AHT})) is None
    fire = dict(FIRE)
    del fire["smoke"]
    assert parse_tasmota_sensor(json.dumps({"Fire": fire, "smoke": 420})) is None
    assert parse_tasmota_sensor(json.dumps({"Fire": dict(fire, smokeFault="unknown")})) is None


def test_node2_requires_outputs_and_ignores_legacy_adc_fields():
    state = {
        "buzzerStatus": False, "ledStatus": False, "fireStatus": "NORMAL",
        "muted": False, "gatewayOnline": True,
    }
    parsed = parse_node2_state(json.dumps(state))
    assert parsed is not None
    assert parse_node2_state(json.dumps(dict(state, smoke=420, sampleId="old-7"))) == parsed
    assert parse_node2_state(json.dumps(dict(state, buzzerStatus=1))) is None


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


@pytest.mark.parametrize("value,expected", [(True, True), (False, False), (1, None), ("yes", None)])
def test_board_cloud_detection_ready_is_strictly_optional(value, expected):
    state = {"buzzerStatus": False, "ledStatus": False, "fireStatus": "NORMAL",
             "muted": False, "gatewayOnline": True, "cloudDetectionReady": value}
    assert parse_node2_state(json.dumps(state)).cloud_detection_ready is expected
    state.pop("cloudDetectionReady")
    assert parse_node2_state(json.dumps(state)).cloud_detection_ready is None


def test_dismiss_command_and_board_flag():
    assert validate_rpc_command("dismissAlarm", {}) == (True, None)
    assert validate_rpc_command("dismissAlarm", False)[0] is False
    state = {"buzzerStatus": False, "ledStatus": False, "fireStatus": "NORMAL",
             "muted": False, "gatewayOnline": True}
    assert parse_node2_state(json.dumps(dict(state, dismissed=True))).dismissed is True
    assert parse_node2_state(json.dumps(dict(state, dismissed=1))).dismissed is False
    assert parse_node2_state(json.dumps(state)).dismissed is False
