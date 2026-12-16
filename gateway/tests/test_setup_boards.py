import pytest
from urllib.error import URLError

import setup_boards as s


@pytest.mark.parametrize('field,good,bad', [
    ('ssid', ['a', 'x' * 32], ['', 'x' * 33, 'é' * 17]),
    ('wpass', ['', 'x' * 8, 'x' * 63], ['x' * 7, 'x' * 64]),
    ('user', ['x', 'x' * 32], ['', 'x' * 33]),
    ('mpass', ['x', 'x' * 64], ['', 'x' * 65]),
])
def test_fields(field, good, bad):
    assert all(s.valid_field(field, value) for value in good)
    assert not any(s.valid_field(field, value) for value in bad)


@pytest.mark.parametrize('address,valid', [('192.168.4.2', True), ('8.8.8.8', True),
    ('127.0.0.1', False), ('0.0.0.0', False), ('224.0.0.1', False),
    ('240.0.0.1', False), ('localhost', False), ('1.2.3.999', False)])
def test_host(address, valid):
    assert s.valid_field('host', address) == valid


def test_default(tmp_path):
    file = tmp_path / 'hotspot.conf'
    file.write_text('listener 1883 192.168.1.1\nlistener 8883 192.168.8.1\n')
    assert s.hotspot_default(file) == '192.168.8.1'
    assert s.hotspot_default(tmp_path / 'absent') == ''


class Portal:
    def __init__(self, board='node1', events=()):
        self.board, self.events = board, list(events)
        self.configs = []

    def __call__(self, method, url, data=None):
        if self.events:
            event = self.events.pop(0)
            if isinstance(event, Exception):
                raise event
            return self.identity(url, *event)
        if url.endswith('/api/config'):
            self.configs.append(data.copy())
            return 200, {'saved': True}
        if url.endswith('/api/production'):
            return 200, {'rebooting': True}
        return self.identity(url, 200, {'wifi': 'ok', 'ip': '192.168.8.2'})

    def identity(self, url, code, body):
        # Current firmware adds role and id to every setup-status reply.
        if url.endswith('/api/setup-status') and 'role' not in body and 'id' not in body:
            body = {**body, 'role': self.board, 'id': 'a1b2c3'}
        return code, body


def setup(portal, answers=(), secrets=()):
    answers, secrets = iter(answers), iter(secrets)
    app = s.Setup(ask=lambda prompt: next(answers), secret=lambda prompt: next(secrets),
                  request=portal, sleep=lambda n: None)
    app.settings = dict(ssid='lab', wpass='wifi-secret', host='192.168.8.1', user='node1', mpass='mqtt-secret')
    return app


@pytest.mark.parametrize('board', ['node1', 'node2'])
def test_provision_success(board):
    portal = Portal(board, [(200, {}), (200, {}), (200, {'wifi': 'testing'}),
                            (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), (200, {'rebooting': True})])
    assert setup(portal, ['']).provision(board) == '192.168.8.2'


def test_poll_disconnect():
    portal = Portal(events=[(200, {}), (200, {}), URLError('offline'),
                            (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), (200, {'rebooting': True})])
    assert setup(portal, ['', '']).provision('node1') == '192.168.8.2'


def test_fail_retry():
    portal = Portal(events=[(200, {}), (200, {}), (200, {'wifi': 'fail'}), (200, {}),
                            (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), (200, {'rebooting': True})])
    assert setup(portal, ['', 'retry', 'newssid'], ['newpass88', 'newpass88']).provision('node1')


def test_reset_success():
    portal = Portal(events=[(200, {}), (200, {}), (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), ConnectionResetError()])
    assert setup(portal, ['']).provision('node1')


def test_wrong_board_then_retry(capsys):
    portal = Portal('node2')
    answers = iter(['', 'retry', ''])

    def ask(prompt):
        answer = next(answers)
        if answer == 'retry':
            portal.board = 'node1'
        return answer

    app = setup(portal)
    app.ask = ask
    assert app.provision('node1') == '192.168.8.2'
    assert 'Wrong board' in capsys.readouterr().out
    assert len(portal.configs) == 1


def status(board, board_id='a1b2c3'):
    return {'wifi': 'idle', 'ip': '', 'role': board, 'id': board_id}


def test_role_match(capsys):
    portal = Portal('node1', [(200, status('node1')), (200, {'saved': True}),
                              (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), (200, {'rebooting': True})])
    assert setup(portal, ['']).provision('node1') == '192.168.8.2'
    assert 'Connected to FireAlarm-Node1-a1b2c3' in capsys.readouterr().out


def test_role_mismatch_retry_then_right_board(capsys):
    portal = Portal('node2', [(200, status('node1')), (200, status('node2', '0a0b0c')),
                              (200, {'saved': True}), (200, {'wifi': 'ok', 'ip': '192.168.8.2'}),
                              (200, {'rebooting': True})])
    assert setup(portal, ['', 'retry', '']).provision('node2') == '192.168.8.2'
    output = capsys.readouterr().out
    assert 'Wrong board' in output
    assert 'Connected to FireAlarm-Node2-0a0b0c' in output


