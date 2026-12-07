"""Simulated lab actuator; no physical hardware is controlled."""
import argparse
import getpass
import json
import paho.mqtt.client as mqtt

TELEMETRY_TOPIC = 'v1/devices/me/telemetry'
RPC_REQUEST_TOPIC = 'v1/devices/me/rpc/request/+'
RPC_RESPONSE_TOPIC = 'v1/devices/me/rpc/response/'


def apply_command(state, request):
    method = request.get('method')
    params = request.get('params')
    if method == 'setAlarm' and isinstance(params, dict) and all(
        type(params.get(key)) is bool for key in ('buzzerStatus', 'ledStatus')
    ):
        state.update({key: params[key] for key in ('buzzerStatus', 'ledStatus')})
    elif method == 'setBuzzer' and type(params) is bool:
        state['buzzerStatus'] = params
    else:
        return {'success': False, 'error': 'Invalid RPC command'}
    return {'success': True, **state}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='app.coreiot.io')
    parser.add_argument('--port', type=int, default=None)
    parser.add_argument('--tls', action='store_true')
    args = parser.parse_args()
    token = getpass.getpass('Enter actuator token: ').strip()
    if not token:
        parser.error('Token cannot be empty')
    state = {'buzzerStatus': False, 'ledStatus': False}
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(token)
    if args.tls:
        client.tls_set()

    def send_telemetry(c):
        result = c.publish(TELEMETRY_TOPIC, json.dumps(state), qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            print('Telemetry publish failed:', result.rc)
        else:
            print('Telemetry:', state, flush=True)

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print('Connection rejected:', reason_code, flush=True)
            return
        c.subscribe(RPC_REQUEST_TOPIC, qos=1)
        print('Connected to CoreIOT', flush=True)

    def on_subscribe(c, userdata, mid, reason_codes, properties):
        if any(code.is_failure for code in reason_codes):
            print('RPC subscription rejected:', reason_codes, flush=True)
            return
        print('Waiting for RPC commands...', flush=True)
        send_telemetry(c)

    def on_message(c, userdata, message):
        request_id = message.topic.rsplit('/', 1)[-1]
        try:
            request = json.loads(message.payload)
            if not isinstance(request, dict):
                raise ValueError('Expected an object')
            print('Received RPC:', request, flush=True)
            response = apply_command(state, request)
        except (ValueError, TypeError):
            response = {'success': False, 'error': 'Invalid JSON request'}
        if response['success']:
            send_telemetry(c)
        result = c.publish(RPC_RESPONSE_TOPIC + request_id, json.dumps(response), qos=1)
        print('RPC response:', response, 'publish_rc=', result.rc, flush=True)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.connect(args.host, args.port or (8883 if args.tls else 1883), 60)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print('\nSimulator stopped.')
    finally:
        client.disconnect()


if __name__ == '__main__':
    main()
