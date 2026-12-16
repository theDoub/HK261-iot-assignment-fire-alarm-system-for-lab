import errno
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from dotenv import dotenv_values

import deploy_services as services
import setup_boards
from deploy import Deploy, Paths, find_mosquitto, local_addresses


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('npm_config_cache', str(tmp_path / 'npm'))
    monkeypatch.setenv('COREIOT_GATEWAY_TOKEN', '')
    (tmp_path / 'home').mkdir()
    paths = Paths(tmp_path / 'repo')
    paths.frontend.mkdir(parents=True)
    (paths.gateway / 'tls').mkdir(parents=True)
    here = Path(__file__).resolve().parents[1]
    for name in ('.env.example', 'create-tls.sh'):
        shutil.copy2(here / name, paths.gateway / name)
    app = Deploy(paths=paths)
    app.answers.address = '192.0.2.2'
    app.answers.passwords['gateway'] = secrets.token_urlsafe(24)
    return app


def files(app):
    return {relative: path.read_bytes() if (path := app.paths.gateway / relative).exists() else None
            for relative in services.ROLLBACK_FILES}


def test_wrong_address_returns_to_question_and_port_conflict_preserves_files(app, monkeypatch, capsys):
    manager = app.services
    app.answers.address = '0.0.0.0'
    paths = app.paths
    paths.env_file.write_text('GATEWAY_API_HOST=0.0.0.0\nGATEWAY_API_PORT=8195\n')
    before = files(app)
    asked = []

    def ask():
        asked.append(True)
        app.answers.address = '192.0.2.123'

    class AddressProbe:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def bind(self, address):
            assert address == ('192.0.2.123', 0)

    checked = []

    def reserve(host, port):
        checked.append((host, port))
        if port == 8195:
            raise OSError(errno.EADDRINUSE, 'in use')

    monkeypatch.setattr(app, 'ask_address', ask)
    monkeypatch.setattr(services.socket, 'socket', lambda *_: AddressProbe())
    monkeypatch.setattr(services, '_reserve', reserve)
    monkeypatch.setattr(services, '_listeners', lambda port: [(12345, 'other-server', '0.0.0.0')])
    with pytest.raises(services.ServiceError, match=r'8195.*PID 12345 \(other-server\)'):
        manager.deploy(app)
    assert asked == [True]
    assert 'not available on this laptop' in capsys.readouterr().out
    assert checked == [('127.0.0.1', 8883), ('192.0.2.123', 8883), ('0.0.0.0', 8195)]
    assert files(app) == before
    assert not manager.run_dir.exists()


@pytest.mark.parametrize(('family', 'address', 'v6_only', 'conflict'), [
    (socket.AF_INET, '0.0.0.0', None, True),
    (socket.AF_INET, '127.0.0.1', None, True),
    (socket.AF_INET, None, None, False),
    (socket.AF_INET6, '::', 0, True),
    (socket.AF_INET6, '::', 1, False),
])
def test_preflight_checks_which_addresses_a_listener_covers(app, monkeypatch, family, address, v6_only, conflict):
    if not shutil.which('lsof') and not shutil.which('ss'):
        pytest.skip('listener inspection requires lsof or ss')
    if address is None:
        available = local_addresses()
        if not available:
            pytest.skip('no second local address is available')
        address = available[0][1]
    try:
        listener = socket.socket(family, socket.SOCK_STREAM)
    except OSError as exc:
        if exc.errno == errno.EAFNOSUPPORT:
            pytest.skip('IPv6 is unavailable')
        raise
    with listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if v6_only is not None:
            listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, v6_only)
        try:
            listener.bind((address, 0))
        except OSError as exc:
            if exc.errno == errno.EADDRNOTAVAIL:
                pytest.skip('test address is unavailable')
            raise
        listener.listen()
        port = listener.getsockname()[1]
        app.answers.address = '127.0.0.1'
        app.paths.env_file.write_text(f'GATEWAY_API_HOST=127.0.0.1\nGATEWAY_API_PORT={port}\n')
        monkeypatch.setattr(services, 'valid_field', lambda *_: True)
        reserve = services._reserve
        monkeypatch.setattr(services, '_reserve',
                            lambda host, check_port, **opts: reserve(host, check_port, **opts)
                            if check_port == port else None)
        if conflict:
            with pytest.raises(services.ServiceError, match=rf'{port}.*PID {os.getpid()} \('):
                app.services._preflight(app)
        else:
            app.services._preflight(app)


