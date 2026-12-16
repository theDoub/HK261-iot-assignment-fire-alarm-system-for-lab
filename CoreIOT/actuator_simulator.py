"""Simulated lab actuator; no physical hardware is controlled."""
import argparse
import getpass
import json
import sys
import paho.mqtt.client as mqtt

TELEMETRY_TOPIC = 'v1/devices/me/telemetry'
RPC_REQUEST_TOPIC = 'v1/devices/me/rpc/request/+'
RPC_RESPONSE_TOPIC = 'v1/devices/me/rpc/response/'
OUTPUT_KEYS = ('buzzerStatus', 'ledStatus')


def actuator_values(state):
    return {key: state[key] for key in OUTPUT_KEYS}


def apply_command(state, request):
    method = request.get('method')
    params = request.get('params')
    if method == 'setAlarm' and isinstance(params, dict) and all(
        type(params.get(key)) is bool for key in OUTPUT_KEYS
    ):
        if 'revision' in params:
            revision = params['revision']
            if type(revision) is not int or revision <= 0:
                return {'success': False, 'error': 'Invalid alarm revision'}
            if (params['buzzerStatus'] or params['ledStatus']) and revision <= state.get('_dismissed_revision', 0):
                return {'success': False, 'dismissed': True, 'revision': revision, 'error': 'Alarm already dismissed'}
            previous = state.get('_revision', 0)
            if revision < previous:
                return {'success': False, 'stale': True, 'error': 'Stale revision ignored'}
            if revision == previous:
                # A dashboard mute may have changed the outputs since the original RPC.
                return {'success': True, **actuator_values(state)}
            state['_revision'] = revision
        state.update(actuator_values(params))
    elif method == 'dismissAlarm' and isinstance(params, dict):
        if state.get('_revision', 0):
            state['_dismissed_revision'] = state['_revision']
        state.update(buzzerStatus=False, ledStatus=False)
    elif method == 'setBuzzer' and type(params) is bool:
        state['buzzerStatus'] = params
    else:
        return {'success': False, 'error': 'Invalid RPC command'}
    return {'success': True, **actuator_values(state)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='app.coreiot.io')
    parser.add_argument('--port', type=int, default=8883)
    args = parser.parse_args()
    token = getpass.getpass('Enter actuator token: ').strip()
    if not token:
        parser.error('Token cannot be empty')
    state = {'buzzerStatus': False, 'ledStatus': False}
    exit_code = 0
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(token)
    client.tls_set()

    def send_telemetry(c):
        values = actuator_values(state)
        result = c.publish(TELEMETRY_TOPIC, json.dumps(values), qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            print('Telemetry publish failed:', result.rc, flush=True)
        else:
            print('Telemetry:', values, flush=True)

    def on_connect(c, userdata, flags, reason_code, properties):
        nonlocal exit_code
        if reason_code.is_failure:
            print('Connection rejected:', reason_code, flush=True)
            exit_code = 1
            c.disconnect()
            return
        c.subscribe(RPC_REQUEST_TOPIC, qos=1)
        print('Connected to CoreIOT', flush=True)

    def on_subscribe(c, userdata, mid, reason_codes, properties):
        nonlocal exit_code
        if any(code.is_failure for code in reason_codes):
            print('RPC subscription rejected:', reason_codes, flush=True)
            exit_code = 1
            c.disconnect()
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
    try:
        client.connect(args.host, args.port, 60)
    except OSError as exc:
        print(f'Failed to connect to {args.host}:{args.port}: {exc}', file=sys.stderr)
        sys.exit(1)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print('\nSimulator stopped.')
    finally:
        client.disconnect()
    if exit_code:
        sys.exit(exit_code)


if __name__ == '__main__':
    main()
