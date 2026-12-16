import json
import struct
import sys
from collections import deque
from types import SimpleNamespace

import pytest

import deploy
import deploy_boards as usb
import pairing

MACS = dict(node1='020000000001', node2='020000000002')
PORTS = dict(node1='/dev/cu.test1', node2='/dev/cu.test2')
WIFI_SECRET = 'test wifi secret'
BROKER_SECRET = 'test broker secret'
GATEWAY_SECRET = 'test gateway secret'
TOKEN = 'test external token'


class Rig:
    def __init__(self, tmp_path, monkeypatch):
        self.clock = 100_000.0
        self.ports = []
        self.commands = []
        self.serial = []
        self.logins = []
        self.restarts = []
        self.answers = deque()
        self.prompts = []
        self.reply = self.reply_to_console
        self.messages = deque()
        self.on_command = lambda cmd: None
        self.on_poll = lambda: None
        self.gateway_health = True
        self.broker_health = True
        self.roles = dict(zip(PORTS.values(), MACS.keys()))
        self.boots = []
        self.paths = deploy.Paths(tmp_path)
        self.paths.gateway.mkdir()
        self.paths.hotspot_conf.parent.mkdir()
        self.paths.hotspot_conf.write_text('listener 8883 192.168.8.1\n')
        self.passwd = self.paths.gateway / 'mosquitto.passwd'
        self.passwd.write_text('gateway:old-hash\nnode1:old-hash\nnode2:old-hash\n')
        self.original_passwd = self.passwd.read_bytes()
        self.app = deploy.Deploy(paths=self.paths, env={
            'HOME': str(tmp_path), 'COREIOT_GATEWAY_TOKEN': TOKEN,
            'LOCAL_MQTT_PASSWORD': GATEWAY_SECRET, 'GATEWAY_API_TOKEN': TOKEN,
        }, ask=self.ask,
                                 addresses=lambda: [('en0', '192.168.8.1')],
                                 run=self.run, isatty=lambda: True)
        self.app.answers.address = '192.168.8.1'
        self.app.answers.ssid = 'lab'
        self.app.answers.wpass = WIFI_SECRET
        self.app.answers.passwords = dict.fromkeys(MACS, BROKER_SECRET)
        self.app.answers.coreiot_token = TOKEN
        self.app.answers.threshold_mv = 1500
        self.app.answers.threshold_default = 1600
        self.app._env_values = lambda: {'LOCAL_MQTT_PASSWORD': GATEWAY_SECRET}
        self.app.services = SimpleNamespace(
            broker_healthy=lambda: self.broker_health, _health=lambda _: {
                'localMqttConnected': self.gateway_health}, _settings=lambda: {},
            _record=lambda _: {'pid': 123},
            set_logins=self.set_logins, restart_broker=lambda: self.restarts.append(self.clock))
        self.boards = usb.Boards(self.app)
        self.image = bytes(self.make_image())
        self.write_image(self.image)
        self.app.state['node1_build'] = {
            'image_sha256': deploy.sha256_file(self.paths.node1_image),
            'inputs_sha256': deploy.node1_inputs_hash(tmp_path),
        }
        monkeypatch.setattr(usb, 'monotonic', lambda: self.clock)
        monkeypatch.setattr(usb, 'sleep', self.advance)
        monkeypatch.setattr(usb, 'time', lambda: self.clock)
        monkeypatch.setattr(pairing.time, 'time', lambda: self.clock)
        monkeypatch.setattr(usb.list_ports, 'comports', lambda: self.ports)
        monkeypatch.setattr(usb.serial, 'Serial', lambda **kwargs: FakeSerial(self, kwargs))
        monkeypatch.setattr(deploy, 'find_pio', lambda _env: '/bin/pio')
        monkeypatch.setattr(usb, 'LiveMessages', self.stream)

    def advance(self, amount):
        self.clock += amount

    def ask(self, prompt):
        self.prompts.append(prompt)
        return self.answers.popleft() if self.answers else ''

    def plug(self, *roles):
        self.ports = [SimpleNamespace(vid=0x303A, device=PORTS[role], serial_number=MACS[role])
                      for role in roles]

    @staticmethod
    def make_image(size=0x5000):
        image = bytearray(b'B' * 0x9000 + b'N' * 0x5000 + b'A' * 0x1000)
        struct.pack_into('<HBBII16sI', image, 0x8000, 0x50AA, 1, 2, 0x9000, size, b'nvs', 0)
        return image

    def write_image(self, data):
        self.paths.node1_image.parent.mkdir(parents=True, exist_ok=True)
        self.paths.node1_image.write_bytes(data)

    def save_roles(self):
        self.boards.records.update({mac: dict(role=role) for role, mac in MACS.items()})

    def run(self, command, env=None, cwd=None):
        self.commands.append((command, env, cwd))
        return self.on_command(command) or 0

    def set_logins(self, logins):
        self.logins.append(set(logins))
        lines = self.passwd.read_text().splitlines()
        self.passwd.write_text(''.join(f'{user}:{digest if user not in logins else "new-hash"}\n'
                                       for user, digest in (line.split(':', 1) for line in lines)))

    def reply_to_console(self, role, line):
        if line == 'FireProvision':
            return ['RSL: RESULT = ' + json.dumps({'FireProvision': role}) + ' task output\n']
        if line.startswith('FireProvision '):
            self.boots.append(self.clock)
            return ['FIREPROVISION ' + line[14:] + '\n', '{"FireProvision":"ok"}other task\n',
                    'boot: mode=production\n', 'wifi: connected ip=192.168.8.2\n']
        if line == 'GPIOs':
            return ['RSL: RESULT = {"GPIOs1":{"I2C SDA":320}}\n',
                    'RSL: RESULT = {"GPIOs2":{"I2C SCL":352}}\n']
        if line.startswith(('Backlog', 'I2CDriver43')):
            self.boots.append(self.clock)
            return ['00:00:00.123 Project firealarm - tasmota Version\n']
        if line == 'SysLog 0':
            return ['{"SysLog":{"0":{"Active":"0"}}}\n']
        if line == 'Status 11':
            return ['{"StatusSTS":{"Wifi":{"Channel":6}}}\n']
        if line == 'Status 10':
            return ['{"StatusSNS":{"AHT2X":{"Temperature":22}}}\n']
        if line == 'I2CScan':
            return ['{"I2CScan":"Device(s) found on bus1 at 0x38"}\n']
        if line in ('GPIO11', 'GPIO12'):
            return [json.dumps({line: {'I2C SDA' if line == 'GPIO11' else 'I2C SCL':
                                       320 if line == 'GPIO11' else 352}}) + '\n']
        if ' ' in line:
            command, value = line.split(' ', 1)
            return [json.dumps({command: int(value) if value.isdecimal() else value}) + '\n']
        return []

    def stream(self, login, topics, receive):
        rig = self
        assert login == ('gateway', GATEWAY_SECRET)

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                pass

            def poll(self):
                rig.advance(0.5)
                rig.on_poll()
                if rig.messages:
                    sent_at, retained, topic, payload = rig.messages.popleft()
                    if not retained and sent_at >= (rig.restarts[-1] if rig.restarts else 0) and topic in topics:
                        receive(topic, payload)

        return Stream()

    def message(self, topic, body, *, age=0, retained=False):
        self.messages.append((self.clock - age, retained, topic, json.dumps(body).encode()))


