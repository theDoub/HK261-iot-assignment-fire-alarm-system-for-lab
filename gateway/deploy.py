"""Interactive all-in-one deployment tool for the fire-alarm lab."""

import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from deploy_boards import UNPAIRED, BoardError, Boards
from deploy_services import ServiceError, Services
from pairing import ROLES
from setup_boards import Setup, hotspot_default, valid_field

GATEWAY_DIR = Path(__file__).resolve().parent
REPO = GATEWAY_DIR.parent
STATE_FILE = GATEWAY_DIR / '.deploy.json'

ACTIONS = ('fresh', 'build', 'gateway', 'boards', *ROLES, 'pair', 'status', 'stop')
MENU_CHOICES = {'1': 'fresh', '2': 'build', '3': 'gateway', '4': 'boards',
                '4a': 'node1', '4b': 'node2', '5': 'pair', '6': 'status', '7': 'stop'}
MENU_TEXT = ''' 1) Fresh all-in-one   rebuild, new TLS certificate, erase + flash + set up both boards, optional pairing
 2) Build firmware
 3) Deploy local gateway
 4) Flash and set up both boards
 4a) Flash and set up Node 1 only (sensors)
 4b) Flash and set up Node 2 only (buzzer and LED)
 5) Pair boards
 6) Status
 7) Stop local gateway
 q) Quit                                  Steps can be combined: "2,4"'''

RESERVED_GPIOS = frozenset({0, 3, 19, 20, 22, 23, 24, 25, *range(26, 33), 45, 46})

MOSQUITTO_ROOTS = ('/opt/homebrew/opt/mosquitto', '/usr/local/opt/mosquitto')
MOSQUITTO_SYSTEM_DIRS = ('/usr/sbin',)

PLATFORMIO_PENV = Path('.platformio') / 'penv'
PNPM_VERSION = 'pnpm@10.25.0'
DASHBOARD_BACKUP = Path('.run') / 'dashboard-node_modules.old'
DASHBOARD_STAMP = '.deploy-lock.sha256'


class DeployError(Exception):
    """An expected failure whose message is safe to show the operator."""


@dataclass(frozen=True)
class Paths:
    root: Path = REPO

    @property
    def gateway(self):
        return self.root / 'gateway'

    @property
    def state(self):
        return self.gateway / '.deploy.json'

    @property
    def env_file(self):
        return self.gateway / '.env'

    @property
    def hotspot_conf(self):
        return self.gateway / 'tls' / 'hotspot.conf'

    @property
    def frontend(self):
        return self.root / 'fe' / 'fire-smoke-figma'

    @property
    def tasmota(self):
        return self.root / 'hw' / 'tasmota'

    @property
    def firmware(self):
        return self.root / 'hw' / 'firmware'

    @property
    def config_h(self):
        return self.firmware / 'include' / 'config.h'

    @property
    def secrets_h(self):
        return self.firmware / 'include' / 'secrets.h'

    @property
    def node1_build_script(self):
        return self.tasmota / 'build.sh'

    @property
    def node1_image(self):
        return self.tasmota / 'dist' / 'tasmota32s3.factory.bin'


def load_state(path=STATE_FILE):
    """Return the saved non-secret values; an unreadable file is reported and ignored."""
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        print(f'Warning: ignoring unreadable {path} ({type(exc).__name__}).')
        return {}
    if not isinstance(data, dict):
        print(f'Warning: ignoring unreadable {path} (expected a JSON object).')
        return {}
    return data


