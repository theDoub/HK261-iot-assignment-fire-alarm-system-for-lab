"""Simulated laptop gateway for CoreIOT gateway mode; no physical hardware is controlled.

Connects with the Gateway device token, attaches Fire_Sensor_Test and Fire_Actuator_Test
through the Gateway MQTT API (v1/gateway/*), answers actuator RPCs (setAlarm, setBuzzer)
like actuator_simulator.py, and replays the sensor test sequence from sensor_test.py.
The sequence sends the raw smoke=-1 sentinel on purpose to exercise the rule chain's
defensive handling; the real gateway omits it.
"""
import argparse
import getpass
import json
import sys
import threading
import time

import paho.mqtt.client as mqtt

from actuator_simulator import actuator_values, apply_command
from sensor_test import build_payload, run_sequence

SENSOR_DEVICE = 'Fire_Sensor_Test'
ACTUATOR_DEVICE = 'Fire_Actuator_Test'
CONNECT_TOPIC = 'v1/gateway/connect'
DISCONNECT_TOPIC = 'v1/gateway/disconnect'
TELEMETRY_TOPIC = 'v1/gateway/telemetry'
RPC_TOPIC = 'v1/gateway/rpc'
PUBLISH_TIMEOUT_S = 10
READY_TIMEOUT_S = 15


def telemetry_message(device, values):
    return {device: [{'ts': int(time.time() * 1000), 'values': values}]}


def handle_rpc(state, message):
    """Apply one v1/gateway/rpc request; return (reply, state_changed), or None to ignore it."""
    # Replies carry a top-level id; a plain broker echoes them back on the shared topic.
    if not isinstance(message, dict) or 'id' in message:
        return None
    device = message.get('device')
    request = message.get('data')
    if not isinstance(request, dict):
        return None
    if device == ACTUATOR_DEVICE:
        response = apply_command(state, request)
    else:
        response = {'success': False, 'error': 'Device does not accept RPC'}
    return {'device': device, 'id': request.get('id'), 'data': response}, response['success']


class GatewaySimulator:
    def __init__(self, token):
        self.state = {'buzzerStatus': False, 'ledStatus': False}
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.error = None
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.username_pw_set(token)
        self.client.tls_set()
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_message = self._on_message

    def _publish(self, topic, payload):
        # Called from paho callbacks too, so it never waits for the broker and never raises.
        info = self.client.publish(topic, json.dumps(payload), qos=1)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            print(f'Publish to {topic} failed: {mqtt.error_string(info.rc)}', flush=True)
        return info

    def _fail(self, text):
        self.error = text
        print(text, flush=True)
        self.client.disconnect()
        self.ready.set()

    def _send_actuator_state(self):
        with self.lock:
            values = actuator_values(self.state)
        self._publish(TELEMETRY_TOPIC, telemetry_message(ACTUATOR_DEVICE, values))
        print('Actuator telemetry:', values, flush=True)

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._fail(f'Connection rejected: {reason_code}')
            return
        client.subscribe(RPC_TOPIC, qos=1)

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties):
        if any(code.is_failure for code in reason_codes):
            self._fail(f'RPC subscription rejected: {reason_codes}')
            return
        # Runs again after every reconnect, so both devices are re-attached for RPC delivery.
        for device in (SENSOR_DEVICE, ACTUATOR_DEVICE):
            self._publish(CONNECT_TOPIC, {'device': device})
        self._send_actuator_state()
        print(f'Gateway connected; {SENSOR_DEVICE} and {ACTUATOR_DEVICE} attached', flush=True)
        self.ready.set()

    def _on_message(self, client, userdata, message):
        try:
            payload = json.loads(message.payload)
        except ValueError:
            print('Ignored non-JSON RPC message', flush=True)
            return
        with self.lock:
            result = handle_rpc(self.state, payload)
            revision = self.state.get('_dismissed_revision')
        if result is None:
            return
        reply, changed = result
        print('Received RPC:', payload, flush=True)
        # Same order as the firmware: new state first, then the RPC reply.
        if changed:
            self._send_actuator_state()
        if revision and ((changed and payload['data'].get('method') == 'dismissAlarm')
                         or reply['data'].get('dismissed')):
            self._publish(TELEMETRY_TOPIC, telemetry_message(SENSOR_DEVICE, {'dismissedRevision': revision}))
        self._publish(RPC_TOPIC, reply)
        print('RPC response:', reply, flush=True)

    def send_sensor(self, temperature=None, smoke=None):
        values = build_payload(temperature=temperature, smoke=smoke)
        info = self._publish(TELEMETRY_TOPIC, telemetry_message(SENSOR_DEVICE, values))
        try:
            info.wait_for_publish(PUBLISH_TIMEOUT_S)
            published = info.is_published()
        except (RuntimeError, ValueError):
            published = False
        if not published:
            raise RuntimeError(f'{SENSOR_DEVICE} telemetry was not acknowledged within {PUBLISH_TIMEOUT_S} s')
        print(f'Sent {SENSOR_DEVICE}: {values}', flush=True)

    def close(self):
        if self.client.is_connected():
            for device in (SENSOR_DEVICE, ACTUATOR_DEVICE):
                info = self._publish(DISCONNECT_TOPIC, {'device': device})
                try:
                    info.wait_for_publish(PUBLISH_TIMEOUT_S)
                except (RuntimeError, ValueError):
                    pass
        self.client.disconnect()
        self.client.loop_stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='app.coreiot.io')
    parser.add_argument('--port', type=int, default=8883)
    parser.add_argument('--manual', action='store_true', help='Pause for manual verification at each step')
    parser.add_argument('--delay', type=float, default=5.0, help='Seconds between steps in timed mode')
    args = parser.parse_args()

    token = getpass.getpass('Enter gateway device access token: ').strip()
    if not token:
        parser.error('Token cannot be empty')

    sim = GatewaySimulator(token)
    port = args.port
    try:
        sim.client.connect(args.host, port, 60)
    except OSError as exc:
        print(f'Failed to connect to {args.host}:{port}: {exc}', file=sys.stderr)
        sys.exit(1)
    sim.client.loop_start()

    exit_code = 0
    try:
        if not sim.ready.wait(READY_TIMEOUT_S):
            raise RuntimeError(f'No MQTT session with {args.host}:{port} within {READY_TIMEOUT_S} s')
        if sim.error:
            raise RuntimeError(sim.error)
        run_sequence(sim.send_sensor, args.manual, args.delay)
    except RuntimeError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        exit_code = 1
    except KeyboardInterrupt:
        print('\nTest sequence cancelled.')
        exit_code = 130
    finally:
        sim.close()
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