class FakeSerial:
    def __init__(self, rig, kwargs):
        self.rig = rig
        self.kwargs = kwargs
        self.pending = deque()
        self.dtr = self.rts = True

    def open(self):
        assert self.kwargs['baudrate'] == 115200
        assert self.dtr is self.rts is False
        assert [item.device for item in self.rig.ports].count(self.port) == 1
        self.first = True

    def write(self, data):
        assert data.endswith(b'\n')
        if self.first:
            assert data == b'\n'
            self.first = False
        line = data[:-1].decode('ascii')
        assert len(line) <= 799
        self.rig.serial.append((self.port, line, self.rig.clock))
        self.pending.extend(self.rig.reply(self.rig.roles[self.port], line))
        return len(data)

    def read_until(self, *, size):
        self.rig.advance(0.2)
        return self.pending.popleft().encode() if self.pending else b''

    def close(self):
        pass


@pytest.fixture
def rig(tmp_path, monkeypatch):
    return Rig(tmp_path, monkeypatch)


def board(role, *, erase=False):
    return usb.Board(role, MACS[role], PORTS[role], erase)


def hello(role, generation=0, mac=None):
    return dict(v=1, nonce='a' * 32, generation=generation, mac=mac or MACS[role])


def test_node2_early_usb_write_silences_role_queries(rig):
    rig.plug('node2')
    ready_at = rig.clock + 0.3

    def reply(role, line):
        if rig.clock < ready_at:
            rig.reply = lambda *_: []
            return []
        return rig.reply_to_console(role, line)

    rig.reply = reply
    with usb.Console(rig.boards, MACS['node2'], PORTS['node2']) as console:
        console.wait_role('node2')