def test_lsof_reports_foreign_listener_after_owned_listener(app, monkeypatch):
    app.answers.address = '127.0.0.1'
    app.paths.env_file.write_text('GATEWAY_API_HOST=127.0.0.1\nGATEWAY_API_PORT=8195\n')
    output = ('p12345\ncowned\nf3\ntIPv4\nn127.0.0.1:8195\n'
              'p23456\ncforeign\nf4\ntIPv4\nn*:8195\n'
              'p34567\ncother-address\nf5\ntIPv4\nn127.0.0.2:8195\n')
    monkeypatch.setattr(services.shutil, 'which', lambda name: '/usr/sbin/lsof' if name == 'lsof' else None)
    monkeypatch.setattr(services.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(stdout=output))
    monkeypatch.setattr(services, 'valid_field', lambda *_: True)
    monkeypatch.setattr(services, '_process_group', lambda pid: pid)
    monkeypatch.setattr(app.services, '_record', lambda name: {'pgid': 12345} if name == 'gateway' else None)

    def reserve(host, port):
        if port == 8195:
            raise OSError(errno.EADDRINUSE, 'in use')

    monkeypatch.setattr(services, '_reserve', reserve)
    with pytest.raises(services.ServiceError, match=r'8195.*PID 23456 \(foreign\)') as error:
        app.services._preflight(app)
    assert 'owned' not in str(error.value)
    assert 'other-address' not in str(error.value)


@pytest.fixture
def installed(app, monkeypatch):
    manager = app.services
    for relative in ('tls/broker.key', 'tls/broker.crt', '.env'):
        (app.paths.gateway / relative).write_text(f'original {relative}\n')
    original = files(app)
    running = {name: original for name in services.SERVICES}
    monkeypatch.setattr(manager, '_preflight', lambda app: None)
    monkeypatch.setattr(manager, '_record', running.get)
    monkeypatch.setattr(manager, '_stop', lambda name: running.pop(name, None))
    monkeypatch.setattr(manager, '_restart', lambda name: running.update({name: files(app)}))
    monkeypatch.setattr(manager, '_broker_ok', lambda *args: True)
    monkeypatch.setattr(manager, '_health', lambda *args: {'localMqttConnected': True})
    monkeypatch.setattr(manager, '_dashboard_ok', lambda: True)
    monkeypatch.setattr(manager, 'status', lambda: None)

    def replace(relative):
        (app.paths.gateway / relative).write_text(f'replacement {relative}\n')

    def certificate(*args, **kwargs):
        for relative in services.ROLLBACK_FILES[:3]:
            replace(relative)

    monkeypatch.setattr(manager, 'create_certificate', certificate)
    monkeypatch.setattr(manager, '_set_logins', lambda _: replace('mosquitto.passwd'))
    monkeypatch.setattr(manager, '_write_env', lambda _: replace('.env'))
    return original, running


@pytest.mark.parametrize(('operation', 'when'), [
    ('_snapshot', None), ('create_certificate', None), ('_set_logins', None), ('_write_env', None),
    ('_restart', 'mosquitto'), ('_wait', 'mosquitto'), ('_restart', 'gateway'), ('_wait', 'gateway'),
    ('_restart', 'dashboard'), ('_wait', 'dashboard'),
])
def test_interrupt_restores_files_and_running_services_and_can_retry(app, installed, monkeypatch, operation, when):
    manager = app.services
    before, running = installed
    original = getattr(manager, operation)
    hit = False

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        nonlocal hit
        if not hit and (when is None or args[0] == when):
            hit = True
            raise KeyboardInterrupt

    monkeypatch.setattr(manager, operation, interrupt)
    with pytest.raises(KeyboardInterrupt):
        manager.deploy(app)
    assert files(app) == before
    assert running == {name: before for name in services.SERVICES}
    assert not list(manager.run_dir.glob('rollback*'))
    manager.deploy(app)
    assert files(app) != before
    assert not list(manager.run_dir.glob('rollback*'))


