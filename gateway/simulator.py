"""Local hardware simulator for Node 1 (Tasmota AM2301B) and Node 2 (YoloUNO)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from itertools import count
from typing import Any
from uuid import uuid4

import paho.mqtt.client as mqtt

from config import (
    DEFAULT_LOCAL_CA,
    TOPIC_ACTUATOR_CMD,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_NODE1_LWT,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
    TOPIC_NODE2_STATUS,
)
from parsers import is_valid_cmd_id, validate_rpc_command

logger = logging.getLogger("gateway.simulator")


def apply_command(state: dict[str, Any], payload: bytes) -> dict[str, Any]:
    try:
        request = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        request = None
    if not isinstance(request, dict):
        return {"id": None, "success": False, "error": "Invalid JSON request"}

    cmd_id = request.get("id")
    id_ok = "id" not in request or is_valid_cmd_id(cmd_id)
    method, params = request.get("method"), request.get("params")
    valid, _ = validate_rpc_command(method, params)
    if not id_ok or not valid:
        return {"id": cmd_id if id_ok else None, "success": False, "error": "Invalid RPC command"}

    if method == "setAlarm":
        state["buzzerStatus"] = params["buzzerStatus"]
        state["ledStatus"] = params["ledStatus"]
        state["muted"] = params.get("muted", False)
    else:
        state["muted"] = not params and state["fireStatus"] == "FIRE_ALARM"
        state["buzzerStatus"] = params
    buzzer, led = state["buzzerStatus"], state["ledStatus"]
    state["fireStatus"] = "FIRE_ALARM" if buzzer or led else "NORMAL"
    return {"id": cmd_id, "success": True, "buzzerStatus": buzzer, "ledStatus": led}


# Monotonic boot id shared by every sample of this run.
BOOT_ID = uuid4().hex[:8]
_cycle = count()


def next_sample_id() -> str:
    """New id for a fresh ADC cycle; state republished between cycles reuses `state["sampleId"]`."""
    return f"{BOOT_ID}-{next(_cycle)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("LOCAL_MQTT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.getenv("LOCAL_MQTT_PORT", "8883"))
    parser.add_argument("--cafile", default=os.getenv("LOCAL_MQTT_CA_FILE", DEFAULT_LOCAL_CA))
    parser.add_argument("--username", default=os.getenv("LOCAL_MQTT_USERNAME", ""))
    parser.add_argument("--password", default=os.getenv("LOCAL_MQTT_PASSWORD", ""))
    parser.add_argument("--temp", type=float, default=28.0)
    parser.add_argument("--smoke", type=float, default=120.0)
    args = parser.parse_args()

    state = {
        "smoke": args.smoke,
        "buzzerStatus": False,
        "ledStatus": False,
        "fireStatus": "NORMAL",
        "muted": False,
        "gatewayOnline": True,
        "sampleId": next_sample_id(),
    }
    last_heartbeat = time.monotonic()

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id="sim-lab-nodes")
    client.tls_set(ca_certs=args.cafile)
    if args.username:
        client.username_pw_set(args.username, args.password or None)
    client.will_set(TOPIC_NODE2_STATUS, "offline", qos=0, retain=True)

    def publish_node2_state() -> None:
        state["gatewayOnline"] = (time.monotonic() - last_heartbeat) <= 15.0
        client.publish(TOPIC_NODE2_STATE, json.dumps(state), qos=0, retain=False)

    def on_connect(c, userdata, flags, reason_code, properties) -> None:
        print(f"[SIM] Connected to Mosquitto {args.host}:{args.port} ({reason_code})")
        c.subscribe(TOPIC_ACTUATOR_CMD, qos=1)
        c.subscribe(TOPIC_GATEWAY_HEARTBEAT, qos=0)
        c.publish(TOPIC_NODE1_LWT, "Online", qos=0, retain=True)
        c.publish(TOPIC_NODE2_STATUS, "online", qos=0, retain=True)
        publish_node2_state()

    def on_message(c, userdata, msg) -> None:
        nonlocal last_heartbeat
        try:
            if msg.topic == TOPIC_GATEWAY_HEARTBEAT:
                last_heartbeat = time.monotonic()
            elif msg.topic == TOPIC_ACTUATOR_CMD:
                ack = apply_command(state, msg.payload)
                if ack["success"]:
                    publish_node2_state()
                c.publish(TOPIC_NODE2_ACK, json.dumps(ack), qos=0, retain=False)
                print(f"[SIM] Actuator ACK: {ack}")
        except Exception:
            logger.exception("Error handling simulator MQTT message")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()

    try:
        while True:
            tasmota_msg = {
                "Time": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "AHT2X": {"Temperature": args.temp, "Humidity": 62.0},
                "TempUnit": "C",
            }
            client.publish(TOPIC_NODE1_SENSOR, json.dumps(tasmota_msg), qos=0, retain=False)
            state["sampleId"] = next_sample_id()
            publish_node2_state()
            print(f"[SIM] Published temp={args.temp}C smoke={state['smoke']}mV buzzer={state['buzzerStatus']}")
            time.sleep(5)
    except KeyboardInterrupt:
        print("\n[SIM] Stopping...")
    finally:
        client.publish(TOPIC_NODE1_LWT, "Offline", qos=0, retain=True)
        client.publish(TOPIC_NODE2_STATUS, "offline", qos=0, retain=True)
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
