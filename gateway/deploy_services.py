"""Install and manage the laptop's local gateway services."""

import errno
import fcntl
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values, set_key

from setup_boards import hotspot_default, mqtt_check, valid_field

BROKER = 'mosquitto'
GATEWAY = 'gateway'
DASHBOARD = 'dashboard'
SERVICES = (BROKER, GATEWAY, DASHBOARD)
MQTT_PORT = 8883
DASHBOARD_PORT = 5173
ROLLBACK_FILES = ('tls/broker.key', 'tls/broker.crt', 'tls/hotspot.conf', 'mosquitto.passwd', '.env')
LOGINS_PREFIX = 'logins-'
LOOPBACK = '127.0.0.1'
HEALTH_TIMEOUT = 20

# The child exits on EOF if deployment dies before recording its identity.
LAUNCH = '''import os
import sys

if sys.stdin.buffer.read(1) != b"1":
    sys.exit(1)
os.execvpe(sys.argv[1], sys.argv[1:], os.environ)
'''


class ServiceError(Exception):
    """A services failure with an operator-safe message."""


def _ps(*args):
    result = subprocess.run(['ps', *args], capture_output=True, text=True, timeout=5,
                            env={**os.environ, 'LC_ALL': 'C'})
    return result.stdout


def _identity(pid):
    if type(pid) is not int or pid <= 1:
        return None
    fields = _ps('-p', str(pid), '-o', 'pgid=', '-o', 'stat=', '-o', 'lstart=').strip().split(maxsplit=2)
    if len(fields) == 3 and not fields[1].startswith('Z') and int(fields[0]) == pid:
        return fields[2]
    return None


def _group_alive(pgid):
    return any(group == str(pgid) and not status.startswith('Z')
               for group, status in (line.split() for line in _ps('-axo', 'pgid=,stat=').splitlines()))


def _process_group(pid):
    try:
        return os.getpgid(pid)
    except OSError:
        return None


def _sync_dir(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace(source, target):
    with source.open('rb') as handle:
        os.fsync(handle.fileno())
    os.replace(source, target)
    _sync_dir(target.parent)


def _reserve(host, port, *, reuse=False):
    for family, kind, proto, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        with socket.socket(family, kind, proto) as listener:
            if reuse:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            listener.bind(address)
            listener.listen(1)


def _dual_stack_pids(port):
    # lsof labels both kinds of IPv6 wildcard as IPv6. macOS netstat calls dual-stack tcp46.
    result = subprocess.run(['netstat', '-anv', '-p', 'tcp'], capture_output=True, text=True, timeout=5)
    pids = set()
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) > 5 and fields[0] == 'tcp46' and fields[3] == f'*.{port}' and fields[5] == 'LISTEN':
            match = re.search(r':(\d+)\s+[0-9a-f]+\s+[0-9a-f]+\s+[0-9a-f]+\s', line)
            if match:
                pids.add(int(match[1]))
    return pids


def _listeners(port):
    """Return (PID, command, bound address) for each listener, without process arguments."""
    if sys.platform != 'darwin' and shutil.which('ss'):
        result = subprocess.run(['ss', '-Hlnpte', f'sport = :{port}'], capture_output=True,
                                text=True, timeout=5)
        listeners = []
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) < 4 or fields[0] != 'LISTEN':
                continue
            address = fields[3].rpartition(':')[0].strip('[]')
            if address == '*':
                address = '::'
            owners = [(int(pid), command) for command, pid in re.findall(r'"([^"]+)",pid=(\d+)', line)]
            for pid, command in owners or [(None, '')]:
                listeners.append((pid, command, address))
                if address == '::' and 'v6only:0' in line:
                    listeners.append((pid, command, '0.0.0.0'))
        return listeners
    if shutil.which('lsof'):
        result = subprocess.run(['lsof', '-nP', f'-iTCP:{port}', '-sTCP:LISTEN', '-Fpcftn'],
                                capture_output=True, text=True, timeout=5)
        listeners = []
        pid, command, kind = None, '', ''
        for line in result.stdout.splitlines():
            field, value = line[:1], line[1:]
            if field == 'p':
                pid, command = int(value), ''
            elif field == 'c':
                command = value
            elif field == 'f':
                kind = ''
            elif field == 't':
                kind = value
            elif field == 'n' and pid is not None:
                address = value.rpartition(':')[0].strip('[]')
                if address == '*':
                    address = '::' if kind == 'IPv6' else '0.0.0.0'
                listeners.append((pid, command, address))
        if sys.platform == 'darwin' and any(address == '::' for _, _, address in listeners):
            dual_stack = _dual_stack_pids(port)
            listeners.extend((pid, command, '0.0.0.0') for pid, command, address in list(listeners)
                             if address == '::' and pid in dual_stack)
        return listeners
    return []