@pytest.mark.parametrize('outcome', ['recovered', 'stuck', 'wrong mac'])
def test_node1_download_mode_recovery(rig, monkeypatch, outcome):
    rig.plug('node1')
    resets = []

    def reset(command, **kwargs):
        assert command[-3:] == ['--after', 'watchdog-reset', 'read-mac']
        resets.append(command)
        if outcome == 'recovered':
            rig.reply = rig.reply_to_console
        mac = MACS['node2' if outcome == 'wrong mac' else 'node1']
        return SimpleNamespace(returncode=0, stdout=f'MAC: {mac}\n')

    monkeypatch.setattr(usb.subprocess, 'run', reset)
    rig.reply = lambda role, line: ['waiting for download\r\n'] if not line else []
    with usb.Console(rig.boards, MACS['node1'], PORTS['node1']) as console:
        if outcome == 'recovered':
            console.wait_role('node1')
            assert console.role() == 'node1'
        else:
            with pytest.raises(usb.BoardError, match='RESET/EN'):
                console.wait_role('node1')
    assert len(resets) == 1
    assert not rig.logins


def test_no_usb_devices_offers_rescan(rig, capsys):
    rig.answers.extend(('rescan', 'finish'))
    rig.boards.run()
    assert rig.commands == rig.serial == []
    assert len(rig.prompts) == 2 and 'rescan' in rig.prompts[0]
    assert 'No Espressif USB board found.' in capsys.readouterr().out


def test_missing_usb_id_cannot_authorize_erase_by_port_name_alone(rig, monkeypatch, capsys):
    rig.plug('node1')
    rig.ports[0].serial_number = None
    probes = []
    monkeypatch.setattr(rig.boards, 'read_mac', lambda port: probes.append(port) or MACS['node1'])
    rig.boards.run()
    assert probes == [PORTS['node1']]
    assert rig.serial == rig.commands == []
    assert 'Cannot safely identify' in capsys.readouterr().out


@pytest.mark.parametrize('role,method', [
    ('node1', 'saved'), ('node2', 'query'), ('node1', 'status'), ('node2', 'stats'),
    ('node1', 'unknown'), ('node2', 'opaque serial'),
])
def test_detection_sources(rig, monkeypatch, role, method):
    rig.plug(role)
    if method == 'opaque serial':
        rig.ports[0].serial_number = 'opaque-usb-serial'

        def read_mac(command, **_options):
            assert command[:7] == [sys.executable, '-m', 'esptool', '--chip', 'esp32s3', '--port', PORTS[role]]
            assert command[7:] == ['read-mac']
            return SimpleNamespace(returncode=0, stdout='MAC: 02:00:00:00:00:02\n')

        monkeypatch.setattr(usb.subprocess, 'run', read_mac)
    if method == 'saved':
        rig.save_roles()
    if method == 'unknown':
        rig.answers.append(role)
    if method not in ('query', 'opaque serial'):
        rig.reply = lambda _, line: (
            ['RSL: STATUS2 = {"StatusFWR":{"Version":"15.4.0(firealarm)"}}\n']
            if method == 'status' and line == 'Status 2' else
            ['late task {"ev":"stats","at":2000}\n'] if method == 'stats' and line == 'Status 2' else [])
    rig.ports.append(SimpleNamespace(vid=0x1234, device='/dev/cu.other', serial_number='foreign'))
    assert rig.boards.detect(rig.boards.esp_ports(), set(), set(MACS)) == [
        board(role, erase=method == 'unknown')]
    assert rig.commands == rig.logins == []