def save_state(state, path=STATE_FILE):
    """Write the state file atomically through a temporary file in the same directory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b''):
            digest.update(chunk)
    return digest.hexdigest()


def smoke_threshold_default(root=REPO):
    """Read LOCAL_SMOKE_THRESHOLD_MV from hw/firmware/include/config.h."""
    path = Path(root) / 'hw' / 'firmware' / 'include' / 'config.h'
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        raise DeployError(f'Cannot read the Node 2 threshold default from {path}') from None
    match = re.search(r'^\s*#define\s+LOCAL_SMOKE_THRESHOLD_MV\s+(\d+)\b', text, re.M)
    if not match:
        raise DeployError(f'LOCAL_SMOKE_THRESHOLD_MV is not defined in {path}')
    return int(match.group(1))


def node2_env(threshold_mv, default_mv, base=None):
    """Environment for the Node 2 build or upload; the flag is added only when it differs from config.h."""
    env = dict(os.environ if base is None else base)
    env.pop('PLATFORMIO_BUILD_FLAGS', None)
    if int(threshold_mv) != int(default_mv):
        env['PLATFORMIO_BUILD_FLAGS'] = f'-DLOCAL_SMOKE_THRESHOLD_MV={int(threshold_mv)}'
    return env


def _shared_header_rels(root):
    firmware = (root / 'hw' / 'firmware').resolve()
    start = root / 'hw' / 'tasmota' / 'fire-setup.h'
    seen, rels, queue = set(), set(), [start.resolve()]
    while queue:
        path = queue.pop()
        try:
            text = path.read_text(encoding='utf-8')
        except OSError:
            continue
        for match in re.finditer(r'^\s*#\s*include\s+"([^"]+)"', text, re.M):
            target = (path.parent / match.group(1)).resolve()
            try:
                rel = target.relative_to(root)
                target.relative_to(firmware)
            except ValueError:
                continue
            if target in seen:
                continue
            seen.add(target)
            if target.is_file():
                rels.add(rel)
                queue.append(target)
    return rels


def node1_input_files(root=REPO):
    """Relative paths of the Node 1 build inputs: hw/tasmota build files and patches plus shared fire-setup.h headers."""
    root = Path(root).resolve()
    tasmota = root / 'hw' / 'tasmota'
    rels = set()
    for name in ('build.sh', 'platformio_override.ini'):
        path = tasmota / name
        if path.is_file():
            rels.add(path.relative_to(root))
    for path in tasmota.glob('*.h'):
        if path.is_file():
            rels.add(path.relative_to(root))
    patches = tasmota / 'patches'
    if patches.is_dir():
        for path in patches.glob('*.patch'):
            if path.is_file():
                rels.add(path.relative_to(root))
    rels.update(_shared_header_rels(root))
    return sorted(rels, key=lambda rel: rel.as_posix())


def node1_inputs_hash(root=REPO):
    root = Path(root).resolve()
    digest = hashlib.sha256()
    for rel in node1_input_files(root):
        digest.update(rel.as_posix().encode('utf-8'))
        digest.update(b'\0')
        digest.update(bytes.fromhex(sha256_file(root / rel)))
    return digest.hexdigest()


def node1_build_matches(state, root=REPO):
    """Return True when the Node 1 image exists and matches its saved build record and current inputs."""
    record = state.get('node1_build') if isinstance(state, dict) else None
    if not isinstance(record, dict):
        return False
    root = Path(root).resolve()
    image = root / 'hw' / 'tasmota' / 'dist' / 'tasmota32s3.factory.bin'
    try:
        if sha256_file(image) != record.get('image_sha256'):
            return False
    except OSError:
        return False
    return node1_inputs_hash(root) == record.get('inputs_sha256')


def find_pio(env=None, home=None):
    """Return the pio executable: PATH first, then ~/.platformio/penv/bin/pio, like hw/tasmota/build.sh."""
    env = os.environ if env is None else env
    found = shutil.which('pio', path=env.get('PATH', ''))
    if found:
        return found
    if home is None:
        home = env.get('HOME') or Path.home()
    candidate = Path(home) / PLATFORMIO_PENV / 'bin' / 'pio'
    return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None


def find_mosquitto(name='mosquitto', env=None, roots=None, system_dirs=None):
    """Return a Mosquitto executable from PATH, Homebrew opt dirs (sbin/bin) or /usr/sbin."""
    env = os.environ if env is None else env
    found = shutil.which(name, path=env.get('PATH', ''))
    if found:
        return found
    roots = MOSQUITTO_ROOTS if roots is None else roots
    system_dirs = MOSQUITTO_SYSTEM_DIRS if system_dirs is None else system_dirs
    dirs = []
    for root in roots:
        dirs.extend((Path(root) / 'sbin', Path(root) / 'bin'))
    dirs.extend(Path(item) for item in system_dirs)
    for directory in dirs:
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def parse_ifconfig(text):
    items, iface = [], None
    for line in text.splitlines():
        if line and not line[0].isspace():
            iface = line.split(':', 1)[0].split()[0]
        elif iface and not iface.startswith('lo'):
            match = re.match(r'^\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})(?:\s|$)', line)
            if match and valid_field('host', match.group(1)):
                items.append((iface, match.group(1)))
    return items


def parse_ip_addr(text):
    items = []
    for line in text.splitlines():
        match = re.match(r'^\d+:\s+(\S+)\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})/\d+', line)
        if not match:
            continue
        iface = match.group(1).split('@', 1)[0]
        if not iface.startswith('lo') and valid_field('host', match.group(2)):
            items.append((iface, match.group(2)))
    return items


def local_addresses():
    """List (interface, IPv4) for this laptop's current non-loopback addresses."""
    for command, parser in ((['ifconfig', '-a'], parse_ifconfig),
                            (['ip', '-4', '-o', 'addr', 'show'], parse_ip_addr)):
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            items = parser(result.stdout)
            if items:
                return items
    return []