def _bind_ip(address):
    ip = ipaddress.ip_address(address.split('%', 1)[0])
    return getattr(ip, 'ipv4_mapped', None) or ip


def _overlapping_listeners(host, port):
    targets = [_bind_ip(item[4][0]) for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    for pid, command, address in _listeners(port):
        bound = _bind_ip(address)
        if any(target.version == bound.version and (target == bound or target.is_unspecified or bound.is_unspecified)
               for target in targets):
            yield pid, command


def _origin(host, port):
    host = {'0.0.0.0': LOOPBACK, '::': '::1'}.get(host, host)
    return f'http://[{host}]:{port}' if ':' in host else f'http://{host}:{port}'


def _literal(value):
    # Dotenv expands variables even inside single quotes. Expand just the dollar sign.
    return value.replace('${', '${:-$}{')


class Services:
    def __init__(self, paths, env, find_mosquitto):
        self.paths = paths
        self.env = env
        self.find_mosquitto = find_mosquitto
        self.run_dir = paths.gateway / '.run'
        self.rollback = self.run_dir / 'rollback'
        self.logins_file = paths.gateway / 'mosquitto.passwd'
        self.venv_python = paths.gateway / '.venv' / 'bin' / 'python'

    @contextmanager
    def _locked(self):
        self.run_dir.mkdir(mode=0o700, exist_ok=True)
        self.run_dir.chmod(0o700)
        with (self.run_dir / 'services.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield lock.fileno()

    def _settings(self, template=False):
        env_file = self.paths.env_file
        if template and not env_file.exists():
            env_file = self.paths.gateway / '.env.example'
        return dotenv_values(env_file)

    def _value(self, settings, key, default=''):
        value = settings.get(key, self.env.get(key, default))
        return default if value is None else value

    def _api_address(self, settings):
        host = self._value(settings, 'GATEWAY_API_HOST', LOOPBACK)
        try:
            port = int(self._value(settings, 'GATEWAY_API_PORT', '8000'))
            if not 0 < port < 65536 or not re.fullmatch(r'[a-zA-Z0-9_.:%-]+', host):
                raise ValueError
            socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (ValueError, OSError):
            raise ServiceError('Set GATEWAY_API_HOST and GATEWAY_API_PORT to a valid address and port.') from None
        return host, port

    def _record_path(self, name):
        return self.run_dir / f'{name}.json'

    def _log_path(self, name):
        return self.run_dir / f'{name}.log'

    def _record(self, name):
        try:
            record = json.loads(self._record_path(name).read_text())
            pid = record['pid']
            if pid == record['pgid'] and (start := _identity(pid)) and start == record['started']:
                return record
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return None

    def _start(self, name, command, cwd, env):
        with self._log_path(name).open('wb') as log:
            process = subprocess.Popen([sys.executable, '-c', LAUNCH, *command], cwd=cwd, env=env,
                                       stdin=subprocess.PIPE, stdout=log, stderr=log, start_new_session=True)
        try:
            with process.stdin:
                started = _identity(process.pid)
                if started is None:
                    raise ServiceError(f'Could not record the {name} process identity.')
                record = dict(pid=process.pid, pgid=process.pid, started=started, command=command)
                pending = self._record_path(name).with_suffix('.tmp')
                pending.write_text(json.dumps(record))
                _replace(pending, self._record_path(name))
                process.stdin.write(b'1')
        except BaseException:
            if self._record(name):
                self._stop(name)
            process.wait(timeout=5)
            raise

    def _stop(self, name):
        record = self._record(name)
        if record:
            pgid = record['pgid']
            try:
                os.killpg(pgid, signal.SIGTERM)
                deadline = time.monotonic() + 10
                while _group_alive(pgid):
                    if time.monotonic() >= deadline:
                        os.killpg(pgid, signal.SIGKILL)
                        self._wait_for_group_exit(pgid)
                        break
                    time.sleep(0.1)
            except ProcessLookupError:
                pass
        self._record_path(name).unlink(missing_ok=True)

    def _wait_for_group_exit(self, pgid):
        deadline = time.monotonic() + 2
        while _group_alive(pgid):
            if time.monotonic() >= deadline:
                raise ServiceError(f'Process group {pgid} is still running.')
            time.sleep(0.1)

    def _restart(self, name):
        self._stop(name)
        env = dict(self.env)
        if name == BROKER:
            executable = self.find_mosquitto(BROKER, env=env)
            if not executable:
                raise ServiceError('Mosquitto was not found.')
            command, cwd = [executable, '-c', 'gateway/mosquitto.conf'], self.paths.root
        elif name == GATEWAY:
            for key in dotenv_values(self.paths.env_file, interpolate=False):
                env.pop(key, None)
            command, cwd = [str(self.venv_python), 'main.py'], self.paths.gateway
        else:
            env['VITE_GATEWAY_ORIGIN'] = _origin(*self._api_address(self._settings()))
            command = ['npm', 'run', 'dev', '--', '--host', LOOPBACK, '--port',
                       str(DASHBOARD_PORT), '--strictPort']
            cwd = self.paths.frontend
        self._start(name, command, cwd, env)

    def stop(self):
        if not self.run_dir.exists():
            return
        with self._locked():
            for name in reversed(SERVICES):
                self._stop(name)

    def _preflight(self, app):
        while True:
            address = app.answers.address
            try:
                if not valid_field('host', address):
                    raise OSError
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.bind((address, 0))
                break
            except OSError:
                print('That IPv4 address is not available on this laptop.')
                app.ask_address()
        api_host, api_port = self._api_address(self._settings(template=True))
        if api_port in (MQTT_PORT, DASHBOARD_PORT):
            api_ips = {item[4][0] for item in socket.getaddrinfo(api_host, api_port, type=socket.SOCK_STREAM)}
            other_ips = {LOOPBACK, '0.0.0.0'}
            if api_port == MQTT_PORT:
                other_ips.add(address)
            if api_ips & other_ips:
                raise ServiceError('The gateway API address and port overlap another local service.')
        endpoints = ((BROKER, LOOPBACK, MQTT_PORT), (BROKER, address, MQTT_PORT),
                     (GATEWAY, api_host, api_port), (DASHBOARD, LOOPBACK, DASHBOARD_PORT))
        for name, host, port in endpoints:
            try:
                _reserve(host, port)
            except OSError as exc:
                if exc.errno != errno.EADDRINUSE:
                    raise ServiceError(f'Cannot bind {name} to {host}:{port}.') from None
                listeners = list(_overlapping_listeners(host, port))
                owners = {record['pgid'] for service in SERVICES if (record := self._record(service))}
                foreign = {(pid, command) for pid, command in listeners if pid is None or _process_group(pid) not in owners}
                if not listeners:
                    # TIME_WAIT can block a strict bind without a listening process.
                    try:
                        _reserve(host, port, reuse=True)
                        continue
                    except OSError:
                        foreign.add((None, ''))
                if foreign:
                    detail = ', '.join(sorted(f'PID {pid} ({command})' if pid else 'owner unavailable'
                                              for pid, command in foreign))
                    raise ServiceError(f'Port {port} on {host} is busy: {detail}.') from None

    def _snapshot(self):
        pending = self.rollback.with_suffix('.tmp')
        pending.mkdir(mode=0o700)
        for relative in ROLLBACK_FILES:
            source = self.paths.gateway / relative
            if source.exists():
                copy = pending / source.name
                shutil.copy2(source, copy)
                with copy.open('rb') as handle:
                    os.fsync(handle.fileno())
        running = [name for name in SERVICES if self._record(name)]
        manifest = pending / 'running.json'
        with manifest.open('w') as handle:
            json.dump(running, handle)
            handle.flush()
            os.fsync(handle.fileno())
        _sync_dir(pending)
        pending.rename(self.rollback)
        _sync_dir(self.run_dir)

    def _finish_snapshot(self):
        done = self.rollback.with_suffix('.done')
        self.rollback.rename(done)
        _sync_dir(self.run_dir)
        shutil.rmtree(done)

    def _restore(self):
        running = json.loads((self.rollback / 'running.json').read_text())
        for name in reversed(SERVICES):
            self._stop(name)
        for relative in ROLLBACK_FILES:
            target = self.paths.gateway / relative
            saved = self.rollback / target.name
            if saved.exists():
                with tempfile.TemporaryDirectory(dir=self.run_dir, prefix=LOGINS_PREFIX) as directory:
                    pending = Path(directory) / target.name
                    shutil.copy2(saved, pending)
                    _replace(pending, target)
            elif target.exists():
                target.unlink()
                _sync_dir(target.parent)
        self._finish_snapshot()
        broker_failed = False
        for name in SERVICES:
            if name not in running:
                continue
            try:
                if name == GATEWAY and broker_failed:
                    raise ServiceError('The restored broker is unavailable.')
                self._restart(name)
                self._wait(name, lambda: self._restored_healthy(name, running), report_log=False)
            except Exception:
                broker_failed = name == BROKER
                try:
                    self._stop(name)
                except Exception:
                    print(f'Warning: could not restart or stop {name} after restoring files. See {self._log_path(name)}.',
                          file=sys.stderr)
                else:
                    print(f'Warning: could not restart {name} after restoring files. See {self._log_path(name)}.',
                          file=sys.stderr)

    def _clean_pending(self):
        for suffix in ('.tmp', '.done'):
            folder = self.rollback.with_suffix(suffix)
            if folder.exists():
                shutil.rmtree(folder)
        for folder in self.run_dir.glob(f'{LOGINS_PREFIX}*'):
            shutil.rmtree(folder)

    def _recover(self):
        self._clean_pending()
        if self.rollback.exists():
            print('Restoring the local gateway from an interrupted deployment.')
            self._restore()

    def recover(self):
        """Restore an interrupted gateway deployment before changing board or gateway settings."""
        if self.run_dir.exists():
            with self._locked():
                self._recover()

    def create_certificate(self, address, fresh=False, *, lock_fd=None):
        if fresh:
            for relative in reversed(ROLLBACK_FILES[:2]):
                (self.paths.gateway / relative).unlink(missing_ok=True)
        with subprocess.Popen(['bash', str(self.paths.gateway / 'create-tls.sh'), address],
                              cwd=self.paths.root, env=self.env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, start_new_session=True,
                              pass_fds=() if lock_fd is None else (lock_fd,)) as process:
            try:
                _, errors = process.communicate()
            except KeyboardInterrupt:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self._wait_for_group_exit(process.pid)
                raise
        if process.returncode:
            detail = errors.decode(errors='replace').strip().splitlines()
            raise ServiceError('Could not configure broker TLS.' + (f' {detail[-1]}' if detail else ''))
        for relative in ROLLBACK_FILES[:3]:
            with (self.paths.gateway / relative).open('rb') as handle:
                os.fsync(handle.fileno())
        _sync_dir(self.paths.hotspot_conf.parent)

    def _set_logins(self, logins):
        if not logins or any(not re.fullmatch(r'[a-zA-Z0-9_-]+', user) or not password
                             or any(char in password for char in '\r\n\0') for user, password in logins.items()):
            raise ServiceError('Invalid MQTT login. Use a single-line password and a simple username.')
        tool = self.find_mosquitto('mosquitto_passwd', env=self.env)
        if not tool:
            raise ServiceError('mosquitto_passwd was not found.')
        with tempfile.TemporaryDirectory(dir=self.run_dir, prefix=LOGINS_PREFIX) as directory:
            incoming = Path(directory) / 'incoming'
            incoming.touch(mode=0o600)
            incoming.write_text(''.join(f'{user}:{password}\n' for user, password in logins.items()))
            result = subprocess.run([tool, '-U', str(incoming)], env=self.env, capture_output=True)
            if result.returncode:
                raise ServiceError('mosquitto_passwd could not hash the new login.')
            hashed = incoming.read_bytes()
            if {line.partition(b':')[0] for line in hashed.splitlines()} != {user.encode() for user in logins}:
                raise ServiceError('mosquitto_passwd did not return all requested logins.')
            old = self.logins_file.read_bytes().splitlines(keepends=True) if self.logins_file.exists() else []
            users = {user.encode() for user in logins}
            kept = b''.join(line for line in old if line.partition(b':')[0] not in users)
            incoming.write_bytes(kept + (b'\n' if kept and not kept.endswith(b'\n') else b'') + hashed)
            incoming.chmod(0o600)
            _replace(incoming, self.logins_file)
        if any(line.startswith(b'simulator:') for line in self.logins_file.read_bytes().splitlines()):
            print('Remove the simulator login before real use: mosquitto_passwd -D gateway/mosquitto.passwd simulator')

    def set_logins(self, logins):
        """Merge new credentials atomically without creating a deployment rollback."""
        with self._locked():
            self._set_logins(logins)

    def _write_env(self, answers):
        path = self.paths.env_file
        source = path if path.exists() else self.paths.gateway / '.env.example'
        values = dict(LOCAL_MQTT_HOST=LOOPBACK, LOCAL_MQTT_PORT=str(MQTT_PORT),
                      LOCAL_MQTT_USERNAME='gateway', LOCAL_MQTT_PASSWORD=answers.passwords['gateway'])
        if answers.coreiot_status == 'set':
            values['COREIOT_GATEWAY_TOKEN'] = answers.coreiot_token
        if answers.dashboard_status == 'set':
            values['GATEWAY_API_TOKEN'] = answers.dashboard_token
        with tempfile.TemporaryDirectory(dir=self.run_dir, prefix=LOGINS_PREFIX) as directory:
            pending = Path(directory) / 'environment'
            shutil.copyfile(source, pending)
            pending.chmod(0o600)
            for key, value in values.items():
                set_key(pending, key, _literal(value))
            pending.chmod(0o600)
            _replace(pending, path)

    def _broker_ok(self, settings, address, check_rejection):
        user = self._value(settings, 'LOCAL_MQTT_USERNAME')
        password = self._value(settings, 'LOCAL_MQTT_PASSWORD')
        if not user or not password:
            return False
        wrong = secrets.token_urlsafe(24)
        return all(mqtt_check(host, MQTT_PORT, user, password, timeout=2) == 'ok'
                   and (not check_rejection or
                        mqtt_check(host, MQTT_PORT, user, wrong, timeout=2) == 'rejected')
                   for host in (LOOPBACK, address) if host)

    def broker_healthy(self):
        """Check ownership and the current gateway login on the configured listeners."""
        return bool(self._record(BROKER) and
                    self._broker_ok(self._settings(), hotspot_default(self.paths.hotspot_conf), False))

    def _restart_broker(self, check_rejection=False):
        self._restart(BROKER)
        settings = self._settings()
        address = hotspot_default(self.paths.hotspot_conf)
        self._wait(BROKER, lambda: self._broker_ok(settings, address, check_rejection))

    def restart_broker(self):
        """Reload Mosquitto and wait for the current gateway login to work."""
        with self._locked():
            self._restart_broker()

    def _get(self, url, *, token='', read_json=False):
        endpoint = urlsplit(url)
        connection = HTTPConnection(endpoint.hostname, endpoint.port, timeout=1)
        try:
            headers = {'X-Gateway-Token': token.encode()} if token else {}
            connection.request('GET', endpoint.path or '/', headers=headers)
            with connection.getresponse() as response:
                if response.status == 200:
                    return json.load(response) if read_json else True
        except (OSError, HTTPException, ValueError):
            pass
        finally:
            connection.close()
        return None

    def _health(self, settings):
        data = self._get(_origin(*self._api_address(settings)) + '/api/health',
                         token=self._value(settings, 'GATEWAY_API_TOKEN'), read_json=True)
        return data if isinstance(data, dict) else {}

    def _dashboard_ok(self):
        return self._get(_origin(LOOPBACK, DASHBOARD_PORT))

    def _restored_healthy(self, name, running):
        if name == BROKER:
            return self.broker_healthy()
        if name == GATEWAY:
            health = self._health(self._settings())
            return health.get('localMqttConnected') is True if BROKER in running else bool(health)
        return self._dashboard_ok()

    def _wait(self, name, check, *, report_log=True):
        deadline = time.monotonic() + HEALTH_TIMEOUT
        while time.monotonic() < deadline and self._record(name):
            if check():
                return
            time.sleep(0.2)
        log = self._log_path(name)
        if report_log and log.exists():
            with log.open('rb') as handle:
                handle.seek(max(0, log.stat().st_size - 8192))
                tail = handle.read().decode(errors='replace')
            values = {**self.env, **self._settings()}
            sensitive = {value for key, value in values.items()
                         if value and any(word in key.upper() for word in ('PASSWORD', 'TOKEN', 'SECRET'))}
            for value in sorted(sensitive, key=len, reverse=True):
                tail = tail.replace(value, '[redacted]')
            print('\n'.join(tail.splitlines()[-10:]), file=sys.stderr)
        raise ServiceError(f'{name} failed its health check. See {log}.')

    def deploy(self, app):
        self._preflight(app)
        with self._locked() as lock_fd:
            self._recover()
            self._preflight(app)
            remove_undo = app.add_undo(lambda: self._restore() if self.rollback.exists() else self._clean_pending())
            try:
                self._snapshot()
                self.create_certificate(app.answers.address, app.fresh, lock_fd=lock_fd)
                self._set_logins({'gateway': app.answers.passwords['gateway']})
                self._write_env(app.answers)
                self._restart_broker(check_rejection=True)
                self._restart(GATEWAY)
                settings = self._settings()
                self._wait(GATEWAY, lambda: self._health(settings).get('localMqttConnected') is True)
                self._restart(DASHBOARD)
                self._wait(DASHBOARD, self._dashboard_ok)
                self._finish_snapshot()
                remove_undo()
            except BaseException:
                app._run_undo()
                raise
        self.status()

    def status(self):
        settings = self._settings()
        address = hotspot_default(self.paths.hotspot_conf)
        endpoints = (f'{LOOPBACK}:{MQTT_PORT}' + (f', {address}:{MQTT_PORT}' if address else ''),
                     _origin(*self._api_address(settings)), _origin(LOOPBACK, DASHBOARD_PORT))
        for name, endpoint in zip(SERVICES, endpoints):
            record = self._record(name)
            state = f'running (PID {record["pid"]})' if record else 'stopped'
            command = f' | {shlex.join(record["command"])}' if record else ''
            print(f'{name}: {state} | {endpoint} | {self._log_path(name)}{command}')
        health = self._health(settings) if self._record(GATEWAY) else {}
        if health:
            print(f'Local MQTT: {"connected" if health.get("localMqttConnected") else "disconnected"}')
            print(f'Node 1: {"online" if health.get("node1Online") else "offline"} | '
                  f'Node 2: {"online" if health.get("node2Online") else "offline"}')
            print(f'CoreIOT: {"connected" if health.get("coreiotConnected") else "disconnected"}')
        else:
            print('Gateway health unavailable.')