@pytest.mark.parametrize('choice', ['node1', 'node2', 'skip'])
def test_saved_role_conflict_requires_choice(rig, choice, capsys):
    rig.plug('node1')
    rig.boards.records[MACS['node1']] = {'role': 'node2'}
    rig.answers.append(choice)
    result = rig.boards.detect(rig.ports, set(), set(MACS))
    assert 'saved as node2, but reports node1' in capsys.readouterr().out
    assert result == ([] if choice == 'skip' else [usb.Board(choice, MACS['node1'], PORTS['node1'], True)])


@pytest.mark.parametrize('duplicate', (False, True))
def test_multiple_unknowns_and_duplicate_roles_offer_rescan(rig, capsys, duplicate):
    rig.plug(*MACS)
    rig.reply = lambda _, line: ['{"FireProvision":"node1"}\n'] if duplicate and line == 'FireProvision' else []
    rig.boards.run()
    assert 'rescan' in rig.prompts[-1]
    assert ('same role' if duplicate else 'unknown roles') in capsys.readouterr().out
    assert rig.commands == []


@pytest.mark.parametrize('choice,role', [('4a', 'node1'), ('4b', 'node2')])
def test_single_node_deploy_with_both_plugged_in(rig, monkeypatch, choice, role):
    rig.plug(*MACS)
    rig.app.services.recover = lambda: None
    monkeypatch.setattr(deploy, 'find_mosquitto', lambda name, env: name)
    rig.app.setup.secret = lambda prompt: WIFI_SECRET
    rig.app.state.update(sda_gpio=13, scl_gpio=14)
    if role == 'node1':
        monkeypatch.setattr(deploy, 'find_pio', lambda env: None)
        rig.answers.extend(('lab', '11', '12'))
    else:
        config = rig.paths.firmware / 'include' / 'config.h'
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('#define LOCAL_SMOKE_THRESHOLD_MV 1500\n')
        rig.answers.extend(('', 'lab'))
    rig.answers.extend(('yes', 'yes', '', '192.168.8.1', 'yes'))
    rig.on_poll = lambda: rig.message(pairing.PREFIX + role + '/hello', hello(role))

    assert deploy.main([choice], app=rig.app) == 0
    assert len(rig.commands) == 1 and PORTS[role] in rig.commands[0][0]
    assert rig.logins == [{role}]
    assert set(rig.app.answers.passwords) == {role}
    assert not any('Pair the boards' in prompt or 'Plug in' in prompt for prompt in rig.prompts)
    if role == 'node2':
        assert (rig.app.state['sda_gpio'], rig.app.state['scl_gpio']) == (13, 14)


def test_no_flash_before_confirmation(rig):
    rig.plug(*MACS)
    rig.answers.extend(('no', 'finish'))
    rig.boards.run()
    assert rig.commands == rig.logins == []
    assert all(line in ('', 'FireProvision') for _, line, _ in rig.serial)
    assert not rig.paths.state.exists()


def test_port_swap_after_confirmation_stops_without_writing(rig):
    rig.plug(*MACS)

    def confirm(*_args):
        rig.ports[0].device, rig.ports[1].device = rig.ports[1].device, rig.ports[0].device
        return True

    rig.boards.confirm = confirm
    rig.app.fresh = True
    with pytest.raises(usb.BoardError, match='moved or disappeared'):
        rig.boards.run()
    assert rig.commands == rig.logins == []
    assert not rig.paths.state.exists()


