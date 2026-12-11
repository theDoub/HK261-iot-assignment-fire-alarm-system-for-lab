"""Local hardware simulator for Node 1 (Tasmota AM2301B) and Node 2 (YoloUNO)."""

from __future__ import annotations

import argparse
import json
import time

import paho.mqtt.client as mqtt

from config import (
    TOPIC_ACTUATOR_CMD,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_NODE1_LWT,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_ACK,
    TOPIC_NODE2_STATE,
    TOPIC_NODE2_STATUS,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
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
    }
    last_heartbeat = time.monotonic()

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id="sim-lab-nodes")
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
        if msg.topic == TOPIC_GATEWAY_HEARTBEAT:
            last_heartbeat = time.monotonic()
            return
        if msg.topic != TOPIC_ACTUATOR_CMD:
            return

        req = json.loads(msg.payload.decode("utf-8"))
        cmd_id = req.get("id")
        method = req.get("method")
        params = req.get("params")
        if method == "setAlarm" and isinstance(params, dict):
            state["buzzerStatus"] = bool(params["buzzerStatus"])
            state["ledStatus"] = bool(params["ledStatus"])
            state["muted"] = False
            state["fireStatus"] = "FIRE_ALARM" if (state["buzzerStatus"] or state["ledStatus"]) else "NORMAL"
        elif method == "setBuzzer" and isinstance(params, bool):
            state["buzzerStatus"] = params
            if not params and state["fireStatus"] == "FIRE_ALARM":
                state["muted"] = True
        else:
            c.publish(TOPIC_NODE2_ACK, json.dumps({"id": cmd_id, "success": False, "error": "Invalid RPC command"}))
            return

        publish_node2_state()
        ack = {
            "id": cmd_id,
            "success": True,
            "buzzerStatus": state["buzzerStatus"],
            "ledStatus": state["ledStatus"],
        }
        c.publish(TOPIC_NODE2_ACK, json.dumps(ack), qos=0, retain=False)
        print(f"[SIM] Applied {method} -> {ack}")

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
            publish_node2_state()
            print(f"[SIM] Published temp={args.temp}C smoke={state['smoke']}mV buzzer={state['buzzerStatus']}")
            time.sleep(5)
    except KeyboardInterrupt:
        print("\n[SIM] Stopping...")
    finally:
        client.publish(TOPIC_NODE1_LWT, "Offline", qos=0, retain=True)
        client.publish(TOPIC_NODE2_STATUS, "offline", qos=0, retain=True)
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
