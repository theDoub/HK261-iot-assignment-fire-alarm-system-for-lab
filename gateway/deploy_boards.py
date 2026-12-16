"""USB board deployment and optional ESP-NOW enrollment."""

import json
import re
import ssl
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep, time

import paho.mqtt.client as mqtt
import serial
from serial.tools import list_ports

import pairing
from deploy_services import GATEWAY, LOOPBACK, MQTT_PORT
from setup_boards import hotspot_default, mqtt_check

SENSOR = 'tele/lab_node1/SENSOR'
NODE1_STATE = 'tele/lab_node1/STATE'
NODE2_STATE = 'lab/node2/state'
MAC_PATTERN = r'(?:[0-9a-f]{12}|[0-9a-f]{2}(?::[0-9a-f]{2}){5}|[0-9a-f]{2}(?:-[0-9a-f]{2}){5})'
USB_HELP = ('Press reset or replug the board. If the connection fails, unplug it, hold BOOT, '
            'plug USB back in, and release BOOT once the port appears. Keep holding BOOT '
            'through the upload only if the connection drops.')
PAIR_HELP = 'See gateway/README.md#esp-now-pairing for pairing recovery.'
UNPAIRED = ('If the boards are unpaired, Node 2 will report a link fault and cannot raise '
            'a local smoke alarm until option 5 is run.')
REFUSALS = {
    'refused', 'invalid JSON', 'cannot persist setup mode', 'cannot save settings',
    'cannot activate production', 'ssid must be 1-32 chars',
    'wifi password must be empty or 8-63 chars', 'host must be 1-63 chars',
    'host must not contain whitespace', 'username must be 1-32 chars',
    'mqtt password must be 1-64 chars',
} | {f'{error} {field}' for error in ('invalid', 'missing')
     for field in ('ssid', 'wpass', 'host', 'user', 'mpass')}


class BoardError(Exception):
    """A board or pairing error safe to show the operator."""


class NoRoleReply(BoardError):
    pass


def normalize_mac(value):
    if isinstance(value, str) and re.fullmatch(MAC_PATTERN, value.strip(), re.I):
        mac = value.strip().lower().replace(':', '').replace('-', '')
        if mac != '000000000000' and not int(mac[:2], 16) & 1:
            return mac
    return None


def object_payload(payload):
    try:
        value = json.loads(payload)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def console_objects(line):
    """Read JSON in Tasmota logs or before interleaved Node 2 task output."""
    decoder = json.JSONDecoder()
    end = 0
    while (start := line.find('{', end)) != -1:
        try:
            value, end = decoder.raw_decode(line, start)
        except (ValueError, RecursionError):
            end = start + 1
        else:
            yield value


def settings_line(answers, role):
    fields = dict(ssid=answers.ssid, wpass=answers.wpass, host=answers.address,
                  user=role, mpass=answers.passwords[role])
    if any(char in fields['mpass'] for char in '\r\n\0'):
        raise BoardError(f'{role} MQTT password must be a single line. Run ./deploy.sh {role} to enter it again.')
    line = 'FireProvision ' + json.dumps(fields, ensure_ascii=True)
    if len(line) > 799:
        longest = sorted(fields, key=lambda field: len(json.dumps(fields[field])), reverse=True)
        raise BoardError(f'{role} USB settings exceed 799 characters after escaping. '
                         f'Shorten one or more of: {", ".join(longest[:3])}.')
    return line


def check_partition(image):
    entries = []
    for offset in range(0x8000, min(0x9000, len(image) - 31), 32):
        magic, kind, subtype, start, size, name, _flags = struct.unpack_from('<HBBII16sI', image, offset)
        if magic != 0x50AA:
            break
        if name.rstrip(b'\0') == b'nvs':
            entries.append((kind, subtype, start, size))
    if entries != [(1, 2, 0x9000, 0x5000)] or len(image) <= 0xE000:
        raise BoardError('Node 1 image has an unexpected NVS partition. Run option 2 before flashing.')


@dataclass(frozen=True)
class Board:
    role: str
    mac: str
    port: str
    erase: bool = False


