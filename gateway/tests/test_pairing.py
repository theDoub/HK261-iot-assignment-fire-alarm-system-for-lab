import json
import os
import secrets
import select
import shlex
import socket
import ssl
import shutil
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from queue import Queue
from types import SimpleNamespace

import paho.mqtt.client as mqtt
import pytest

import pairing
from pairing import PREFIX, Pairing, approve, journal, status


@pytest.fixture
def root(tmp_path, monkeypatch):
    path = tmp_path / 'private'
    monkeypatch.setattr(pairing, 'ROOT', path)
    return path


def hello(i, generation=0, **changes):
    return dict({'v': 1, 'mac': f'02000000000{i}', 'generation': generation,
                 'nonce': str(i) * 32}, **changes)


def send(service, i, body):
    op = 'ack' if 'state' in body else 'hello'
    replies = service.receive(f'{PREFIX}node{i}/{op}', json.dumps(body).encode())
    return {topic: json.loads(data) for topic, data in replies}


def operator(monkeypatch, *args):
    monkeypatch.setattr(sys, 'argv', ['pairing.py', *args])
    monkeypatch.setattr('builtins.input', lambda prompt: 'yes')
    pairing.main()


def test_recovery_rotation_and_confirmation(root, monkeypatch, capsys):
    service = Pairing(root)
    one, two = [f'{PREFIX}node{i}/config' for i in (1, 2)]
    for i in (1, 2):
        assert not send(service, i, hello(i))
    operator(monkeypatch, 'approve', '--channel', '6')
    assert (root / 'pair.json').stat().st_mode & 0o777 == 0o600
    assert root.stat().st_mode & 0o777 == 0o700
    a = send(service, 1, hello(1))[one]
    b = send(service, 2, hello(2))[two]
    assert a['peer'] == b['mac'] and b['peer'] == a['mac']
    assert a['pmk'] == b['pmk'] and a['lmk'] == b['lmk'] and a['pmk'] != a['lmk']
    assert a['generation'] == b['generation'] == 1 and a['channel'] == b['channel'] == 6
    assert a['action'] == b['action'] == 'stage'
    assert send(service, 1, hello(1))[one] == a
    staged = dict(v=1, generation=1, state='staged', nonce=a['nonce'])
    assert not send(service, 2, staged)  # wrong role
    assert not send(service, 1, staged)
    assert not send(service, 1, dict(staged, state='active'))
    service = Pairing(root)
    assert not send(service, 2, dict(staged, nonce=b['nonce']))  # no current challenge
    assert not send(service, 1, hello(1, nonce='a' * 32))
    fresh = hello(2, nonce='b' * 32)
    assert send(service, 2, fresh)[two] == dict(b, nonce=fresh['nonce'])
    assert not send(service, 2, hello(2))
    assert not send(service, 2, dict(staged, nonce=b['nonce']))
    activation = send(service, 2, dict(staged, nonce=fresh['nonce']))
    assert set(activation) == {one, two}
    for config in activation.values():
        assert set(config) == {'v', 'nonce', 'mac', 'generation', 'action'}
        assert config['action'] == 'activate'
    active = dict(staged, state='active', nonce='a' * 32)
    assert not send(service, 1, active)
    with pytest.raises(SystemExit):
        operator(monkeypatch, 'confirm')
    service = Pairing(root)
    assert send(service, 2, hello(2, 1, nonce='c' * 32))[two]['action'] == 'activate'
    send(service, 2, dict(active, nonce='c' * 32))
    send(service, 1, hello(1, 1, nonce='d' * 32))
    operator(monkeypatch, 'confirm')
    with journal(root) as data:
        assert status(data)['approved']['confirmed']
    replacement = hello(3, nonce='e' * 32)
    assert not send(service, 2, replacement)
    with journal(root) as data:
        assert not data['pair']['confirmed']
    operator(monkeypatch, 'rotate', '--channel', '13')
    rotated = send(service, 2, replacement)[two]
    assert rotated['generation'] == 2 and rotated['channel'] == 13
    assert rotated['pmk'] != b['pmk'] and rotated['lmk'] != b['lmk']
    assert not send(service, 2, hello(2, 1, nonce='f' * 32))
    assert not send(service, 1, active)
    operator(monkeypatch, 'status')
    output = capsys.readouterr().out
    assert all(c[k] not in output for c in (a, rotated) for k in ('pmk', 'lmk', 'nonce'))