def test_interrupt_during_snapshot_copy_discards_incomplete_snapshot(app, installed, monkeypatch):
    manager = app.services
    before, running = installed
    copy = shutil.copy2

    def interrupt(*args):
        copy(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(shutil, 'copy2', interrupt)
        with pytest.raises(KeyboardInterrupt):
            manager.deploy(app)
    assert files(app) == before
    assert running == {name: before for name in services.SERVICES}
    assert not list(manager.run_dir.glob('rollback*'))
    manager.deploy(app)
    assert not list(manager.run_dir.glob('rollback*'))


def test_standalone_recovery_restarts_predeployment_services(app, installed):
    manager = app.services
    before, running = installed
    with manager._locked():
        manager._snapshot()
        manager.create_certificate(app.answers.address)
        manager._set_logins({})
        manager._write_env(app.answers)
        manager._restart('gateway')
        manager._stop('mosquitto')
        manager.rollback.with_suffix('.done').mkdir()
    assert files(app) != before
    manager.recover()
    assert files(app) == before
    assert running == {name: before for name in services.SERVICES}
    assert not list(manager.run_dir.glob('rollback*'))


def test_recover_after_hotspot_address_disappears_and_deploy_again(app, installed, monkeypatch, capsys):
    manager = app.services
    _, running = installed
    app.paths.hotspot_conf.write_text('listener 8883 192.0.2.2\n')
    before = files(app)
    with manager._locked():
        manager._snapshot()
        manager.create_certificate(app.answers.address)
        manager._set_logins({})
        manager._write_env(app.answers)

    restart = manager._restart

    def try_restart(name):
        assert not manager.rollback.exists() or app.answers.address == '192.0.2.3'
        if name == 'mosquitto' and app.paths.hotspot_conf.read_bytes() == before['tls/hotspot.conf']:
            running.pop(name, None)  # The broker exits immediately when its bind fails.
        else:
            restart(name)

    monkeypatch.setattr(manager, '_restart', try_restart)
    monkeypatch.setattr(services.time, 'sleep', lambda _: pytest.fail('Waited for an exited service.'))
    manager.recover()
    assert files(app) == before
    assert not list(manager.run_dir.glob('rollback*'))
    assert set(running) == {'dashboard'}
    warning = capsys.readouterr().err
    assert warning.count('Warning: could not restart mosquitto') == 1
    assert 'mosquitto.log' in warning

    app.answers.address = '192.0.2.3'
    manager.deploy(app)
    assert set(running) == set(services.SERVICES)
    assert not list(manager.run_dir.glob('rollback*'))


def test_undo_keeps_original_error_when_restored_service_fails(app, installed, monkeypatch, capsys):
    manager = app.services
    before, running = installed
    restart = manager._restart

    def fail_gateway(name):
        restart(name)
        if name == 'gateway':
            raise services.ServiceError('Original deployment error' if manager.rollback.exists() else 'Restart error')

    monkeypatch.setattr(manager, '_restart', fail_gateway)
    with pytest.raises(services.ServiceError, match='Original deployment error'):
        manager.deploy(app)
    assert files(app) == before
    assert 'gateway' not in running
    assert not list(manager.run_dir.glob('rollback*'))
    warning, = capsys.readouterr().err.splitlines()
    assert 'could not restart gateway' in warning and 'gateway.log' in warning


def test_tls_single_keeps_identity_and_fresh_replaces_it(app):
    if not shutil.which('openssl'):
        pytest.skip('openssl is not installed')
    manager = app.services
    manager.create_certificate('192.0.2.2')
    before = files(app)
    manager.create_certificate('192.0.2.3')
    single = files(app)
    assert all(single[name] == before[name] for name in services.ROLLBACK_FILES[:2])
    assert single['tls/hotspot.conf'] != before['tls/hotspot.conf']
    manager.create_certificate('192.0.2.3', fresh=True)
    fresh = files(app)
    assert all(fresh[name] != before[name] for name in services.ROLLBACK_FILES[:2])
    assert (app.paths.gateway / 'tls/broker.key').stat().st_mode & 0o777 == 0o600


def test_set_logins_keeps_original_hashes_and_cleans_plaintext(app):
    if not find_mosquitto('mosquitto_passwd'):
        pytest.skip('mosquitto_passwd is not installed')
    manager = app.services
    password = secrets.token_urlsafe(24)
    manager.set_logins({'gateway': password})
    initial = manager.logins_file.read_bytes()
    manager.set_logins({'node1': password})
    merged = manager.logins_file.read_bytes().splitlines()
    if len(merged) != 2 or merged[0] != initial.strip():
        pytest.fail('The login merge altered a prior hash.')
    if any(password.encode() in line for line in merged):
        pytest.fail('The login file contains plaintext.')
    assert manager.logins_file.stat().st_mode & 0o777 == 0o600
    assert manager.run_dir.stat().st_mode & 0o777 == 0o700
    assert not list(manager.run_dir.glob('logins-*'))
    assert not manager.rollback.exists()


def test_set_logins_removes_plaintext_and_backup_on_failure(app, monkeypatch, capsys):
    manager = app.services
    password = secrets.token_urlsafe(24)
    read_backup = False

    def fail(args, **kwargs):
        nonlocal read_backup
        assert len(args) == 3 and args[1] == '-U'
        path = Path(args[-1])
        assert path.parent.stat().st_mode & 0o777 == 0o700
        assert path.stat().st_mode & 0o777 == 0o600
        path.with_suffix('.tmp').write_bytes(path.read_bytes())
        read_backup = True
        return SimpleNamespace(returncode=1, stderr=password.encode())

    monkeypatch.setattr(services.subprocess, 'run', fail)
    monkeypatch.setattr(manager, 'find_mosquitto', lambda *args, **kwargs: 'mosquitto_passwd')
    with pytest.raises(services.ServiceError, match='could not hash') as error:
        manager.set_logins({'gateway': password})
    assert read_backup and not list(manager.run_dir.glob('logins-*'))
    assert not manager.logins_file.exists()
    if password in str(error.value) or password in str(capsys.readouterr()):
        pytest.fail('The login failure exposed the password.')


def test_env_preserves_comments_and_overrides_inherited_variables(app, monkeypatch):
    manager = app.services
    app.paths.env_file.write_text('# keep this comment\nLOCAL_MQTT_PORT=1883\n'
                                  'UNRELATED=present\nGATEWAY_API_PORT=8085\n')
    app.answers.passwords['gateway'] += '${UNSET_VARIABLE}'
    app.answers.dashboard_status = 'set'
    app.answers.dashboard_token = secrets.token_urlsafe(24)
    manager.env.update(LOCAL_MQTT_PORT='1883', UNRELATED='inherited', GATEWAY_API_PORT='8000')
    with manager._locked():
        manager._write_env(app.answers)
    env = dotenv_values(app.paths.env_file)
    assert env['LOCAL_MQTT_PORT'] == '8883'
    assert env['LOCAL_MQTT_HOST'] == '127.0.0.1'
    assert env['LOCAL_MQTT_USERNAME'] == 'gateway'
    assert env['UNRELATED'] == 'present'
    if env['LOCAL_MQTT_PASSWORD'] != app.answers.passwords['gateway'] or env['GATEWAY_API_TOKEN'] != app.answers.dashboard_token:
        pytest.fail('A credential changed when stored in the environment file.')
    assert '# keep this comment' in app.paths.env_file.read_text()
    assert app.paths.env_file.stat().st_mode & 0o777 == 0o600
    assert manager._api_address(env) == ('127.0.0.1', 8085)

    def start(name, command, cwd, inherited):
        assert {'LOCAL_MQTT_PORT', 'UNRELATED', 'GATEWAY_API_PORT'}.isdisjoint(inherited)
        assert inherited['HOME'] == manager.env['HOME']

    monkeypatch.setattr(manager, '_start', start)
    manager._restart('gateway')


def test_health_sends_token_to_configured_address(app):
    token = secrets.token_urlsafe(24) + '日本語'
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received = self.headers.get('X-Gateway-Token', '').encode('latin-1')
            seen.append(self.path == '/api/health' and received == token.encode())
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"localMqttConnected":true}')

        def log_message(self, *_):
            pass

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = threading.Thread(target=server.handle_request)
        server.timeout = 2
        worker.start()
        try:
            settings = dict(GATEWAY_API_HOST='127.0.0.1', GATEWAY_API_PORT=str(server.server_port),
                            GATEWAY_API_TOKEN=token)
            assert app.services._health(settings) == {'localMqttConnected': True}
        finally:
            worker.join(timeout=3)
    assert seen == [True]


