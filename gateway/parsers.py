"""Pure parsing and command-building helpers enforcing hardware MQTT contracts."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

from config import MAX_CMD_PAYLOAD_BYTES


def _is_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def is_valid_cmd_id(cmd_id: Any) -> bool:
    """Validate command id per Node 2 contract: 64-bit int or 1..32 printable ASCII."""
    if isinstance(cmd_id, bool):
        return False
    if isinstance(cmd_id, int):
        return -(2**63) <= cmd_id <= (2**64 - 1)
    if isinstance(cmd_id, str):
        return 1 <= len(cmd_id) <= 32 and all(0x20 <= ord(ch) <= 0x7E for ch in cmd_id)
    return False


@dataclass(frozen=True)
class TasmotaReading:
    temperature: float
    humidity: float | None = None


@dataclass(frozen=True)
class Node2State:
    smoke: float | None  # None when smoke == -1 (invalid ADC reading)
    raw_smoke: float
    buzzer_status: bool
    led_status: bool
    fire_status: str
    muted: bool
    gateway_online: bool
    # Unique per boot and ADC cycle; constant across actuator-only publishes.
    sample_id: str | None = None


@dataclass(frozen=True)
class Node2Ack:
    cmd_id: int | str | None
    success: bool
    buzzer_status: bool | None
    led_status: bool | None
    error: str | None = None


def parse_tasmota_sensor(raw_payload: bytes | str) -> TasmotaReading | None:
    """Parse Tasmota tele/lab_node1/SENSOR JSON.

    Contract:
    - TempUnit must be "C" (reject other units rather than converting silently).
    - Read Temperature (and optional Humidity) from the first dict other than
      "Global" that contains a numeric "Temperature" field.
    """
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    if data.get("TempUnit") != "C":
        return None

    for key, section in data.items():
        if key == "Global" or not isinstance(section, dict):
            continue
        temp = section.get("Temperature")
        if _is_number(temp):
            hum = section.get("Humidity")
            return TasmotaReading(
                temperature=float(temp),
                humidity=float(hum) if _is_number(hum) else None,
            )
    return None


def parse_node2_state(raw_payload: bytes | str) -> Node2State | None:
    """Parse Node 2 lab/node2/state JSON; treat smoke == -1 as invalid reading."""
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None

    raw_smoke = data.get("smoke")
    buzzer = data.get("buzzerStatus")
    led = data.get("ledStatus")
    fire_status = data.get("fireStatus")
    muted = data.get("muted")
    gateway_online = data.get("gatewayOnline")
    sample_id = data.get("sampleId")

    if not (_is_number(raw_smoke) and isinstance(buzzer, bool) and isinstance(led, bool)):
        return None
    if not (isinstance(fire_status, str) and isinstance(muted, bool) and isinstance(gateway_online, bool)):
        return None
    if not (sample_id is None or (isinstance(sample_id, str) and 1 <= len(sample_id) <= 64)):
        return None

    raw_smoke_val = float(raw_smoke)
    valid_smoke = None if raw_smoke_val < 0 else raw_smoke_val
    return Node2State(
        smoke=valid_smoke,
        raw_smoke=raw_smoke_val,
        buzzer_status=buzzer,
        led_status=led,
        fire_status=fire_status,
        muted=muted,
        gateway_online=gateway_online,
        sample_id=sample_id,
    )


def parse_node2_ack(raw_payload: bytes | str) -> Node2Ack | None:
    """Parse Node 2 lab/node2/ack JSON."""
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    success = data.get("success")
    if not isinstance(success, bool):
        return None

    buzzer = data.get("buzzerStatus")
    led = data.get("ledStatus")
    return Node2Ack(
        cmd_id=data.get("id"),
        success=success,
        buzzer_status=buzzer if isinstance(buzzer, bool) else None,
        led_status=led if isinstance(led, bool) else None,
        error=data.get("error") if isinstance(data.get("error"), str) else None,
    )


def is_valid_revision(revision: Any) -> bool:
    """Revisions are positive epoch milliseconds."""
    return type(revision) is int and revision > 0


def validate_rpc_command(method: Any, params: Any) -> tuple[bool, str | None]:
    """Validate supported actuator RPC methods and parameter shapes.

    Legacy ``setAlarm`` without ``muted``/``revision`` stays valid; a supplied value must be well
    formed, so old dashboards keep working beside the revisioned cloud command.
    """
    if method == "setAlarm":
        if (
            isinstance(params, dict)
            and isinstance(params.get("buzzerStatus"), bool)
            and isinstance(params.get("ledStatus"), bool)
            and isinstance(params.get("muted", False), bool)
            and (params.get("revision") is None or is_valid_revision(params.get("revision")))
        ):
            return True, None
        return False, "setAlarm requires boolean buzzerStatus, ledStatus, and optional muted/revision"

    if method == "setBuzzer":
        if isinstance(params, bool):
            return True, None
        return False, "setBuzzer requires boolean params"

    return False, f"Unsupported RPC method: {method}"


def build_actuator_command(cmd_id: int | str, method: str, params: Any) -> str:
    """Serialize a non-retained Node 2 command and enforce the < 512 byte limit."""
    if not is_valid_cmd_id(cmd_id):
        raise ValueError(f"Invalid command id: {cmd_id!r}")
    valid, err = validate_rpc_command(method, params)
    if not valid:
        raise ValueError(err or "Invalid RPC command")

    payload = json.dumps(
        {"id": cmd_id, "method": method, "params": params},
        separators=(",", ":"),
    )
    if len(payload.encode("utf-8")) > MAX_CMD_PAYLOAD_BYTES:
        raise ValueError(f"Command payload exceeds {MAX_CMD_PAYLOAD_BYTES} bytes")
    return payload