@pytest.mark.parametrize('change', [dict(v=True), dict(v=1.0), dict(mac='000000000000'),
    dict(mac='010000000001'), dict(mac='02000000000A'), dict(mac=[]), dict(nonce='bad'),
    dict(generation=True), dict(generation=-1), dict(generation=2**32), dict(role='node2')])
def test_reject_malformed_hello(root, change):
    assert not send(Pairing(root), 1, hello(1, **change))
    assert not root.exists()


def test_approval_and_transport_boundaries(root, gateway, caplog):
    service = gateway.service.local._pairing = Pairing(root)
    client = gateway.local
    topic = PREFIX + 'node1/hello'
    body = json.dumps(hello(1)).encode()
    client.on_message(client, None, SimpleNamespace(topic=topic, payload=body, retain=True))
    for data in [b'{' + b'"v":1,' + body[1:], body.ljust(513), b'\xff', b'null']:
        client.receive(topic, data)
    assert not root.exists()
    client.receive(topic, body)
    send(service, 2, hello(1))
    with journal(root) as data, pytest.raises(ValueError):
        approve(data, 6)
    send(service, 2, hello(2))
    with journal(root) as data:
        for channel in (0, 14):
            with pytest.raises(ValueError):
                approve(data, channel)
        approve(data, 1)
    client.receive(topic, body)
    name, payload, qos, retain = client.published[-1]
    assert (name, qos, retain) == (PREFIX + 'node1/config', 0, False)
    assert len(payload) <= 512 and json.loads(payload)['pmk'] not in caplog.text
    assert not any(name.startswith(PREFIX) for name, *_ in gateway.cloud.published)


