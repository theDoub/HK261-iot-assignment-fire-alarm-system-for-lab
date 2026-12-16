"""Local hardware simulator for Node 1 (Tasmota AM2301B + SEN0570) and Node 2 (YoloUNO)."""

from __future__ import annotations

import argparse
import json
import logging
import ssl
import os
import time
from typing import Any
from uuid import uuid4

import paho.mqtt.client as mqtt

from config import (
    TOPIC_ACTUATOR_CMD,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_GATEWAY_LOCAL,
    TOPIC_NODE1_LWT,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
    TOPIC_NODE2_STATUS,
)
from parsers import SMOKE_CLIP_MV, is_valid_cmd_id, validate_rpc_command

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

    if method == "dismissAlarm":
        if state["fireStatus"] != "NORMAL":
            state["dismissed"] = True
        state.update(buzzerStatus=False, ledStatus=False, muted=False)
    elif method == "setAlarm":
        if params["buzzerStatus"] or params["ledStatus"]:
            state["dismissed"] = False
        state["buzzerStatus"] = params["buzzerStatus"]
        state["ledStatus"] = params["ledStatus"]
        state["muted"] = params.get("muted", False)
    else:
        if params:
            state["dismissed"] = False
        state["muted"] = not params and state["fireStatus"] == "FIRE_ALARM"
        state["buzzerStatus"] = params
    buzzer, led = state["buzzerStatus"], state["ledStatus"]
    state["fireStatus"] = "FIRE_ALARM" if buzzer or led else "NORMAL"
    return {"id": cmd_id, "success": True, "buzzerStatus": buzzer, "ledStatus": led}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("LOCAL_MQTT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.getenv("LOCAL_MQTT_PORT", "8883"))
    parser.add_argument("--username", default=os.getenv("LOCAL_MQTT_USERNAME", ""))
    parser.add_argument("--password", default=os.getenv("LOCAL_MQTT_PASSWORD", ""))
    parser.add_argument("--temp", type=float, default=28.0)
    parser.add_argument("--smoke", type=int, default=120)
    args = parser.parse_args()
    if not 0 < args.smoke < SMOKE_CLIP_MV:
        parser.error(f"--smoke must be 1..{SMOKE_CLIP_MV - 1} mV")

    boot = uuid4().hex[:8]
    started = time.monotonic()

    state = {
        "buzzerStatus": False,
        "ledStatus": False,
        "fireStatus": "NORMAL",
        "muted": False,
        "gatewayOnline": True,
        "cloudDetectionReady": False,
        "dismissed": False,
    }
    last_heartbeat = time.monotonic()
    last_cloud_heartbeat: float | None = None

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id="sim-lab-nodes")
    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)
    if args.username:
        client.username_pw_set(args.username, args.password or None)
    client.will_set(TOPIC_NODE2_STATUS, "offline", qos=0, retain=True)

    def publish_node2_state() -> None:
        now = time.monotonic()
        state["gatewayOnline"] = (now - last_heartbeat) <= 15.0
        # Mirrors Node 2: only the healthy cloud heartbeat carries cloud detection.
        state["cloudDetectionReady"] = (
            last_cloud_heartbeat is not None and now - last_cloud_heartbeat <= 15.0
        )
        client.publish(TOPIC_NODE2_STATE, json.dumps(state), qos=0, retain=False)

    def on_connect(c, userdata, flags, reason_code, properties) -> None:
        print(f"[SIM] Connected to Mosquitto {args.host}:{args.port} ({reason_code})")
        c.subscribe(TOPIC_ACTUATOR_CMD, qos=1)
        c.subscribe(TOPIC_GATEWAY_HEARTBEAT, qos=0)
        c.subscribe(TOPIC_GATEWAY_LOCAL, qos=0)
        c.publish(TOPIC_NODE1_LWT, "Online", qos=0, retain=True)
        c.publish(TOPIC_NODE2_STATUS, "online", qos=0, retain=True)
        publish_node2_state()

    def on_message(c, userdata, msg) -> None:
        nonlocal last_heartbeat, last_cloud_heartbeat
        try:
            if msg.topic in (TOPIC_GATEWAY_HEARTBEAT, TOPIC_GATEWAY_LOCAL):
                last_heartbeat = time.monotonic()
                if msg.topic == TOPIC_GATEWAY_HEARTBEAT:
                    last_cloud_heartbeat = last_heartbeat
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
            elapsed = int((time.monotonic() - started) * 1000)
            ms = elapsed % 2**32
            tasmota_msg = {
                "Fire": {"v": 1, "boot": boot, "seq": (elapsed // 1000 + 1) % 2**32, "ms": ms,
                         "smoke": args.smoke, "ahtMs": ms},
                "Time": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "AHT2X": {"Temperature": args.temp, "Humidity": 62.0},
                "TempUnit": "C",
            }
            client.publish(TOPIC_NODE1_SENSOR, json.dumps(tasmota_msg), qos=0, retain=False)
            publish_node2_state()
            print(f"[SIM] Published temp={args.temp}C smoke={args.smoke}mV buzzer={state['buzzerStatus']}")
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