@pytest.mark.parametrize('role,erase', [('node1', False), ('node1', True), ('node2', False), ('node2', True)])
def test_flash_parts_upload_and_durable_erase_marker(rig, role, erase):
    rig.plug(role)
    writes = []

    def run(command):
        if 'erase-flash' in command:
            assert json.loads(rig.paths.state.read_text())['boards'][MACS[role]]['erased'] is True
        elif role == 'node1':
            writes.extend((int(address, 16), usb.Path(path).read_bytes())
                          for address, path in zip(command[8::2], command[9::2]))

    rig.on_command = run
    assert rig.boards.flash(board(role), erase) == PORTS[role]
    assert any('erase-flash' in cmd for cmd, _, _ in rig.commands) is erase
    assert all(PORTS[role] in cmd for cmd, _, _ in rig.commands)
    assert all(not any(secret in repr((cmd, env)) for secret in (WIFI_SECRET, BROKER_SECRET, GATEWAY_SECRET, TOKEN))
               for cmd, env, _ in rig.commands)
    if role == 'node1':
        assert writes == ([(0, rig.image)] if erase else [(0, rig.image[:0x9000]), (0xE000, rig.image[0xE000:])])
    else:
        command, env, _ = rig.commands[-1]
        assert command[-4:] == ['-t', 'upload', '--upload-port', PORTS[role]]
        assert env['PLATFORMIO_BUILD_FLAGS'] == '-DLOCAL_SMOKE_THRESHOLD_MV=1500'


@pytest.mark.parametrize('stale', (False, True))
def test_flash_refuses_bad_image_before_erase(rig, stale):
    rig.plug('node1')
    rig.write_image(rig.make_image(0x3000))
    if not stale:
        rig.app.state['node1_build']['image_sha256'] = deploy.sha256_file(rig.paths.node1_image)
    with pytest.raises(usb.BoardError, match='missing or stale' if stale else 'NVS partition'):
        rig.boards.flash(board('node1'), True)
    assert rig.commands == []
    assert not rig.paths.state.exists()


@pytest.mark.parametrize('failure', ['down', 'wrong address', 'length'])
def test_preflight_stops_before_usb(rig, failure):
    rig.plug('node1')
    if failure == 'down':
        rig.broker_health = False
    elif failure == 'wrong address':
        rig.app.answers.address = '192.168.8.2'
    else:
        rig.app.answers.ssid = '\x01' * 32
        rig.app.answers.wpass = '\x01' * 63
        rig.app.answers.passwords['node1'] = '\x01' * 64
    with pytest.raises(usb.BoardError, match='Add option 3' if failure != 'length' else '799.*mpass, wpass, ssid'):
        rig.boards.run()
    assert rig.commands == rig.serial == []


@pytest.mark.parametrize('failure,when', [
    ('interrupt', 'FireProvision'), ('interrupt', 'GPIOs'), ('interrupt', 'SetOption2 0'),
    ('interrupt', 'Rule1 0'), ('interrupt', 'Rule1 "'), ('interrupt', 'Backlog'),
    ('interrupt', 'WebLog 0'), ('interrupt', 'MqttLog 0'), ('interrupt', 'SysLog 0'),
    ('interrupt', 'FireProvision {'), ('no role', 'FireProvision'), ('no log ack', 'MqttLog 0'),
    ('refused', 'FireProvision {'), ('reflected', 'FireProvision {'), ('no reply', 'FireProvision {'),
])
def test_abort_or_refusal_before_acceptance_preserves_broker_password_file(rig, capsys, failure, when):
    rig.plug('node1')

    def reply(role, line):
        if line == when or (when in ('Backlog', 'FireProvision {') and line.startswith(when)):
            if failure == 'interrupt':
                raise KeyboardInterrupt
            if failure == 'refused':
                return ['RSL: RESULT = {"FireProvision":"invalid JSON"}\n']
            if failure == 'reflected':
                return [json.dumps({'FireProvision': WIFI_SECRET}) + '\n']
            return []
        return rig.reply_to_console(role, line)

    rig.reply = reply
    with pytest.raises(KeyboardInterrupt if failure == 'interrupt' else usb.BoardError) as error:
        rig.boards.configure(board('node1'), PORTS['node1'])
    assert rig.logins == rig.restarts == []
    assert rig.passwd.read_bytes() == rig.original_passwd
    if failure == 'no reply':
        assert sum(line.startswith('FireProvision ') for _, line, _ in rig.serial) == 3
    captured = capsys.readouterr()
    for secret in (WIFI_SECRET, BROKER_SECRET, TOKEN):
        assert secret not in str(error.value) + captured.out + captured.err


