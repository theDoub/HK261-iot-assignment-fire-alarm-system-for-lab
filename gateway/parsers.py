"""Pure parsing and command-building helpers enforcing hardware MQTT contracts."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from ipaddress import IPv4Address
from typing import Any

from config import MAX_CMD_PAYLOAD_BYTES

# FireBatch::add in hw/tasmota/patches/firealarm-node.patch flags ADC clipping here.
SMOKE_CLIP_MV = 3100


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
    boot: str
    seq: int
    ms: int
    smoke: int | None
    smoke_fault: str | None = None
    aht_ms: int | None = None
    temperature: float | None = None
    humidity: float | None = None


@dataclass(frozen=True)
class Node2State:
    buzzer_status: bool
    led_status: bool
    fire_status: str
    muted: bool
    gateway_online: bool
    dismissed: bool = False
    ip: str | None = None
    cloud_detection_ready: bool | None = None


@dataclass(frozen=True)
class Node2Ack:
    cmd_id: int | str | None
    success: bool
    buzzer_status: bool | None
    led_status: bool | None
    error: str | None = None


def _uint32(value: Any) -> bool:
    return type(value) is int and 0 <= value < 2**32


def parse_tasmota_sensor(raw_payload: bytes | str) -> TasmotaReading | None:
    """Parse the frozen Fire snapshot and its optional Celsius driver object."""
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None

    fire = data.get("Fire") if isinstance(data, dict) else None
    if not isinstance(fire, dict) or type(fire.get("v")) is not int or fire["v"] != 1:
        return None
    boot, seq, ms = fire.get("boot"), fire.get("seq"), fire.get("ms")
    if not isinstance(boot, str) or not re.fullmatch("[0-9a-f]{8}", boot) or not (_uint32(seq) and _uint32(ms)):
        return None

    smoke, fault = fire.get("smoke"), fire.get("smokeFault")
    if "smoke" in fire:
        if type(smoke) is not int or not 0 < smoke < SMOKE_CLIP_MV or "smokeFault" in fire:
            return None
    elif fault not in ("warming", "invalid", "saturated"):
        return None

    aht_ms = fire.get("ahtMs")
    if data.get("TempUnit") == "C" and _uint32(aht_ms) and (ms - aht_ms) % 2**32 < 30_000:
        for key, section in data.items():
            if key in ("Global", "Fire") or not isinstance(section, dict):
                continue
            temp, hum = section.get("Temperature"), section.get("Humidity")
            if _is_number(temp) and _is_number(hum) and 0 <= hum <= 100:
                return TasmotaReading(boot, seq, ms, smoke, fault, aht_ms, float(temp), float(hum))
    return TasmotaReading(boot, seq, ms, smoke, fault)


def _station_ip(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        address = IPv4Address(value)
    except ValueError:
        return None
    if address.is_unspecified or address.is_loopback or address.is_multicast or address.is_reserved:
        return None
    return str(address)


def parse_tasmota_ip(raw_payload: bytes | str) -> str | None:
    try:
        data = json.loads(raw_payload)
    except (ValueError, RecursionError):
        return None
    return _station_ip(data.get("IPAddress")) if isinstance(data, dict) else None


def _optional_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def parse_node2_state(raw_payload: bytes | str) -> Node2State | None:
    """Ignore legacy ADC fields and accept older boards without an IP address."""
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None

    buzzer = data.get("buzzerStatus")
    led = data.get("ledStatus")
    fire_status = data.get("fireStatus")
    muted = data.get("muted")
    gateway_online = data.get("gatewayOnline")

    if not (isinstance(buzzer, bool) and isinstance(led, bool)):
        return None
    if not (isinstance(fire_status, str) and isinstance(muted, bool) and isinstance(gateway_online, bool)):
        return None
    return Node2State(
        buzzer_status=buzzer,
        led_status=led,
        fire_status=fire_status,
        muted=muted,
        gateway_online=gateway_online,
        dismissed=data.get("dismissed") is True,
        ip=_station_ip(data.get("ip")),
        cloud_detection_ready=_optional_bool(data.get("cloudDetectionReady")),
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

    if method == "dismissAlarm":
        return (True, None) if isinstance(params, dict) else (False, "dismissAlarm requires object params")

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
