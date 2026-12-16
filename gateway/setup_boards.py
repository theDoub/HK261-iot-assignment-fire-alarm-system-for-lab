"""Provision the fire-alarm boards through their setup Wi-Fi portals."""

import argparse
import getpass
import ipaddress
import json
import os
import re
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import paho.mqtt.client as mqtt
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
AP = 'http://192.168.4.1'
TOPIC = 'tele/lab_node1/LWT'


def valid_field(field, value):
    if '\0' in value:
        return False
    size = len(value.encode('utf-8'))
    if field == 'ssid':
        return 1 <= size <= 32
    if field == 'wpass':
        return size == 0 or 8 <= size <= 63
    if field == 'host':
        try:
            ip = ipaddress.IPv4Address(value)
            return not (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_reserved)
        except ValueError:
            return False
    return 1 <= size <= (32 if field == 'user' else 64)


def hotspot_default(path=ROOT / 'tls' / 'hotspot.conf'):
    try:
        for line in path.read_text().splitlines():
            match = re.fullmatch(r'\s*listener\s+8883\s+(\S+)\s*(?:#.*)?', line)
            if match and valid_field('host', match.group(1)):
                return match.group(1)
    except OSError:
        pass
    return ''


def http(method, url, data=None):
    body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    req = Request(url, data=body, method=method, headers={'Content-Type': 'application/json'} if body is not None else {})
    try:
        with urlopen(req, timeout=3) as response:
            raw = response.read()
            status = response.status
    except HTTPError as exc:
        status, raw = exc.code, exc.read()
    try:
        return status, json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return status, {}


def mqtt_check(host, port, user, password, topic=None, timeout=5, *, payload_test=None):
    """Check login or a topic payload. A custom predicate only sees live messages."""
    state = {'result': None}
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(user, password)
    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)
    client.connect_timeout = min(3, timeout)

    def connected(c, _userdata, _flags, reason, _properties):
        if reason.is_failure:
            state['result'] = 'rejected'
        elif topic:
            c.subscribe(topic)
        else:
            state['result'] = 'ok'

    def message(_client, _userdata, msg):
        if msg.topic != topic:
            return
        matches = (msg.payload == b'Online' if payload_test is None
                   else not msg.retain and payload_test(msg.payload))
        if matches:
            state['result'] = 'ok'

    client.on_connect = connected
    client.on_message = message
    try:
        end = time.monotonic() + timeout
        client.connect(host, port, keepalive=10)
        while state['result'] is None:
            remaining = end - time.monotonic()
            if remaining <= 0 or client.loop(timeout=min(1, remaining)) != mqtt.MQTT_ERR_SUCCESS:
                break
        return state['result'] or 'unreachable'
    except (OSError, ValueError, ssl.SSLError):
        return 'unreachable'
    finally:
        client.disconnect()