@pytest.mark.parametrize('failure', ['failure', 'interrupt'])
def test_interruption_after_acceptance_names_board_and_option(rig, capsys, failure):
    rig.plug('node2')

    def set_logins(_logins):
        if failure == 'failure':
            raise RuntimeError(BROKER_SECRET)
        raise KeyboardInterrupt

    rig.app.services.set_logins = set_logins
    with pytest.raises(usb.BoardError if failure == 'failure' else KeyboardInterrupt) as error:
        rig.boards.configure(board('node2'), PORTS['node2'])
    captured = capsys.readouterr()
    assert './deploy.sh node2' in captured.out
    assert BROKER_SECRET not in captured.out + captured.err + str(error.value)


@pytest.mark.parametrize('reply_lost', (False, True))
def test_node1_login_changes_after_acceptance_without_echo_or_rapid_reboots(rig, capsys, reply_lost):
    rig.plug('node1')
    rig.answers.extend(('yes', 'finish'))

    def answer(role, line):
        if reply_lost and line.startswith('FireProvision '):
            rig.boots.append(rig.clock)
            return ['FIREPROVISION ' + line[14:] + '\n', '00:00:00.003 Project firealarm\n']
        return rig.reply_to_console(role, line)

    def send_hello():
        rig.message(pairing.PREFIX + 'node1/hello', hello('node1'))
        rig.on_poll = lambda: None

    rig.reply = answer
    rig.on_poll = send_hello
    rig.boards.run()
    setup_lines = [line for _, line, _ in rig.serial]
    settings = [i for i, line in enumerate(setup_lines) if line.startswith('FireProvision ')]
    assert len(settings) == 1
    assert setup_lines[settings[0] - 1] == 'FireProvision'
    assert [line for line in setup_lines if line.endswith('Log 0')] == ['WebLog 0', 'MqttLog 0', 'SysLog 0']
    assert setup_lines[-1] == 'WebLog 2'
    assert rig.boots[1] - rig.boots[0] >= 12
    assert rig.logins == [{'node1'}]
    assert rig.passwd.read_text().splitlines()[-1] == 'node2:old-hash'
    assert json.loads(rig.paths.state.read_text())['boards'] == {MACS['node1']: {'role': 'node1'}}
    captured = capsys.readouterr()
    for secret in (WIFI_SECRET, BROKER_SECRET, GATEWAY_SECRET, TOKEN):
        assert secret not in captured.out + captured.err + rig.paths.state.read_text()
    assert 'Roles not set up this run: node2.' in captured.out


def test_node1_verifies_both_pins_and_retries_without_short_restarts(rig):
    rig.plug('node1')

    def reply(role, line):
        if line == 'GPIO11':
            return ['{"GPIO11":{"None":0}}\n']
        if line == 'GPIO12':
            return ['{"GPIO12":{"I2C SCL1":352}}\n']
        if line == 'Status 10':
            return ['{"StatusSNS":{}}\n']
        return rig.reply_to_console(role, line)

    rig.reply = reply
    with usb.Console(rig.boards, MACS['node1'], PORTS['node1']) as console:
        rig.boards.verify_pins(console, (320, 352))
    lines = [line for _, line, _ in rig.serial]
    assert lines[:4] == ['', 'GPIO11', 'GPIO12', 'Backlog GPIO11 320; GPIO12 352']
    assert lines.count('I2CDriver43 1') == 1
    assert rig.boots[1] - rig.boots[0] >= 12


def test_boards_can_be_swapped_on_one_cable_and_both_verified(rig):
    rig.plug('node1')
    choices = {'node1': False, 'node2': False}

    def prompt(message):
        if 'Confirm this board' in message:
            return 'yes'
        if 'choose next' in message:
            rig.plug('node2')
            rig.ports[0].device = PORTS['node1']
            rig.roles[PORTS['node1']] = 'node2'
            return 'next'
        raise AssertionError('unexpected deployment prompt')

    def hello_after_restart():
        role = 'node1' if len(rig.restarts) == 1 else 'node2'
        if not choices[role]:
            rig.message(pairing.PREFIX + role + '/hello', hello(role))
            choices[role] = True

    rig.app.command_runner = lambda command, **_: rig.commands.append(command) or 0
    rig.app.setup.ask = prompt
    rig.on_poll = hello_after_restart
    rig.boards.run()
    assert rig.boards.saved_roles() == MACS
    assert rig.logins == [{'node1'}, {'node2'}]
    assert all(PORTS['node1'] in command for command in rig.commands)