class Console:
    def __init__(self, boards, mac, port):
        self.boards, self.mac, self.port = boards, mac, port
        self.serial = None
        self.reboots = 0
        self.boot_at = monotonic()
        self.stats = self.wifi = self.storage_fault = False
        self.restore_web_log = False
        self.disconnected = False
        self.download_mode = False
        self.partial = ''

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *_exc):
        self.close()

    def open(self):
        try:
            self.serial = serial.Serial(baudrate=115200, timeout=0.2, write_timeout=2)
            self.serial.dtr = self.serial.rts = False
            self.serial.port = self.port
            self.serial.open()
            # Opening USB can reset the S3. Even a blank line during boot can silence later queries.
            sleep(1)
            self.write('')
        except BaseException as exc:
            self.close()
            if not isinstance(exc, Exception):
                raise
            raise BoardError('Could not open the board USB console. ' + USB_HELP) from None

    def close(self):
        if self.serial is not None:
            try:
                self.serial.close()
            except OSError:
                pass
            self.serial = None

    def write(self, line):
        try:
            data = (line + '\n').encode('ascii')
            if self.serial.write(data) != len(data):
                raise OSError
        except Exception:
            raise BoardError('Could not write to the board USB console. ' + USB_HELP) from None

    def booted(self):
        self.download_mode = False
        self.reboots += 1
        self.boot_at = monotonic()

    def read(self):
        if self.serial is None:
            ports = self.boards.ports_for(self.mac)
            if len(ports) == 1:
                self.port = ports[0]
                if self.disconnected:
                    self.booted()
                self.disconnected = False
                self.open()
            else:
                self.disconnected = True
                sleep(0.2)
            return ()
        try:
            chunk = self.serial.read_until(size=8192)
        except OSError:
            self.close()
            self.partial = ''
            self.disconnected = not self.boards.ports_for(self.mac)
            return ()
        if not chunk:
            return ()
        line = self.partial + chunk.decode('utf-8', errors='replace')
        self.partial = '' if chunk.endswith(b'\n') else line[-8192:]
        prefix = r'(?:\d\d:\d\d:\d\d(?:\.\d+)?(?:-\d+(?:/\d+)?)? )?'
        if re.match(prefix + r'(?:ESP-ROM:|boot: mode=(?:setup|production)\b|Project )', line):
            self.booted()
        if line.strip() == 'waiting for download':
            self.download_mode = True
        if line.startswith('wifi: connected '):
            self.wifi = True
        if re.match(prefix + r'(?:pair: storage fault\b|FIR: pairing storage fault\b)', line):
            self.storage_fault = True
        if '"ev":"stats"' in line:
            self.stats = True
        values = tuple(console_objects(line))
        if values:
            self.partial = ''
        return values

    def response(self, predicate, timeout):
        end = monotonic() + timeout
        while monotonic() < end:
            for obj in self.read():
                if predicate(obj):
                    return obj
        return {}

    def query(self, command, key, timeout=3):
        self.write(command)
        return self.response(lambda obj: key in obj, timeout).get(key)

    def role(self, timeout=3):
        return self.query('FireProvision', 'FireProvision', timeout)

    def wait_role(self, role, timeout=30):
        end = monotonic() + timeout
        reset_attempted = False
        while monotonic() < end:
            if self.serial is None:
                self.read()
                continue
            reply = self.role(min(2, end - monotonic()))
            if reply == role:
                return
            if reply in pairing.ROLES:
                raise BoardError(f'Opened {reply} while expecting {role}. Check the USB connections.')
            if self.download_mode:
                if reset_attempted:
                    raise BoardError(f'{role} is still in download mode. Press RESET/EN without BOOT.')
                # USB-JTAG's core reset can leave the ROM in download mode. Reset the whole chip once.
                print(f'{role} is in download mode. Resetting without erasing flash...')
                self.close()
                if self.boards.ports_for(self.mac) != [self.port] or self.boards.read_mac(
                        self.port, watchdog=True) != self.mac:
                    raise BoardError(f'Could not verify {role} during reset. Check USB and press RESET/EN.')
                reset_attempted = True
                self.partial = ''
                self.disconnected = True
                sleep(3)  # Allow the old USB device to disappear before reopening by MAC.
        raise NoRoleReply(f'{role} did not answer FireProvision. ' + USB_HELP)

    def restart_ready(self):
        end = monotonic() + 30
        while monotonic() - self.boot_at < 12:
            if monotonic() >= end:
                raise BoardError('Node 1 did not stay up for 12 seconds. ' + USB_HELP)
            self.read()

    def restart(self, command):
        self.restart_ready()
        before = self.reboots
        self.write(command)
        end = monotonic() + 20
        while self.reboots == before and monotonic() < end:
            self.read()
        if self.reboots == before:
            raise BoardError('Node 1 did not report a restart. ' + USB_HELP)
        self.wait_role('node1')

    def send_settings(self, board, line):
        if board.role == 'node1':
            self.restart_ready()
        before = self.reboots
        for attempt in range(3):
            self.boards.check_port(board, self.port)
            reply = self.role()
            if self.reboots != before:
                if attempt:
                    return
                if board.role == 'node1':
                    self.restart_ready()
                before = self.reboots
                reply = self.role()
            if reply != board.role or self.reboots != before:
                break
            self.boards.check_port(board, self.port)
            self.write(line)
            end = monotonic() + 6
            while monotonic() < end:
                for obj in self.read():
                    if 'FireProvision' not in obj:
                        continue
                    reply = obj['FireProvision']
                    if reply == 'ok':
                        return
                    reason = reply if isinstance(reply, str) and reply in REFUSALS else 'unexpected reply'
                    raise BoardError(f'{board.role} refused USB settings ({reason}).')
                if self.reboots != before:
                    return
            if self.serial is None:
                break
        raise BoardError(f'{board.role} did not accept the USB settings.')