class Setup:
    def __init__(self, ask=input, secret=getpass.getpass, request=http, sleep=time.sleep, check=mqtt_check):
        self.ask, self.secret, self.request, self.sleep, self.check = ask, secret, request, sleep, check
        self.settings = {}

    def choice(self, prompt, choices, default=None):
        while True:
            answer = self.ask(prompt).strip().lower() or default
            if answer in choices:
                return answer
            print('Choose ' + ', '.join(choices) + '.')

    def field(self, name, label, default=''):
        while True:
            value = self.ask(f'{label}' + (f' [{default}]' if default else '') + ': ') or default
            if valid_field(name, value):
                return value
            print('Invalid value; check the field length or address and try again.')

    def password(self, name, label):
        while True:
            first = self.secret(f'{label}: ')
            second = self.secret(f'Confirm {label}: ')
            if first == second and valid_field(name, first):
                return first
            print('Values did not match or have an invalid length; try again.')

    def wifi(self):
        self.settings['ssid'] = self.field('ssid', 'Hotspot SSID')
        self.settings['wpass'] = self.password('wpass', 'Wi-Fi password')

    def credentials(self, board):
        self.settings['user'] = self.field('user', f'{board} MQTT username', board)
        self.settings['mpass'] = self.password('mpass', f'{board} MQTT password')

    def identify(self, board, body):
        role, board_id = body.get('role'), body.get('id')
        if role not in ('node1', 'node2') or not isinstance(board_id, str) or not re.fullmatch(r'[0-9a-f]{6}', board_id):
            print(f'Wrong board: connected to an unrecognized portal; expected {board}. '
                  'Firmware without role and id in /api/setup-status must be reflashed.')
            return False
        name = f'FireAlarm-{role.capitalize()}-{board_id}'
        if role != board:
            print(f'Wrong board: connected to {name}; expected {board}.')
            return False
        print(f'Connected to {name}')
        return True

    def reask_error(self, error, board):
        # Only display known firmware strings, never untrusted reflected data.
        fields = {'ssid must be 1-32 chars': 'ssid',
                  'wifi password must be empty or 8-63 chars': 'wpass',
                  'host must be 1-63 chars': 'host',
                  'host must not contain whitespace': 'host',
                  'username must be 1-32 chars': 'user',
                  'mqtt password must be 1-64 chars': 'mpass'}
        fields.update({f'{kind} {name}': name for kind in ('missing', 'invalid')
                       for name in ('ssid', 'wpass', 'host', 'user', 'mpass')})
        field = fields.get(error)
        print('Firmware error: ' + (error if field else 'invalid configuration'))
        if field == 'ssid':
            self.settings[field] = self.field(field, 'Hotspot SSID')
        elif field == 'wpass':
            self.settings[field] = self.password(field, 'Wi-Fi password')
        elif field == 'host':
            self.settings[field] = self.field(field, 'Broker host')
        elif field == 'user':
            self.settings[field] = self.field(field, f'{board} MQTT username', board)
        elif field == 'mpass':
            self.settings[field] = self.password(field, f'{board} MQTT password')
        else:
            self.wifi()
            self.settings['host'] = self.field('host', 'Broker host')
            self.credentials(board)

    def provision(self, board):
        print(f'Join the open Wi-Fi FireAlarm-{board.capitalize()}-xxxxxx. If needed, select Reconfigure (AP mode) on the running board.')
        while True:
            self.ask('Press Enter when connected: ')
            try:
                status, body = self.request('GET', AP + '/api/setup-status')
                if status == 200 and self.identify(board, body):
                    break
            except (OSError, URLError):
                pass
            if self.choice('Portal unavailable. Retry or abort? [retry/abort]: ', ('retry', 'abort')) == 'abort':
                return None
        while True:
            try:
                status, body = self.request('POST', AP + '/api/config', self.settings)
            except (OSError, URLError):
                print('Configuration request failed; provisioning stopped.')
                return None
            if status == 400:
                self.reask_error(str(body.get('error', '')), board)
                continue
            if status != 200:
                print(f'Configuration failed (HTTP {status}).')
                return None
            elapsed = 0
            while elapsed <= 25:
                try:
                    status, body = self.request('GET', AP + '/api/setup-status')
                except (OSError, URLError):
                    self.ask('Connection lost. Rejoin the setup AP and press Enter: ')
                    continue
                if status != 200:
                    print('Could not read Wi-Fi test status.')
                    return None
                if body.get('wifi') == 'ok':
                    try:
                        ip = str(ipaddress.IPv4Address(body.get('ip', '')))
                        break
                    except (ValueError, TypeError):
                        print('Board returned an invalid IP address.')
                        return None
                if body.get('wifi') == 'fail':
                    ip = None
                    break
                self.sleep(2)
                elapsed += 2
            else:
                ip = None
            if not ip:
                if self.choice('Wi-Fi test failed or timed out. Retry or abort? [retry/abort]: ', ('retry', 'abort')) == 'abort':
                    return None
                self.wifi()
                continue
            try:
                status, body = self.request('POST', AP + '/api/production', {})
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, EOFError):
                return ip
            except URLError as exc:
                if isinstance(exc.reason, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, EOFError)):
                    return ip
                print('Production request failed; activation is uncertain.')
                return None
            except OSError:
                print('Production request failed; activation is uncertain.')
                return None
            if status == 200 and body.get('rebooting') is True:
                return ip
            if status == 409 and self.choice('Tested link dropped. Retry configuration or abort? [retry/abort]: ', ('retry', 'abort')) == 'retry':
                continue
            print(f'Production activation failed (HTTP {status}).')
            return None

    def verify(self, board, ip, host, port, login, password):
        web_ok = False
        mqtt_ok = None if board == 'node1' and not (login and password) else False
        node2_status = None
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                status, data = self.request('GET', f'http://{ip}/' + ('api/status' if board == 'node2' else ''))
                if status == 200:
                    web_ok = True
                    if board == 'node2':
                        mqtt_state = data.get('mqttConnected') is True
                        link_state = data.get('linkFault') is True
                        try:
                            reported_ip = str(ipaddress.IPv4Address(data.get('ip', '')))
                        except (ValueError, TypeError):
                            reported_ip = 'unknown'
                        node2_status = (mqtt_state, link_state, reported_ip)
                        mqtt_ok = data.get('mqttConnected') is True
                    elif mqtt_ok is not None:
                        mqtt_ok = self.check(host, port, login, password, TOPIC, timeout=3) == 'ok'
                    if mqtt_ok is not False:
                        break
            except (OSError, URLError):
                pass
            self.sleep(2)
        if node2_status is not None:
            mqtt_state, link_state, reported_ip = node2_status
            print(f'node2: mqttConnected={mqtt_state}, linkFault={link_state}, ip={reported_ip}')
        if mqtt_ok is None:
            print('node1: LWT check skipped (gateway MQTT login is not configured).')
        return web_ok and mqtt_ok is not False

    def run(self, selected=None):
        selected = selected or self.choice('Boards [both/node1/node2] (default both): ', ('both', 'node1', 'node2'), 'both')
        boards = ('node1', 'node2') if selected == 'both' else (selected,)
        self.wifi()
        self.settings['host'] = self.field('host', 'Broker host IPv4', hotspot_default())
        creds = {}
        for board in boards:
            self.credentials(board)
            creds[board] = (self.settings['user'], self.settings['mpass'])
        load_dotenv(ROOT / '.env')
        host, port = os.getenv('LOCAL_MQTT_HOST', '127.0.0.1'), int(os.getenv('LOCAL_MQTT_PORT', '8883'))
        if self.choice('Verify board logins while on the hotspot? [yes/no] (default no): ', ('yes', 'no'), 'no') == 'yes':
            for board in boards:
                user, password = creds[board]
                while True:
                    result = self.check(host, port, user, password)
                    if result == 'ok':
                        print(f'{board} login accepted.')
                        break
                    if result == 'rejected':
                        print(f'{board} login rejected; re-enter its password.')
                        password = self.password('mpass', f'{board} MQTT password')
                        creds[board] = (user, password)
                    else:
                        print('Broker unreachable; login was not verified.')
                        if self.choice('Continue or abort? [continue/abort]: ', ('continue', 'abort')) == 'abort':
                            return 1
                        break
        results = {}
        for board in boards:
            self.settings['user'], self.settings['mpass'] = creds[board]
            ip = self.provision(board)
            results[board] = [ip, False]
            if not ip:
                break
        if any(result[0] for result in results.values()):
            self.ask('Rejoin the hotspot and press Enter: ')
            for board, result in results.items():
                if result[0]:
                    result[1] = self.verify(board, result[0], host, port,
                                            os.getenv('LOCAL_MQTT_USERNAME', ''), os.getenv('LOCAL_MQTT_PASSWORD', ''))
        for board in boards:
            ip, passed = results.get(board, (None, False))
            print(f'{board}: provisioned={bool(ip)}, IP={ip or "unknown"}, checks={"passed" if passed else "failed"}')
        print('Complete Node 1 console commands from setup guide step 9: GPIO/I2C, SetOption2 0 and Rule1.')
        print('Then pair using python pairing.py status and python pairing.py approve --channel <CHANNEL>.')
        return 0 if len(results) == len(boards) and all(result[1] for result in results.values()) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', choices=('node1', 'node2', 'both'))
    args = parser.parse_args()
    try:
        return Setup().run(args.board)
    except KeyboardInterrupt:
        print('\nSetup cancelled.')
    except Exception as exc:
        print(f'Setup stopped: {type(exc).__name__}')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