def test_settings_rechecks_port_after_immediate_role_query(rig):
    rig.plug(*MACS)

    def swap(role, line):
        if line == 'FireProvision':
            rig.ports[0].device, rig.ports[1].device = rig.ports[1].device, rig.ports[0].device
        return rig.reply_to_console(role, line)

    rig.reply = swap
    with usb.Console(rig.boards, MACS['node2'], PORTS['node2']) as console:
        with pytest.raises(usb.BoardError, match='moved or disappeared'):
            console.send_settings(board('node2'), usb.settings_line(rig.app.answers, 'node2'))
    assert rig.logins == []
    assert not any(line.startswith('FireProvision ') for _, line, _ in rig.serial)


def test_verification_ignores_old_retained_and_wrong_mac_hellos(rig):
    rig.plug('node2')
    rig.restarts.append(rig.clock)
    topic = pairing.PREFIX + 'node2/hello'
    rig.message(topic, hello('node2'), age=1)
    rig.message(topic, hello('node2'), retained=True)
    rig.message(topic, hello('node2', mac=MACS['node1']))
    rig.message(usb.NODE2_STATE, 'Online', retained=True)
    with usb.Console(rig.boards, MACS['node2'], PORTS['node2']) as console:
        assert rig.boards.verify(console, board('node2')) == 'wifi'


@pytest.mark.parametrize('role', tuple(MACS))
@pytest.mark.parametrize('reason', ['storage USB', 'storage MQTT', 'wifi', 'broker'])
def test_verification_diagnoses_timeout(rig, role, reason):
    rig.plug(role)
    if reason == 'storage MQTT':
        topic = usb.SENSOR if role == 'node1' else usb.NODE2_STATE
        rig.message(topic, {'valid': True})
    rig.reply = lambda _, line: [json.dumps({'StatusSTS': {'Wifi': {}} if reason == 'broker' else {}}) + '\n'
                                ] if line == 'Status 11' else []
    with usb.Console(rig.boards, MACS[role], PORTS[role]) as console:
        if reason == 'storage USB':
            console.serial.pending.append(
                '00:00:00.100 FIR: pairing storage fault\n' if role == 'node1' else 'pair: storage fault\n')
            if role == 'node2':
                console.serial.pending.append('boot: mode=production\n')
        if reason == 'broker' and role == 'node2':
            console.serial.pending.append('wifi: connected ip=192.168.8.3\n')
        assert rig.boards.verify(console, board(role)) == reason.split()[0]


def advance_journal(rig, receiver, generations, macs=MACS):
    for role, generation in generations.items():
        receiver.receive(pairing.PREFIX + role + '/hello',
                         json.dumps(hello(role, generation, macs[role])).encode())


def seed_pair(rig, states, confirmed=False, macs=MACS):
    rig.save_roles()
    peer = pairing.Pairing(rig.boards.journal)
    advance_journal(rig, peer, dict.fromkeys(MACS, 0), macs)
    if states is None:
        return peer
    snapshot = pairing.snapshot(rig.boards.journal)
    pairing.update(rig.boards.journal, snapshot['revision'], 'approve', 6)
    if states != 'pending':
        for role in MACS:
            topic, op = pairing.PREFIX + role, ('hello', 'ack')
            peer.receive(topic + '/' + op[0], json.dumps(hello(role, mac=macs[role])).encode())
            ack = dict(v=1, nonce='a' * 32, generation=1, state='staged')
            peer.receive(topic + '/' + op[1], json.dumps(ack).encode())
        if states == 'active':
            for role in MACS:
                ack = dict(v=1, nonce='a' * 32, generation=1, state='active')
                peer.receive(pairing.PREFIX + role + '/ack', json.dumps(ack).encode())
            advance_journal(rig, peer, dict.fromkeys(MACS, 1), macs)
        if confirmed:
            snapshot = pairing.snapshot(rig.boards.journal)
            pairing.update(rig.boards.journal, snapshot['revision'], 'confirm')
    return peer