class LiveMessages:
    """Watch selected authenticated broker topics and ignore retained messages."""

    def __init__(self, login, topics, receive):
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.username_pw_set(*login)
        self.client.tls_set(cert_reqs=ssl.CERT_NONE)
        self.client.tls_insecure_set(True)
        self.client.connect_timeout = 3

        def connected(client, _userdata, _flags, reason, _properties):
            if not reason.is_failure:
                client.subscribe([(topic, 0) for topic in topics])

        def message(_client, _userdata, msg):
            if not msg.retain and msg.topic in topics:
                receive(msg.topic, msg.payload)

        self.client.on_connect = connected
        self.client.on_message = message

    def __enter__(self):
        try:
            self.client.connect(LOOPBACK, MQTT_PORT, keepalive=15)
        except (OSError, ValueError):
            raise BoardError('Cannot subscribe to the local broker. Add option 3 to deploy the gateway.') from None
        return self

    def __exit__(self, *_exc):
        self.client.disconnect()

    def poll(self):
        if self.client.loop(timeout=0.2) != mqtt.MQTT_ERR_SUCCESS:
            raise BoardError('Lost the local broker connection. Add option 3 to deploy the gateway.')


class Boards:
    def __init__(self, app):
        self.app = app
        self.records = app.state.get('boards')
        if not isinstance(self.records, dict):
            self.records = {}
        self.records = {mac: record for mac, record in self.records.items()
                        if normalize_mac(mac) == mac and isinstance(record, dict)}
        app.state['boards'] = self.records
        self.usb_macs = {}
        self.journal = app._home() / pairing.ROOT.name
        self.tool_env = {key: value for key, value in app.env.items()
                         if key not in ('LOCAL_MQTT_PASSWORD', 'GATEWAY_API_TOKEN', 'COREIOT_GATEWAY_TOKEN')}

    @property
    def answers(self):
        return self.app.answers

    def esptool(self, port, *command):
        return [sys.executable, '-m', 'esptool', '--chip', 'esp32s3', '--port', port, *command]

    def esp_ports(self):
        return [item for item in list_ports.comports()
                if item.vid == 0x303A and re.fullmatch(r'/dev/[a-zA-Z0-9_.-]+', item.device)]

    def read_mac(self, port, *, watchdog=False):
        options = ['--after', 'watchdog-reset'] if watchdog else []
        try:
            result = subprocess.run(self.esptool(port, *options, 'read-mac'), env=self.tool_env,
                                    capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode == 0:
            found = re.search(rf'^MAC:\s*({MAC_PATTERN})\s*$', result.stdout, re.I | re.M)
            return normalize_mac(found[1]) if found else None
        return None

    def port_mac(self, item, ports, *, probe=False):
        number = item.serial_number
        mac = normalize_mac(number)
        if mac:
            return mac
        # A unique USB serial can identify a probed board again without resetting it.
        unique = number and sum(other.serial_number == number for other in ports) == 1
        if unique and number in self.usb_macs:
            return self.usb_macs[number]
        if probe:
            mac = self.read_mac(item.device)
            if mac and unique:
                self.usb_macs[number] = mac
            return mac
        return None

    def ports_for(self, mac):
        ports = self.esp_ports()
        return [item.device for item in ports if self.port_mac(item, ports) == mac]

    def check_port(self, board, port):
        if self.ports_for(board.mac) != [port]:
            raise BoardError(f'{board.role} ({board.mac}) moved or disappeared from {port}. Rescan before continuing.')

    def wait_port(self, mac, timeout):
        end = monotonic() + timeout
        while monotonic() < end:
            ports = self.ports_for(mac)
            if len(ports) == 1:
                return ports[0]
            sleep(0.2)
        raise BoardError(f'Board {mac} did not return over USB. ' + USB_HELP)

    def saved_roles(self):
        return {record['role']: mac for mac, record in self.records.items()
                if record.get('role') in pairing.ROLES}

    def detect(self, ports, done, wanted):
        unknown, known = [], []
        for item in ports:
            mac = self.port_mac(item, ports, probe=True)
            if not mac or self.ports_for(mac) != [item.device]:
                print(f'Cannot safely identify the board on {item.device}. ' + USB_HELP)
                continue
            if mac in done:
                continue
            saved = self.records.get(mac, {}).get('role')
            with Console(self, mac, item.device) as usb:
                reply = usb.role()
                role = reply if reply in pairing.ROLES else None
                if saved not in pairing.ROLES and not role:
                    usb.write('Status 2')
                    status = usb.response(lambda obj: 'StatusFWR' in obj or usb.stats, 9)
                    firmware = status.get('StatusFWR')
                    if isinstance(firmware, dict) and '(firealarm)' in str(firmware.get('Version', '')):
                        role = 'node1'
                    elif usb.stats:
                        role = 'node2'
            if saved in pairing.ROLES and role and saved != role:
                print(f'{mac} on {item.device} is saved as {saved}, but reports {role}.')
                chosen = self.app.setup.choice('Use node1, node2 or skip: ', (*pairing.ROLES, 'skip'))
                if chosen != 'skip':
                    known.append(Board(chosen, mac, item.device, True))
            elif saved in pairing.ROLES or role:
                known.append(Board(saved if saved in pairing.ROLES else role, mac, item.device))
            else:
                unknown.append((mac, item.device))
        if len(unknown) > 1:
            print('Several boards have unknown roles. Unplug all but one and rescan.')
            return []
        for mac, port in unknown:
            print(f'Unknown board {mac} on {port}.')
            chosen = self.app.setup.choice('Use node1, node2 or skip: ', (*pairing.ROLES, 'skip'))
            if chosen != 'skip':
                known.append(Board(chosen, mac, port, True))
        if len({board.role for board in known}) != len(known):
            print('Two boards have the same role. Unplug one and rescan.')
            return []
        return sorted((board for board in known if board.role in wanted), key=lambda board: board.role)

    def confirm(self, board, erase=False, *, detect_only=False):
        action = 'Verify USB identity' if detect_only else 'Erase, flash and set up' if erase else 'Flash and set up'
        print('Role    MAC           Port                     Action')
        print(f'{board.role:<7} {board.mac}  {board.port:<24} {action}')
        print('Node 1 carries the sensors. Node 2 carries the buzzer and LED. '
              'The actuator image is unsafe on the old smoke-sensor wiring.')
        return self.app.setup.choice('Confirm this board? [yes/no] (default no): ', ('yes', 'no'), 'no') == 'yes'

    def flash(self, board, erase):
        from deploy import find_pio, node1_build_matches, node2_env

        args = self.answers
        if board.role == 'node1':
            if not node1_build_matches(self.app.state, self.app.paths.root):
                raise BoardError('Node 1 image is missing or stale. Run option 2 before flashing.')
            image = self.app.paths.node1_image.read_bytes()
            check_partition(image)
        else:
            pio = find_pio(self.tool_env)
            if not pio:
                raise BoardError('PlatformIO is missing. Run option 2 before flashing.')

        self.check_port(board, board.port)
        if erase:
            self.records.setdefault(board.mac, {})['erased'] = True
            self.app.save_state()
            self.check_port(board, board.port)
            self.run_flash(self.esptool(board.port, 'erase-flash'), self.tool_env)

        if board.role == 'node2':
            env = node2_env(args.threshold_mv, args.threshold_default, self.tool_env)
            command = [pio, 'run', '-d', str(self.app.paths.firmware), '-e', 'yolo_uno',
                       '-t', 'upload', '--upload-port', board.port]
            self.check_port(board, board.port)
            self.run_flash(command, env)
        else:
            with tempfile.TemporaryDirectory(prefix='firealarm-flash-') as folder:
                first = Path(folder) / 'boot.bin'
                first.write_bytes(image if erase else image[:0x9000])
                parts = ['0x0', str(first)]
                if not erase:
                    application = Path(folder) / 'application.bin'
                    application.write_bytes(image[0xE000:])
                    parts.extend(('0xe000', str(application)))
                self.check_port(board, board.port)
                self.run_flash(self.esptool(board.port, 'write-flash', *parts), self.tool_env)
        return self.wait_port(board.mac, 20)

    def run_flash(self, command, env):
        if self.app.command_runner(command, env=env, cwd=self.app.paths.root):
            raise BoardError('Could not erase or flash the board. ' + USB_HELP)

    def login(self):
        settings = self.app._env_values()
        password = settings.get('LOCAL_MQTT_PASSWORD', self.app.env.get('LOCAL_MQTT_PASSWORD', ''))
        if not password:
            raise BoardError('Gateway broker login is missing. Add option 3 to deploy the gateway.')
        return 'gateway', password

    def pin_ids(self, usb):
        pins = {}

        def collect(obj):
            for key, values in obj.items():
                if re.fullmatch(r'GPIOs\d+', key, re.I) and isinstance(values, dict):
                    for name in ('I2C SDA', 'I2C SCL'):
                        value = values.get(name)
                        if type(value) is int and 0 < value <= 65535:
                            pins[name] = value
            return len(pins) == 2

        usb.write('GPIOs')
        usb.response(collect, 5)
        if len(pins) != 2:
            raise BoardError('Node 1 did not report both I2C pin functions.')
        return pins['I2C SDA'], pins['I2C SCL']

    def set_pins(self, usb, pins):
        usb.restart(f'Backlog GPIO{self.answers.sda_gpio} {pins[0]}; GPIO{self.answers.scl_gpio} {pins[1]}')

    def prepare_node1(self, usb):
        pins = self.pin_ids(usb)
        for command in ('SetOption2 0', 'Rule1 0', 'Rule1 "'):
            if usb.query(command, command.split()[0]) is None:
                raise BoardError('Node 1 did not respond while disabling the old rule.')
        self.set_pins(usb, pins)
        for service in ('WebLog', 'MqttLog', 'SysLog'):
            if service == 'WebLog':
                usb.restore_web_log = True
            result = usb.query(f'{service} 0', service)
            if result != 0 and not (isinstance(result, dict) and result.get('0') == {'Active': '0'}):
                raise BoardError(f'Node 1 did not confirm {service} 0. USB settings were not sent.')
        return pins

    def provision(self, usb, board, line):
        accepted = False
        try:
            usb.send_settings(board, line)
            accepted = True
            self.app.services.set_logins({board.role: self.answers.passwords[board.role]})
            self.app.services.restart_broker()
        except KeyboardInterrupt:
            self.login_recovery(board)
            raise
        except Exception:
            if not accepted:
                raise
            self.login_recovery(board)
            raise BoardError('Could not apply the accepted board login to the running broker.') from None

    @staticmethod
    def login_recovery(board):
        print(f'{board.role} may have accepted its settings before the broker login was updated. '
              f'Run ./deploy.sh {board.role} again to fix this board.')

    def verify(self, usb, board):
        hello = f'{pairing.PREFIX}{board.role}/hello'
        telemetry = SENSOR if board.role == 'node1' else NODE2_STATE
        online = saw_telemetry = False

        def received(topic, payload):
            nonlocal online, saw_telemetry
            if topic == hello:
                msg = pairing._decode(payload, 'hello')
                online |= bool(msg and msg['mac'] == board.mac)
            else:
                saw_telemetry |= bool(object_payload(payload))

        with LiveMessages(self.login(), (hello, telemetry), received) as stream:
            end = monotonic() + 90
            while not online and monotonic() < end:
                stream.poll()
                usb.read()
        if online:
            return 'online'
        if saw_telemetry or usb.storage_fault:
            return 'storage'
        if board.role == 'node1':
            status = usb.query('Status 11', 'StatusSTS')
            if isinstance(status, dict) and isinstance(status.get('Wifi'), dict):
                return 'broker'
        elif usb.wifi:
            return 'broker'
        return 'wifi'

    def verify_pins(self, usb, pins):
        try:
            pins_match = True
            for pin, name, expected in zip((self.answers.sda_gpio, self.answers.scl_gpio),
                                           ('I2C SDA', 'I2C SCL'), pins):
                response = usb.query(f'GPIO{pin}', f'GPIO{pin}')
                pins_match &= isinstance(response, dict) and any(
                    pin_id == expected and label in (name, name + '1') for label, pin_id in response.items())
            if not pins_match:
                print('Node 1 I2C pins were not read back as configured. Setting them again.')
                self.set_pins(usb, pins)
            scan = usb.query('I2CScan', 'I2CScan')
            if not isinstance(scan, str) or '0x38' not in scan.lower().split():
                print('Warning: Node 1 I2C scan did not find 0x38.')
                return
            status = usb.query('Status 10', 'StatusSNS')
            if not isinstance(status, dict) or not any(
                    isinstance(value, dict) and ('Temperature' in value or 'temperature' in value)
                    for value in status.values()):
                print('Warning: 0x38 was found but no temperature arrived. Enabling I2CDriver43.')
                usb.restart('I2CDriver43 1')
        except BoardError:
            print('Warning: Node 1 I2C setup could not be checked over USB.')

    def configure(self, board, port, *, can_erase=False):
        self.check_port(board, port)
        with Console(self, board.mac, port) as usb:
            usb.wait_role(board.role)
            self.check_port(board, usb.port)
            pins = None
            try:
                if board.role == 'node1':
                    pins = self.prepare_node1(usb)
                result = None
                while True:
                    if result is None:
                        usb.wifi = usb.storage_fault = False
                        self.provision(usb, board, settings_line(self.answers, board.role))
                    result = self.verify(usb, board)
                    if result == 'online':
                        if pins:
                            self.verify_pins(usb, pins)
                        return result
                    if result == 'storage':
                        print(f'{board.role} is online but has damaged pairing storage.')
                        return result
                    recovery = ('retry', 'erase', 'abort') if can_erase else ('retry', 'abort')
                    options = '/'.join(recovery)
                    if result == 'wifi':
                        print(f'{board.role} did not connect to Wi-Fi.')
                        choice = self.app.setup.choice(f'Re-enter Wi-Fi settings? [{options}] (default abort): ',
                                                       recovery, 'abort')
                        if choice == 'erase':
                            return 'incompatible'
                        if choice == 'abort':
                            return result
                        self.answers.ssid = self.app.setup.field('ssid', 'Hotspot SSID', self.answers.ssid)
                        self.answers.wpass = self.app.setup.password('wpass', 'Wi-Fi password')
                        result = None
                    else:
                        addresses = ', '.join(address for _, address in self.app.addresses()) or 'none found'
                        print(f'{board.role} is on Wi-Fi but did not reach the broker. '
                              f'Laptop addresses: {addresses}. Configured: {self.answers.address}.')
                        print('Check the macOS firewall and hotspot client isolation. '
                              'If the address changed, run option 3.')
                        choice = self.app.setup.choice(f'Wait again? [{options}] (default abort): ',
                                                       recovery, 'abort')
                        if choice == 'erase':
                            return 'incompatible'
                        if choice == 'abort':
                            return result
            finally:
                if usb.restore_web_log:
                    try:
                        if usb.serial is None:
                            usb.read()
                        self.check_port(board, usb.port)
                        if usb.query('WebLog 2', 'WebLog') != 2:
                            print('Warning: Node 1 did not confirm WebLog 2.')
                    except BoardError:
                        print('Warning: Node 1 WebLog could not be restored over USB.')

    def scan_again(self, wanted, *, rescan=False):
        roles = ' or '.join(role for role in pairing.ROLES if role in wanted)
        action = 'rescan' if rescan else 'next'
        return self.app.setup.choice(f'Plug in {roles}, then choose {action} or finish (default finish): ',
                                     (action, 'finish'), 'finish') == action

    def run(self, roles=pairing.ROLES):
        wanted = set(roles)
        done = set()
        for role in roles:
            settings_line(self.answers, role)
        try:
            while wanted:
                ports = self.esp_ports()
                if not ports:
                    print('No Espressif USB board found.')
                else:
                    address = hotspot_default(self.app.paths.hotspot_conf)
                    if self.answers.address != address:
                        raise BoardError('The board address differs from the running broker configuration. Add option 3.')
                    if not self.app.services.broker_healthy():
                        raise BoardError('The local broker is not running or healthy. Add option 3.')
                candidates = self.detect(ports, done, wanted)
                if not candidates:
                    if not self.scan_again(wanted, rescan=True):
                        break
                    continue
                board = candidates[0]
                erase = self.app.fresh or board.erase
                if not self.confirm(board, erase):
                    print(f'Skipped {board.role}.')
                else:
                    port = self.flash(board, erase)
                    try:
                        result = self.configure(board, port, can_erase=board.role == 'node1' and not erase)
                    except NoRoleReply as exc:
                        if board.role != 'node1' or erase:
                            raise
                        print(str(exc))
                        result = 'incompatible'
                    if result in ('storage', 'incompatible'):
                        current = Board(board.role, board.mac, self.wait_port(board.mac, 20))
                        if self.confirm(current, True):
                            result = self.configure(current, self.flash(current, True))
                    if result == 'online':
                        self.record_verified(board)
                        self.app.state['ssid'] = self.answers.ssid
                        self.app.save_state()
                        wanted.remove(board.role)
                        print(f'{board.role} is online ({board.mac}).')
                        if board.role == 'node1':
                            print('Node 1 smokeFault: warming is normal for the first five minutes.')
                done.add(board.mac)
                if wanted and not self.scan_again(wanted):
                    break
        finally:
            if wanted:
                print('Roles not set up this run: ' + ', '.join(role for role in pairing.ROLES if role in wanted) + '.')

    def record_verified(self, board):
        for mac, record in self.records.items():
            if mac != board.mac and record.get('role') == board.role:
                record.pop('role')
        self.records.setdefault(board.mac, {})['role'] = board.role

    def pairing_macs(self):
        macs = self.saved_roles()
        while missing := set(pairing.ROLES) - macs.keys():
            ports = self.esp_ports()
            if not ports:
                print('No Espressif USB board found.')
            for board in self.detect(ports, set(macs.values()), missing):
                if self.confirm(board, detect_only=True):
                    self.check_port(board, board.port)
                    macs[board.role] = board.mac
            if set(pairing.ROLES) - macs.keys() and not self.scan_again(
                    set(pairing.ROLES) - macs.keys(), rescan=True):
                return None
        return macs

    def pair(self):
        services = self.app.services
        settings = services._settings()
        end = monotonic() + 10
        while True:
            if not services._record(GATEWAY):
                raise BoardError('Pairing needs the Python gateway running and connected to Mosquitto. Add option 3.')
            if services._health(settings).get('localMqttConnected') is True:
                break
            if monotonic() >= end:
                raise BoardError('The Python gateway did not connect to Mosquitto. Add option 3.')
            sleep(0.5)
        started = time()
        macs = self.pairing_macs()
        if macs is None:
            print('Pairing skipped. Both USB MACs are required.')
            print(UNPAIRED)
            return

        channel = None

        def receive(_topic, payload):
            nonlocal channel
            wifi = object_payload(payload).get('Wifi')
            value = wifi.get('Channel') if isinstance(wifi, dict) else None
            if type(value) is int and 1 <= value <= 13:
                channel = value

        with LiveMessages(self.login(), (NODE1_STATE,), receive) as stream:
            def fresh_hellos(snapshot, now):
                live = {}
                for role, hello in snapshot['seen'].items():
                    if hello['fresh'] and now - hello['ageSec'] > started:
                        if hello['mac'] != macs[role]:
                            raise BoardError(f'{role} hello disagrees with the verified USB MAC. Check the boards.')
                        live[role] = hello['generation']
                return live

            def read():
                now = time()
                snapshot = pairing.snapshot(self.journal, now)
                return snapshot, fresh_hellos(snapshot, now)

            end = monotonic() + 120
            snapshot, live = read()
            while len(live) != len(pairing.ROLES) and monotonic() < end:
                stream.poll()
                snapshot, live = read()
            if len(live) != len(pairing.ROLES):
                self.pair_timeout(snapshot, 'Timed out waiting for two new hellos.')
                return

            for role, mac in macs.items():
                self.record_verified(Board(role, mac, ''))
            self.app.save_state()
            action = self.pair_action(snapshot['approved'], macs, live)

            def change_pair(action, snapshot):
                end = monotonic() + 30
                while channel is None and monotonic() < end:
                    stream.poll()
                number = self.ask_channel(channel)
                for role in pairing.ROLES:
                    print(f'{role} {macs[role]} matches USB')
                print(f'Channel {number}. Pairing action: {action}.')
                if action == 'rotate':
                    print('The current keys will stop working.')
                if self.app.setup.choice(f'{action.capitalize()}? [yes/no] (default no): ',
                                         ('yes', 'no'), 'no') != 'yes':
                    if action == 'approve':
                        print(UNPAIRED)
                    return None
                current, current_live = read()
                if len(current_live) != len(pairing.ROLES) or snapshot['revision'] != current['revision']:
                    raise BoardError('Pairing changed while awaiting confirmation. Run option 5 to review again.')
                result = pairing.update(self.journal, snapshot['revision'], action, number)
                for mac in macs.values():
                    self.records[mac].pop('erased', None)
                self.app.save_state()
                return result['approved']['generation']

            if action in ('approve', 'rotate', 'paired'):
                if action == 'paired':
                    print('Already paired and confirmed. Choose rotate only if you want new keys.')
                generation = change_pair('rotate' if action == 'paired' else action, snapshot)
                if generation is None:
                    return
            else:
                generation = snapshot['approved']['generation']

            while True:
                end = monotonic() + 180
                while True:
                    snapshot, live = read()
                    pair = snapshot['approved']
                    if not pair or pair['generation'] != generation or pair['macs'] != macs:
                        raise BoardError('Pairing changed while waiting. Run option 5 to review again.')
                    activated = (all(state == 'active' for state in pair['states'].values())
                                 and live == dict.fromkeys(pairing.ROLES, generation))
                    if activated or monotonic() >= end:
                        break
                    stream.poll()
                if activated:
                    break
                if ('staged' in pair['states'].values() and len(live) == len(pairing.ROLES)
                        and all(value < generation for value in live.values())):
                    print('Pairing is stuck in staged. The gateway only sends keys to pending boards.')
                    generation = change_pair('rotate', snapshot)
                    if generation is not None:
                        continue
                self.pair_timeout(snapshot, 'Timed out waiting for both boards to activate.')
                return

        consecutive = 0

        def frames(payload):
            nonlocal consecutive
            consecutive = consecutive + 1 if object_payload(payload).get('linkFault') is False else 0
            return consecutive >= 3

        if mqtt_check(LOOPBACK, MQTT_PORT, *self.login(), NODE2_STATE, timeout=90,
                      payload_test=frames) != 'ok':
            self.pair_timeout(pairing.snapshot(self.journal), 'Timed out waiting for three healthy encrypted frames.')
            return
        confirmed = pairing.update(self.journal, snapshot['revision'], 'confirm')
        print(f'Both boards paired and confirmed at generation {confirmed["approved"]["generation"]}.')

    def pair_action(self, pair, macs, live):
        if pair is None:
            return 'approve'
        generation = pair['generation']
        both_active = all(state == 'active' for state in pair['states'].values())
        if (any(self.records[mac].get('erased') for mac in macs.values()) or pair['macs'] != macs
                or any(value > generation or (both_active and value < generation) for value in live.values())):
            return 'rotate'
        if not both_active:
            return 'wait'
        return 'paired' if pair['confirmed'] else 'confirm'

    def ask_channel(self, default):
        suffix = f' (default {default})' if default else ''
        while True:
            value = self.app.ask(f'Node 1 Wi-Fi channel (1–13){suffix}: ').strip()
            if not value and default:
                return default
            if value.isascii() and value.isdecimal() and len(value) <= 2 and 1 <= int(value) <= 13:
                return int(value)
            print('Enter a Wi-Fi channel from 1 to 13.')

    @staticmethod
    def pair_timeout(snapshot, reason):
        print(reason)
        pair = snapshot['approved']
        if pair:
            states = ', '.join(f'{role} {pair["states"][role]}' for role in pairing.ROLES)
            print(f'Pairing status: generation {pair["generation"]}, {states}.')
        else:
            print('Pairing status: no approved pair.')
        print(PAIR_HELP)