@pytest.mark.parametrize('body', [
    {'wifi': 'idle', 'ip': '', 'id': 'a1b2c3'},
    status('node3'),
    status('node1', 'A1B2C3'),
    status('node1', 'a1b2c'),
    status('node1', 'a1b2c3d'),
    {'wifi': 'idle', 'ip': '', 'role': 'node1'},
    {'wifi': 'idle', 'ip': '', 'role': 'node1', 'id': None},
    {'wifi': 'idle', 'ip': '', 'role': None, 'id': 'a1b2c3'},
])
def test_malformed_role_or_id_is_unrecognized(body, capsys):
    portal = Portal('node1', [(200, body)])
    assert setup(portal, ['', 'abort']).provision('node1') is None
    assert not portal.configs
    assert 'unrecognized portal' in capsys.readouterr().out


def test_production_timeout_is_uncertain(capsys):
    portal = Portal(events=[(200, {}), (200, {}), (200, {'wifi': 'ok', 'ip': '192.168.8.2'}),
                            TimeoutError('sensitive detail')])
    assert setup(portal, ['']).provision('node1') is None
    output = capsys.readouterr().out
    assert 'activation is uncertain' in output
    assert 'sensitive detail' not in output


def test_main_reports_only_exception_class(monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['setup_boards.py'])
    def fail(*args):
        raise TimeoutError('sensitive detail')
    monkeypatch.setattr(s.Setup, 'run', fail)
    assert s.main() == 1
    output = capsys.readouterr()
    assert output.out == 'Setup stopped: TimeoutError\n'
    assert not output.err


def test_node2_status_prints_only_last_poll(capsys):
    responses = iter([(200, {'mqttConnected': False, 'linkFault': True, 'ip': '192.168.8.2'}),
                      (200, {'mqttConnected': True, 'linkFault': False, 'ip': '192.168.8.3'})])
    app = setup(lambda *args: next(responses))
    assert app.verify('node2', '192.168.8.2', '', 8883, '', '')
    output = capsys.readouterr().out
    assert output.count('node2:') == 1
    assert 'mqttConnected=True, linkFault=False, ip=192.168.8.3' in output


def test_conflict_retry():
    portal = Portal(events=[(200, {}), (200, {}), (200, {'wifi': 'ok', 'ip': '192.168.8.2'}),
                            (409, {}), (200, {}), (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), (200, {'rebooting': True})])
    assert setup(portal, ['', 'retry']).provision('node1')


def test_config_error_and_no_secrets(capsys):
    portal = Portal(events=[(200, {}), (400, {'error': 'mqtt password must be 1-64 chars'}),
                            (200, {}), (200, {'wifi': 'ok', 'ip': '192.168.8.2'}), (200, {'rebooting': True})])
    assert setup(portal, [''], ['replacement-secret', 'replacement-secret']).provision('node1')
    output = capsys.readouterr()
    assert all(secret not in output.out + output.err for secret in ('wifi-secret', 'mqtt-secret', 'replacement-secret'))


def test_exit_rules(monkeypatch):
    app = setup(None, ['lab', '192.168.8.1', '', 'no', ''])
    app.secret = lambda _: 'password1'
    monkeypatch.setattr(s, 'load_dotenv', lambda *_: None)
    monkeypatch.setattr(app, 'provision', lambda _: '192.168.8.2')
    monkeypatch.setattr(app, 'verify', lambda *args: True)
    assert app.run('node1') == 0
    app = setup(None, ['lab', '192.168.8.1', '', 'no'])
    app.secret = lambda _: 'password1'
    monkeypatch.setattr(app, 'provision', lambda _: None)
    assert app.run('node1') == 1


def test_both_boards_complete(monkeypatch, capsys):
    monkeypatch.setattr(s, 'load_dotenv', lambda *_: None)
    monkeypatch.delenv('LOCAL_MQTT_USERNAME', raising=False)
    monkeypatch.delenv('LOCAL_MQTT_PASSWORD', raising=False)
    calls = []
    current = {'board': 'node1', 'poll': 0}

    def request(method, url, data=None):
        if url.startswith(s.AP):
            if url.endswith('/api/config'):
                calls.append(data['user'])
                current['poll'] = 0
                return 200, {'saved': True}
            if url.endswith('/api/production'):
                current['board'] = 'node2'
                return 200, {'rebooting': True}
            current['poll'] += 1
            body = {'wifi': 'testing'} if current['poll'] == 2 else {'wifi': 'ok', 'ip': '192.168.8.2'}
            return 200, {**body, 'role': current['board'], 'id': 'a1b2c3'}
        return 200, {'mqttConnected': True, 'linkFault': False, 'ip': '192.168.8.2'}

    app = setup(request, ['lab', '192.168.8.1', '', '', 'no', '', '', ''],
                ['wifi-secret', 'wifi-secret', 'node1-secret', 'node1-secret', 'node2-secret', 'node2-secret'])
    assert app.run('both') == 0
    assert calls == ['node1', 'node2']
    captured = capsys.readouterr()
    assert all(p not in captured.out + captured.err for p in ('wifi-secret', 'node1-secret', 'node2-secret'))
    assert 'skipped' in captured.out


def test_error_path_never_reflects_secret(capsys):
    portal = Portal(events=[(200, {}), (400, {'error': 'mqtt password must be wifi-secret'}), (500, {})])
    app = setup(portal, ['', 'newssid', '192.168.8.1', 'node1'],
                ['wifi-secret', 'wifi-secret', 'mqtt-secret', 'mqtt-secret'])
    assert app.provision('node1') is None
    captured = capsys.readouterr()
    assert 'wifi-secret' not in captured.out + captured.err
    assert 'mqtt-secret' not in captured.out + captured.err