def run_command(command, env=None, cwd=None):
    """Run a command with inherited stdin/stdout/stderr so build output stays live."""
    return subprocess.run(command, env=env, cwd=cwd).returncode


def _lock_digest(frontend):
    lock = Path(frontend) / 'pnpm-lock.yaml'
    if not lock.is_file():
        raise DeployError(f'{lock} is missing; cannot install dashboard packages from the tracked lockfile.')
    return sha256_file(lock)


def _dashboard_stamp(node_modules):
    try:
        return (node_modules / DASHBOARD_STAMP).read_text(encoding='utf-8').strip()
    except OSError:
        return None


def dashboard_needs_install(frontend):
    """Return True when node_modules is missing, not made by pnpm, or its success stamp does not match pnpm-lock.yaml."""
    frontend = Path(frontend)
    digest = _lock_digest(frontend)
    return not _node_modules_complete(frontend / 'node_modules', digest)


class Answers:
    """All answers of one run, including secrets that stay in memory only."""

    def __init__(self):
        self.adc_gpio = 1
        self.threshold_mv = None
        self.threshold_default = None
        self.coreiot_token = ''
        self.coreiot_status = 'empty'
        self.dashboard_token = ''
        self.dashboard_status = 'empty'
        self.ssid = ''
        self.wpass = ''
        self.wpass_status = 'empty'
        self.sda_gpio = 11
        self.scl_gpio = 12
        self.generate_passwords = True
        self.passwords = {}
        self.password_status = {}
        self.pair = False
        self.address = ''

    def __repr__(self):
        return (f'Answers(adc_gpio={self.adc_gpio!r}, threshold_mv={self.threshold_mv!r}, '
                f'coreiot_token={self.coreiot_status!r}, dashboard_token={self.dashboard_status!r}, '
                f'ssid={self.ssid!r}, wpass={self.wpass_status!r}, sda_gpio={self.sda_gpio!r}, '
                f'scl_gpio={self.scl_gpio!r}, passwords={self.password_status!r}, '
                f'pair={self.pair!r}, address={self.address!r})')

    __str__ = __repr__