def test_stop_real_venv_python_and_npm_group_ignores_stale_record(app):
    if not shutil.which('npm') or not shutil.which('node'):
        pytest.skip('npm and node are required for the process group test')
    manager = app.services
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(manager.venv_python.parents[1])],
                   env=manager.env, check=True, capture_output=True)
    (app.paths.gateway / 'main.py').write_text('import time\ntime.sleep(60)\n')
    (app.paths.frontend / 'package.json').write_text('{"scripts":{"dev":"node index.cjs"}}')
    (app.paths.frontend / 'index.cjs').write_text(
        "require('node:fs').writeFileSync('ready', String(process.pid)); setInterval(() => {}, 500);\n")
    pids = []
    try:
        with manager._locked():
            for name in ('gateway', 'dashboard'):
                manager._restart(name)
                pids.append(manager._record(name)['pid'])
            ready = app.paths.frontend / 'ready'
            deadline = services.time.monotonic() + 10
            while not ready.exists() and services.time.monotonic() < deadline:
                services.time.sleep(.05)
            assert ready.exists()
            child_pid = int(ready.read_text())
            assert os.getpgid(child_pid) == pids[-1]
            stale = dict(manager._record('gateway'), started='a different start time')
            manager._record_path('mosquitto').write_text(json.dumps(stale))
            manager._stop('mosquitto')
            assert services._identity(pids[0])
        manager.stop()
        manager.stop()
        assert not any(services._group_alive(pid) for pid in pids)
    finally:
        manager.stop()


def test_mqtt_payload_predicate_ignores_retained_messages(monkeypatch):
    class Transport:
        def __init__(self, version):
            self.messages = iter([(True, b'expected'), (False, b'other'), (False, b'expected')])

        def username_pw_set(self, *_):
            pass

        def tls_set(self, **_):
            pass

        def tls_insecure_set(self, *_):
            pass

        def subscribe(self, _):
            pass

        def connect(self, *_args, **_kwargs):
            self.on_connect(self, None, None, SimpleNamespace(is_failure=False), None)

        def loop(self, *, timeout):
            retain, payload = next(self.messages)
            self.on_message(self, None, SimpleNamespace(topic='hello', retain=retain, payload=payload))
            return setup_boards.mqtt.MQTT_ERR_SUCCESS

        def disconnect(self):
            pass

    monkeypatch.setattr(setup_boards.mqtt, 'Client', Transport)
    seen = []

    def matches(payload):
        seen.append(payload)
        return payload == b'expected'

    assert setup_boards.mqtt_check('localhost', 8883, 'gateway', '', 'hello', payload_test=matches) == 'ok'
    assert seen == [b'other', b'expected']