@pytest.mark.skipif(os.getenv('PAIRING_DOCKER_TEST') != '1', reason='requires disposable Docker Mosquitto')
@pytest.mark.parametrize('receiver', ['bench_node2', 'node2'])
def test_tls_pairing_acls(tmp_path, receiver):
    """Exercise actual broker delivery, not just SUBACK (which may allow a wildcard)."""
    def run(*args):
        return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()

    src = Path(__file__).resolve().parents[1]
    d = tmp_path / 'gateway'
    d.mkdir()
    for name in ('create-tls.sh', 'mosquitto.conf', 'mosquitto.acl'):
        shutil.copyfile(src / name, d / name)
    with ExitStack() as stack:
        stack.callback(shutil.rmtree, d)
        if receiver == 'node2':
            # Rehearse the exclusive grant move on the disposable copy only.
            acl = d / 'mosquitto.acl'
            bench = ('user bench_node2\n'
                     'topic write lab/pair/v1/node2/hello\n'
                     'topic write lab/pair/v1/node2/ack\n'
                     'topic read lab/pair/v1/node2/config\n')
            original = acl.read_text()
            assert original.count(bench + '\nuser node2\n') == 1
            acl.write_text(original.replace(bench + '\nuser node2\n', bench.replace('bench_node2', 'node2')))

        cid = run('docker', 'run', '-d', '--rm', '-p', '127.0.0.1::8883', '--entrypoint',
                  'tail', 'eclipse-mosquitto:2.0', '-f', '/dev/null')
        stack.callback(run, 'docker', 'rm', '-f', cid)
        ip = run('docker', 'inspect', '--format', '{{.NetworkSettings.Networks.bridge.IPAddress}}', cid)
        port = int(run('docker', 'port', cid, '8883').split(':')[-1])
        run('bash', d / 'create-tls.sh', ip)
        users = {u: secrets.token_hex(16) for u in ('gateway', 'node1', 'bench_node2', 'node2', 'monitor', 'simulator')}
        password_file = d / 'mosquitto.passwd'
        password_file.write_text(''.join(f'{k}:{v}\n' for k, v in users.items()))
        password_file.chmod(0o600)
        run('docker', 'cp', d, cid + ':/tmp/gateway')
        run('docker', 'exec', cid, 'sh', '-ec', 'cd /tmp/gateway; mosquitto_passwd -U mosquitto.passwd; chown -R mosquitto:mosquitto .')
        if receiver == 'node2':
            run('docker', 'exec', '-u', 'mosquitto', cid, 'mosquitto_passwd', '-D',
                '/tmp/gateway/mosquitto.passwd', 'bench_node2')
        broker = subprocess.Popen(['docker', 'exec', '-u', 'mosquitto', '-w', '/tmp', cid,
                                   'mosquitto', '-c', 'gateway/mosquitto.conf'], stderr=subprocess.PIPE, text=True)
        stack.callback(broker.wait, timeout=5)
        stack.callback(broker.terminate)
        assert any(' running' in line for line in broker.stderr)
        # A plaintext CONNECT is rejected at the TLS listener.
        with socket.create_connection(('127.0.0.1', port), timeout=3) as plain:
            plain.sendall(bytes.fromhex('100c00044d5154540402003c0000'))
            try:
                assert plain.recv(1) == b''
            except ConnectionResetError:
                pass

        anonymous = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        anonymous.tls_set(cert_reqs=ssl.CERT_NONE)
        anonymous.tls_insecure_set(True)
        denied = Queue()
        anonymous.on_connect = lambda c, u, flags, rc, props: denied.put(rc.value)
        anonymous.connect('127.0.0.1', port)
        anonymous.loop_start()
        stack.callback(anonymous.loop_stop)
        stack.callback(anonymous.disconnect)
        assert denied.get(timeout=3) in (134, 135)

        clients, received = {}, {user: [] for user in users}
        for user, password in users.items():
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
            client.tls_set(cert_reqs=ssl.CERT_NONE)
            client.tls_insecure_set(True)
            client.username_pw_set(user, password)
            connected = Queue()
            client.on_connect = lambda c, u, flags, rc, props, q=connected: q.put(rc.value)
            ready = Queue()
            client.on_subscribe = lambda *args, q=ready: q.put(True)
            client.on_message = lambda c, u, msg, who=user: received[who].append(msg.topic)
            client.connect('127.0.0.1', port)
            client.loop_start()
            stack.callback(client.loop_stop)
            stack.callback(client.disconnect)
            if receiver == 'node2' and user == 'bench_node2':
                assert connected.get(timeout=3) in (134, 135)  # Bad login or not authorized.
                continue
            assert connected.get(timeout=3) == 0
            clients[user] = client
            client.subscribe('lab/#', qos=1)
            ready.get(timeout=3)
        expected = {user: [] for user in users}
        for role, device in [('node1', 'node1'), ('node2', receiver)]:
            for operation in ('hello', 'ack', 'config'):
                topic = f'{PREFIX}{role}/{operation}'
                writer, reader = ('gateway', device) if operation == 'config' else (device, 'gateway')
                expected[reader].append(topic)
                for user, client in clients.items():
                    result = Queue()
                    client.on_publish = lambda c, u, mid, rc, props, q=result: q.put(rc.value)
                    client.publish(topic, '{}', qos=1)
                    assert result.get(timeout=3) == (0 if user == writer else 135)
        for topic in ('lab/node2/status', 'lab/node2/state', 'lab/node2/ack',
                      'lab/actuator/cmd', 'lab/gateway/heartbeat'):
            from_board = topic.startswith('lab/node2/')
            writer = 'node2' if from_board else 'gateway'
            readers = ('gateway', 'monitor') if from_board else ('node2', 'monitor', 'simulator')
            for reader in readers:
                expected[reader].append(topic)
            result = Queue()
            clients[writer].on_publish = lambda c, u, mid, rc, props, q=result: q.put(rc.value)
            clients[writer].publish(topic, '{}', qos=1)
            assert result.get(timeout=3) == 0
        # Each SUBACK is a per-connection barrier behind the preceding deliveries.
        for client in clients.values():
            done = Queue()
            client.on_subscribe = lambda *args, q=done: q.put(True)
            client.subscribe(PREFIX + '#')
            done.get(timeout=3)
        assert received == expected

        # Run the documented monitor command against the disposable broker.
        command = src.joinpath('README.md').read_text().split("   ```sh\n", 1)[1].split("\n   ```", 1)[0].strip()
        env = dict(os.environ, LOCAL_MQTT_PASSWORD=users['monitor'], LOCAL_MQTT_HOST='127.0.0.1',
                   LOCAL_MQTT_PORT=str(port), PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ['PATH'])
        monitor = subprocess.Popen(shlex.split(command), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stack.callback(monitor.wait, timeout=5)
        stack.callback(monitor.terminate)
        for _ in range(20):
            clients['simulator'].publish('tele/lab_node1/SENSOR', 'monitor-check', qos=1)
            if select.select([monitor.stdout], [], [], 0.2)[0]:
                break
        else:
            pytest.fail('Documented monitor command did not receive a message')
        assert monitor.stdout.readline().strip() == 'tele/lab_node1/SENSOR monitor-check'