def _remove_path(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def _node_modules_complete(node_modules, lock_digest):
    return ((node_modules / '.pnpm').is_dir()
            and not (node_modules / '.package-lock.json').exists()
            and _dashboard_stamp(node_modules) == lock_digest)


def parse_selection(text):
    """Parse menu numbers or action names, sorted into the fixed run order."""
    tokens = [token.strip().lower() for token in text.replace(' ', ',').split(',') if token.strip()]
    if not tokens:
        raise ValueError('Choose at least one step.')
    chosen = set()
    for token in tokens:
        action = MENU_CHOICES.get(token, token)
        if action not in ACTIONS:
            raise ValueError(f'Unknown choice. Use 1-7, 4a, 4b, {"/".join(ACTIONS)}, or q to quit.')
        chosen.add(action)
    if 'fresh' in chosen and len(chosen) > 1:
        raise ValueError("'fresh' cannot be combined with other steps.")
    return tuple(action for action in ACTIONS if action in chosen)


def _board_roles(steps):
    if 'fresh' in steps or 'boards' in steps:
        return ROLES
    return tuple(role for role in ROLES if role in steps)


class Deploy:
    def __init__(self, ask=input, secret=getpass.getpass, run=run_command, paths=None,
                 addresses=local_addresses, env=None, platform=None, isatty=None):
        self.ask = ask
        self.secret = secret
        self.command_runner = run
        self.paths = Paths() if paths is None else paths
        self.addresses = addresses
        self.env = dict(os.environ) if env is None else dict(env)
        self.services = Services(self.paths, self.env, find_mosquitto)
        self.platform = sys.platform if platform is None else platform
        self.isatty = (lambda: sys.stdin.isatty()) if isatty is None else isatty
        self.setup = Setup(ask=ask, secret=secret)
        self.state = load_state(self.paths.state)
        self.answers = Answers()
        self.fresh = False
        self.current_step = 'menu'
        self._undo = []

    def add_undo(self, callback):
        """Register a cleanup callback for Ctrl-C or error; returns a function that removes it."""
        self._undo.append(callback)

        def remove():
            try:
                self._undo.remove(callback)
            except ValueError:
                pass

        return remove

    def _run_undo(self):
        callbacks, self._undo = list(reversed(self._undo)), []
        previous = None
        if threading.current_thread() is threading.main_thread():
            try:
                previous = signal.getsignal(signal.SIGINT)
                signal.signal(signal.SIGINT, signal.SIG_IGN)
            except (OSError, ValueError):
                previous = None
        try:
            for callback in callbacks:
                try:
                    callback()
                except Exception as exc:
                    print(f'Undo step failed: {type(exc).__name__}', file=sys.stderr)
        finally:
            if previous is not None:
                signal.signal(signal.SIGINT, previous)

    def save_state(self):
        save_state(self.state, self.paths.state)

    def _home(self):
        return Path(self.env.get('HOME') or Path.home())

    def _which(self, name):
        return shutil.which(name, path=self.env.get('PATH', ''))

    def menu(self):
        while True:
            print(MENU_TEXT)
            answer = self.ask('Select steps: ')
            if answer.strip().lower() in ('q', 'quit'):
                return None
            try:
                return parse_selection(answer)
            except ValueError as exc:
                print(exc)

    def _env_values(self):
        try:
            values = dotenv_values(self.paths.env_file)
        except Exception:
            return {}
        return {key: (str(value) if value else '') for key, value in values.items()}

    def _saved_gpio(self, key, low, high, default, forbidden=()):
        value = self.state.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            return default
        if not low <= value <= high or value in RESERVED_GPIOS or value in forbidden:
            return default
        return value

    def _ask_gpio(self, label, default, low, high, forbidden=()):
        while True:
            raw = self.ask(f'{label} [{default}]: ').strip()
            value = raw or str(default)
            if not value.isdigit():
                print('Enter a whole GPIO number.')
                continue
            number = int(value)
            if not low <= number <= high:
                print(f'GPIO must be between {low} and {high}.')
                continue
            if number in RESERVED_GPIOS:
                print(f'GPIO{number} is reserved; choose another pin.')
                continue
            if number in forbidden:
                print(f'GPIO{number} is already used; choose another pin.')
                continue
            return number

    def _ask_threshold(self, default):
        while True:
            raw = self.ask(f'Node 2 smoke threshold in mV [{default}]: ').strip()
            value = raw or str(default)
            if value.isdigit() and int(value) > 0:
                return int(value)
            print('Enter the threshold as a positive whole number of millivolts.')

    def _ask_token(self, label, current):
        note = 'Enter keeps the current value' if current else 'Enter leaves it empty'
        prompt = f'{label} (hidden, {note}): '
        while True:
            raw = self.secret(prompt)
            if not raw.strip():
                return current, ('kept' if current else 'empty')
            value = raw.strip()
            if any(ord(char) < 32 or ord(char) == 127 for char in value):
                print('Invalid token; try again.')
                continue
            return value, 'set'

    def _record_adc(self):
        if not node1_build_matches(self.state, self.paths.root):
            return None
        record = self.state.get('node1_build')
        adc = record.get('adc_gpio') if isinstance(record, dict) else None
        if isinstance(adc, bool) or not isinstance(adc, int):
            return None
        if not 1 <= adc <= 10 or adc in RESERVED_GPIOS:
            return None
        return adc

    def collect_answers(self, build, gateway_step, roles, ask_pair):
        answers = Answers()
        state = self.state
        env = self._env_values() if gateway_step else {}

        saved_adc = self._saved_gpio('adc_gpio', 1, 10, 1)
        if build:
            answers.adc_gpio = self._ask_gpio('Smoke sensor ADC GPIO (1-10)', saved_adc, 1, 10)
        if build or 'node2' in roles:
            answers.threshold_default = smoke_threshold_default(self.paths.root)
            answers.threshold_mv = self._ask_threshold(answers.threshold_default)
        if gateway_step:
            current = env.get('COREIOT_GATEWAY_TOKEN', '').strip()
            answers.coreiot_token, answers.coreiot_status = self._ask_token('CoreIOT gateway token', current)
            current = env.get('GATEWAY_API_TOKEN', '').strip()
            answers.dashboard_token, answers.dashboard_status = self._ask_token('Dashboard access token', current)
        if roles:
            saved_ssid = state.get('ssid')
            if not isinstance(saved_ssid, str) or not valid_field('ssid', saved_ssid):
                saved_ssid = ''
            answers.ssid = self.setup.field('ssid', 'Hotspot SSID', saved_ssid)
            answers.wpass = self.setup.password('wpass', 'Wi-Fi password')
            answers.wpass_status = 'set' if answers.wpass else 'empty'
        if 'node1' in roles:
            effective_adc = answers.adc_gpio if build else (self._record_adc() or saved_adc)
            default_sda = self._saved_gpio('sda_gpio', 1, 48, 11, {effective_adc})
            answers.sda_gpio = self._ask_gpio('I2C SDA GPIO', default_sda, 1, 48, {effective_adc})
            default_scl = self._saved_gpio('scl_gpio', 1, 48, 12, {effective_adc, answers.sda_gpio})
            answers.scl_gpio = self._ask_gpio('I2C SCL GPIO', default_scl, 1, 48,
                                              {effective_adc, answers.sda_gpio})
        logins = []
        if gateway_step:
            logins.append('gateway')
        logins.extend(roles)
        if logins:
            auto = self.setup.choice(
                'Generate broker passwords automatically? [yes/no] (default yes): ',
                ('yes', 'no'), 'yes')
            answers.generate_passwords = auto == 'yes'
            for login in logins:
                if answers.generate_passwords:
                    answers.passwords[login] = secrets.token_urlsafe(24)
                    answers.password_status[login] = 'generated'
                else:
                    answers.passwords[login] = self.setup.password('mpass', f'{login} MQTT password')
                    answers.password_status[login] = 'set'
        if ask_pair:
            answers.pair = self.setup.choice('Pair the boards at the end? [yes/no]: ', ('yes', 'no')) == 'yes'
        return answers

    def print_summary(self, build, gateway_step, roles, ask_pair):
        answers = self.answers
        print('\nSummary:')
        if build:
            print(f'  Smoke sensor ADC GPIO: {answers.adc_gpio}')
        if build or 'node2' in roles:
            print(f'  Node 2 smoke threshold: {answers.threshold_mv} mV')
        if gateway_step:
            print(f'  CoreIOT gateway token: {answers.coreiot_status}')
            print(f'  Dashboard access token: {answers.dashboard_status}')
        if roles:
            print(f'  Flash and set up: {", ".join(roles)}')
            print(f'  Hotspot SSID: {answers.ssid}')
            print(f'  Hotspot password: {answers.wpass_status}')
        if 'node1' in roles:
            print(f'  I2C SDA GPIO: {answers.sda_gpio}')
            print(f'  I2C SCL GPIO: {answers.scl_gpio}')
        if answers.password_status:
            print(f'  Generate broker passwords automatically: {"yes" if answers.generate_passwords else "no"}')
            for login, status in answers.password_status.items():
                print(f'  {login} broker password: {status}')
        if ask_pair:
            print(f'  Pair the boards at the end: {"yes" if answers.pair else "no"}')
        if self.fresh:
            print('Fresh run:')
            print('  Erased: both boards completely (saved Wi-Fi, broker logins and pairing keys).')
            print('  Replaced: both firmware images (rebuilt), the broker TLS key and certificate, '
                  'gateway and board broker passwords, and the running gateway processes.')
            print('  Kept: unrelated broker logins, every other gateway/.env value (including the CoreIOT token), '
                  'and the pairing journal.')

    def _save_non_secret_answers(self, build, roles):
        answers = self.answers
        if build:
            self.state['adc_gpio'] = answers.adc_gpio
        if roles:
            self.state['ssid'] = answers.ssid
        if 'node1' in roles:
            self.state['sda_gpio'] = answers.sda_gpio
            self.state['scl_gpio'] = answers.scl_gpio
        self.save_state()

    def ask_address(self):
        """Stage C question: list this laptop's current addresses and ask which one is on the hotspot."""
        items = list(self.addresses())
        if items:
            print('Current IPv4 addresses:')
            for iface, address in items:
                print(f'  {address}  ({iface})')
        else:
            print('No non-loopback IPv4 address was found; enter the laptop address.')
        ips = [address for _, address in items]
        saved = self.state.get('address')
        default = ''
        for candidate in (saved if isinstance(saved, str) else '', hotspot_default(self.paths.hotspot_conf)):
            if candidate and candidate in ips:
                default = candidate
                break
        prompt = 'Laptop IPv4 on the hotspot' + (f' [{default}]' if default else '') + ': '
        while True:
            answer = self.ask(prompt).strip() or default
            if not answer:
                print('Enter the laptop IPv4 address on the hotspot.')
                continue
            if not valid_field('host', answer):
                print('Invalid address; enter an IPv4 address such as 192.168.8.1.')
                continue
            if ips and answer not in ips:
                print(f'Note: {answer} is not one of the addresses currently listed for this laptop.')
            self.answers.address = answer
            self.state['address'] = answer
            self.save_state()
            return answer

    def _tool_hint(self, name):
        mac = self.platform == 'darwin'
        if name in ('node', 'npm'):
            return 'Install Node.js (which includes npm) with: brew install node' if mac else 'Install with: sudo apt install nodejs npm'
        if name == 'git':
            return 'Install with: xcode-select --install (or brew install git)' if mac else 'Install with: sudo apt install git'
        if name == 'openssl':
            return 'Install with: brew install openssl' if mac else 'Install with: sudo apt install openssl'
        return 'Install it with your package manager.'

    def _run_tool_command(self, command, failure):
        try:
            code = self.command_runner(command, env=self.env, cwd=self.paths.root)
        except OSError:
            code = 1
        if code != 0:
            print(failure)
            return False
        return True

    def check_tools(self, steps):
        """Check tools needed by the chosen steps before anything is changed."""
        fresh = 'fresh' in steps
        build = fresh or 'build' in steps
        gateway_step = fresh or 'gateway' in steps
        roles = _board_roles(steps)
        external = []
        if build:
            external.append('git')
        if gateway_step:
            external.extend(('openssl', 'node', 'npm'))
        missing = [name for name in external if not self._which(name)]
        if missing:
            for name in missing:
                print(f'Missing required tool: {name}. {self._tool_hint(name)}')
            print('Install the missing tools and run again.')
            return False

        if build or 'node2' in roles:
            if find_pio(self.env) is None:
                penv = self._home() / PLATFORMIO_PENV
                answer = self.setup.choice(
                    'PlatformIO was not found. Create ~/.platformio/penv and install PlatformIO? [yes/no] (default yes): ',
                    ('yes', 'no'), 'yes')
                if answer != 'yes':
                    print('PlatformIO is required to build and flash firmware. Install it and run again.')
                    return False
                print('Installing PlatformIO into ~/.platformio/penv ...')
                if not self._run_tool_command(
                        [sys.executable, '-m', 'venv', str(penv)],
                        'Could not create ~/.platformio/penv. Install PlatformIO and run again.'):
                    return False
                if not self._run_tool_command(
                        [str(penv / 'bin' / 'python'), '-m', 'pip', 'install', 'platformio'],
                        'PlatformIO install failed. This step needs an internet connection; connect and run again.'):
                    return False
                if find_pio(self.env) is None:
                    print('PlatformIO was installed but pio was not found at ~/.platformio/penv/bin/pio.')
                    return False

        if gateway_step or roles:
            broker = find_mosquitto('mosquitto', env=self.env)
            passwd = find_mosquitto('mosquitto_passwd', env=self.env)
            if not broker or not passwd:
                if self.platform == 'darwin':
                    answer = self.setup.choice(
                        "Mosquitto was not found. Install it with 'brew install mosquitto'? [yes/no] (default yes): ",
                        ('yes', 'no'), 'yes')
                    if answer != 'yes':
                        print('Mosquitto is required for the local gateway and boards. Install it with: brew install mosquitto')
                        return False
                    print('Installing Mosquitto with brew ...')
                    if not self._run_tool_command(['brew', 'install', 'mosquitto'],
                                                  'brew install mosquitto failed. Install Mosquitto and run again.'):
                        return False
                    broker = find_mosquitto('mosquitto', env=self.env)
                    passwd = find_mosquitto('mosquitto_passwd', env=self.env)
                    if not broker or not passwd:
                        print('Mosquitto was not found after brew install mosquitto.')
                        return False
                else:
                    print('Mosquitto was not found. Install it with: sudo apt install mosquitto mosquitto-clients')
                    return False
        return True

    def _recover_dashboard_backup(self, node_modules, backup, lock_digest):
        if not (backup.exists() or backup.is_symlink()):
            return
        if not _node_modules_complete(node_modules, lock_digest):
            if node_modules.exists() or node_modules.is_symlink():
                _remove_path(node_modules)
            shutil.move(str(backup), str(node_modules))
            print('Restored the previous dashboard node_modules left from an interrupted run.')
        else:
            _remove_path(backup)
            print('Removed the old dashboard node_modules left from an interrupted run.')

    def install_dashboard_packages(self):
        """Install dashboard packages from pnpm-lock.yaml when node_modules is missing, foreign or unstamped."""
        frontend = self.paths.frontend
        digest = _lock_digest(frontend)
        node_modules = frontend / 'node_modules'
        run_dir = self.paths.gateway / '.run'
        backup = self.paths.gateway / DASHBOARD_BACKUP
        self._recover_dashboard_backup(node_modules, backup, digest)
        if not dashboard_needs_install(frontend):
            return
        foreign = node_modules.exists() or node_modules.is_symlink()
        if foreign:
            foreign = not (node_modules / '.pnpm').is_dir() or (node_modules / '.package-lock.json').exists()
        moved = False
        if foreign:
            run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(run_dir, 0o700)
            if backup.exists() or backup.is_symlink():
                _remove_path(backup)
            print('Moving the existing node_modules not installed by pnpm aside before installing from pnpm-lock.yaml ...')
            shutil.move(str(node_modules), str(backup))
            moved = True

        def restore_foreign():
            if moved:
                if node_modules.exists() or node_modules.is_symlink():
                    _remove_path(node_modules)
                if backup.exists() or backup.is_symlink():
                    shutil.move(str(backup), str(node_modules))

        stamp = node_modules / DASHBOARD_STAMP
        if stamp.exists() or stamp.is_symlink():
            stamp.unlink()
        remove_undo = self.add_undo(restore_foreign) if moved else (lambda: None)
        env = dict(self.env)
        env['CI'] = 'true'
        print('Installing dashboard packages with pnpm from pnpm-lock.yaml ...')
        try:
            code = self.command_runner(['npx', '--yes', PNPM_VERSION, 'install', '--frozen-lockfile'],
                                       env=env, cwd=frontend)
        except KeyboardInterrupt:
            raise
        except BaseException:
            if moved:
                remove_undo()
                restore_foreign()
            raise
        if code != 0:
            if moved:
                remove_undo()
                restore_foreign()
            raise DeployError('Dashboard package install failed. This stage needs an internet connection; '
                              'connect and run again. Nothing has been changed yet.')
        remove_undo()
        if moved and (backup.exists() or backup.is_symlink()):
            _remove_path(backup)
        (node_modules / DASHBOARD_STAMP).write_text(digest + '\n', encoding='utf-8')

    def build_node1(self, adc_gpio):
        inputs_sha = node1_inputs_hash(self.paths.root)
        print('Building Node 1 firmware (the first run clones Tasmota and downloads the toolchain) ...')
        env = dict(self.env)
        env.pop('PLATFORMIO_BUILD_FLAGS', None)
        env['FIRE_ADC_GPIO'] = str(adc_gpio)
        code = self.command_runner(['bash', str(self.paths.node1_build_script)], env=env, cwd=self.paths.root)
        if code != 0:
            raise DeployError('Node 1 build failed; stopping.')
        image = self.paths.node1_image
        try:
            image_sha = sha256_file(image)
        except OSError:
            raise DeployError(f'Node 1 build finished but the image is missing: {image}') from None
        record = {'adc_gpio': adc_gpio, 'image_sha256': image_sha, 'inputs_sha256': inputs_sha}
        self.state['node1_build'] = record
        self.save_state()
        print(f'Node 1 image: {image}')
        print(f'Node 1 image sha256: {image_sha}')

    def build_node2(self, threshold_mv, default_mv):
        pio = find_pio(self.env)
        if pio is None:
            raise DeployError('Node 2 build failed: PlatformIO (pio) was not found.')
        if threshold_mv != default_mv:
            print(f'Node 2 smoke threshold {threshold_mv} mV differs from config.h ({default_mv} mV); '
                  f'passing -DLOCAL_SMOKE_THRESHOLD_MV={threshold_mv} for this build.')
        else:
            print(f'Node 2 smoke threshold {threshold_mv} mV (from config.h).')
        print('Editing hw/firmware/include/config.h makes a threshold change permanent. '
              'Set the same value in CoreIOT/fire_alarm_detection.json.')
        env = node2_env(threshold_mv, default_mv, base=self.env)
        print('Building Node 2 firmware ...')
        code = self.command_runner([pio, 'run', '-d', str(self.paths.firmware), '-e', 'yolo_uno'],
                        env=env, cwd=self.paths.root)
        if code != 0:
            raise DeployError('Node 2 build failed; stopping.')
        print('Node 2 build complete.')

    def build_firmware(self):
        if self.paths.secrets_h.exists():
            print('Note: hw/firmware/include/secrets.h exists; its values are compiled in as defaults, '
                  'and USB settings override them.')
        self.current_step = 'Build firmware (Node 1)'
        self.build_node1(self.answers.adc_gpio)
        self.current_step = 'Build firmware (Node 2)'
        self.build_node2(self.answers.threshold_mv, self.answers.threshold_default)

    def run(self, steps):
        if isinstance(steps, str):
            steps = parse_selection(steps)
        else:
            chosen = set(steps)
            if any(action not in ACTIONS for action in chosen):
                raise ValueError('Unknown step.')
            steps = tuple(action for action in ACTIONS if action in chosen)
        if 'fresh' in steps and len(steps) > 1:
            raise ValueError("'fresh' cannot be combined with other steps.")
        if not self.isatty() and any(action not in ('status', 'stop') for action in steps):
            print("These steps need an interactive terminal. Only 'status' and 'stop' can run without one.",
                  file=sys.stderr)
            return 1
        fresh = 'fresh' in steps
        self.fresh = fresh
        build = fresh or 'build' in steps
        gateway_step = fresh or 'gateway' in steps
        roles = _board_roles(steps)
        pair_step = 'pair' in steps
        ask_pair = roles == ROLES and not pair_step
        try:
            if gateway_step or roles:
                self.current_step = 'Recover local gateway'
                self.services.recover()
            if build or gateway_step or roles:
                self.current_step = 'Questions'
                self.answers = self.collect_answers(build, gateway_step, roles, ask_pair)
                self.current_step = 'Tool checks'
                if not self.check_tools(steps):
                    self._run_undo()
                    return 1
                self.current_step = 'Summary'
                self.print_summary(build, gateway_step, roles, ask_pair)
                if self.setup.choice('Continue? [yes/no] (default no): ', ('yes', 'no'), 'no') != 'yes':
                    print('Cancelled.')
                    return 0
                self._save_non_secret_answers(build, roles)

            if gateway_step:
                self.current_step = 'Dashboard packages'
                self.install_dashboard_packages()
            if build:
                self.build_firmware()
            if gateway_step or roles:
                self.current_step = 'Hotspot address'
                self.ask('Join the hotspot on this laptop, then press Enter: ')
                self.ask_address()

            if gateway_step:
                self.current_step = 'Deploy local gateway'
                gateway(self)
            if roles:
                self.current_step = 'Flash and set up ' + ', '.join(roles)
                boards(self, roles)
            if pair_step or (ask_pair and self.answers.pair):
                self.current_step = 'Pair boards'
                pair(self)
            elif roles:
                print(UNPAIRED)
            if 'status' in steps:
                self.current_step = 'Status'
                status(self)
            if 'stop' in steps:
                self.current_step = 'Stop local gateway'
                stop(self)
            self._undo.clear()
            return 0
        except KeyboardInterrupt:
            self._run_undo()
            print(f'\nStopped during {self.current_step}.')
            return 130
        except (DeployError, ServiceError, BoardError) as exc:
            self._run_undo()
            print(f'Deploy stopped during {self.current_step}: {exc}', file=sys.stderr)
            return 1
        except Exception as exc:
            self._run_undo()
            print(f'Deploy stopped during {self.current_step}: {type(exc).__name__}', file=sys.stderr)
            return 1


def gateway(app):
    app.services.deploy(app)


def boards(app, roles):
    Boards(app).run(roles)


def pair(app):
    Boards(app).pair()


def status(app):
    app.services.status()


def stop(app):
    app.services.stop()


def main(argv=None, app=None):
    args = list(sys.argv[1:] if argv is None else argv)
    app = Deploy() if app is None else app
    try:
        if args:
            try:
                steps = parse_selection(','.join(args))
            except ValueError as exc:
                print(f'deploy: {exc}', file=sys.stderr)
                return 2
        else:
            if not app.isatty():
                print("These steps need an interactive terminal. Only 'status' and 'stop' can run without one.",
                      file=sys.stderr)
                return 1
            app.current_step = 'menu'
            steps = app.menu()
            if steps is None:
                return 0
        return app.run(steps)
    except KeyboardInterrupt:
        print('\nStopped during menu.')
        return 130
    except Exception as exc:
        print(f'Deploy stopped: {type(exc).__name__}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