@pytest.mark.parametrize('states,confirmed,erased,kind,expected', [
    (None, False, False, 'equal', 'approve'),
    ('staged', False, True, 'lower', 'rotate'),
    ('active', True, False, 'replaced', 'rotate'),
    ('active', True, False, 'higher', 'rotate'),
    ('active', True, False, 'lower', 'rotate'),
    ('pending', False, False, 'lower', 'wait'),
    ('staged', False, False, 'lower', 'wait'),
    ('active', False, False, 'equal', 'confirm'),
    ('active', True, False, 'equal', 'paired'),
])
def test_pairing_action_table_uses_real_journal(rig, states, confirmed, erased, kind, expected):
    earlier = dict(MACS, node1='020000000009') if kind == 'replaced' else MACS
    seed_pair(rig, states, confirmed, earlier)
    if erased:
        rig.boards.records[MACS['node2']]['erased'] = True
        rig.app.save_state()
        # A later invocation only has the persisted mark.
        rig.app.state = deploy.load_state(rig.paths.state)
        rig.boards = usb.Boards(rig.app)
    snapshot = pairing.snapshot(rig.boards.journal)
    live = dict.fromkeys(MACS, {'lower': 0, 'higher': 2}.get(kind, 1))
    assert rig.boards.pair_action(snapshot['approved'], MACS, live) == expected


def test_pair_ignores_old_journal_hellos(rig, capsys):
    seed_pair(rig, None)
    rig.advance(1)
    rig.boards.pair()
    assert 'waiting for two new hellos' in capsys.readouterr().out
    assert pairing.snapshot(rig.boards.journal)['approved'] is None


def test_pair_refuses_fresh_hello_with_other_mac(rig):
    peer = seed_pair(rig, None)
    rig.on_poll = lambda: advance_journal(rig, peer, {'node2': 0}, dict(MACS, node2='020000000009'))
    with pytest.raises(usb.BoardError, match='disagrees with the verified USB MAC'):
        rig.boards.pair()
    assert pairing.snapshot(rig.boards.journal)['approved'] is None


@pytest.mark.parametrize('healthy', (False, True))
def test_pair_requires_three_consecutive_healthy_messages(rig, monkeypatch, healthy, capsys):
    peer = seed_pair(rig, 'active')
    rig.advance(1)

    def hello_again():
        if rig.clock % 10 == 0:
            advance_journal(rig, peer, dict.fromkeys(MACS, 1))

    def check(_host, _port, _user, _secret, topic, timeout, *, payload_test):
        assert topic == usb.NODE2_STATE and timeout == 90
        states = [False, False, True, False, False, not healthy]
        accepted = [payload_test(json.dumps({'linkFault': fault}).encode()) for fault in states]
        assert accepted == [False] * 5 + [healthy]
        return 'ok' if healthy else 'unreachable'

    rig.on_poll = hello_again
    monkeypatch.setattr(usb, 'mqtt_check', check)
    rig.boards.pair()
    assert pairing.snapshot(rig.boards.journal)['approved']['confirmed'] is healthy
    assert ('paired and confirmed' if healthy else 'three healthy encrypted frames') in capsys.readouterr().out


def test_staged_timeout_offers_rotation_with_its_own_confirmation(rig, capsys):
    peer = seed_pair(rig, 'staged')
    rig.advance(1)
    rig.message(usb.NODE1_STATE, {'Wifi': {'Channel': 9}})
    rig.on_poll = lambda: advance_journal(rig, peer, dict.fromkeys(MACS, 0)) if rig.clock % 30 == 0 else None
    rig.answers.extend(('', 'no'))
    rig.boards.pair()
    assert 'default 9' in rig.prompts[-2]
    assert 'Rotate?' in rig.prompts[-1]
    captured = capsys.readouterr().out
    assert 'only sends keys to pending' in captured
    assert 'gateway/README.md#esp-now-pairing' in captured
    assert pairing.snapshot(rig.boards.journal)['approved']['generation'] == 1
