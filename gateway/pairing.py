"""Local operator and MQTT enrollment for the two ESP-NOW roles."""

import argparse
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
import json
import os
if os.name == 'nt':
    import msvcrt
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path.home() / '.firealarm-pairing'
PREFIX = 'lab/pair/v1/'
ROLES = ('node1', 'node2')
TOPICS = {f'{PREFIX}{role}/{op}': (role, op) for role in ROLES for op in ('hello', 'ack')}
MAX_GENERATION = 2**32 - 1


def _unique(fields):
    obj = dict(fields)
    if len(obj) != len(fields):
        raise ValueError('Duplicate field')
    return obj


def _decode(payload, op):
    if len(payload) > 512:
        return None
    try:
        msg = json.loads(payload.decode('ascii'), object_pairs_hook=_unique)
    except ValueError:
        return None
    field = 'mac' if op == 'hello' else 'state'
    if not isinstance(msg, dict) or msg.keys() != {'v', 'nonce', 'generation', field}:
        return None
    if type(msg['v']) is not int or msg['v'] != 1:
        return None
    if type(msg['generation']) is not int or not 0 <= msg['generation'] <= MAX_GENERATION:
        return None
    if not isinstance(msg['nonce'], str) or not re.fullmatch('[0-9a-f]{32}', msg['nonce']):
        return None
    if op == 'hello':
        mac = msg['mac']
        if not isinstance(mac, str) or not re.fullmatch('[0-9a-f]{12}', mac):
            return None
        if mac == '000000000000' or int(mac[:2], 16) & 1:
            return None
    elif msg['state'] not in ('staged', 'active'):
        return None
    return msg


@contextmanager
def _file_lock(lock):
    if fcntl is not None:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
        return
    if os.name == 'nt':
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        return
    yield


@contextmanager
def journal(root):
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if root.is_symlink() or (os.name != 'nt' and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise PermissionError('Pairing directory must be private')
    path = root / 'pair.json'
    # Lock a stable inode: the journal itself is replaced on commit.
    with (root / 'lock').open('a+') as lock:
        with _file_lock(lock):
            if path.exists():
                if path.is_symlink() or (os.name != 'nt' and path.stat().st_mode & 0o077):
                    raise PermissionError('Pairing journal must be private')
                data = json.loads(path.read_text())
            else:
                data = {'seen': {}, 'pair': None}
            before = json.dumps(data)
            yield data
            after = json.dumps(data)
            if before != after:
                with tempfile.NamedTemporaryFile('w', dir=root, delete=False) as tmp:
                    tmp.write(after)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp.name, path)


def approve(data, channel, rotate=False):
    old = data['pair']
    if bool(old) != rotate:
        raise ValueError('Use approve for first enrollment and rotate for an existing pair')
    seen = data['seen']
    if any(r not in seen or not 0 <= time.time() - seen[r]['time'] <= 90 for r in ROLES):
        raise ValueError('Wait for recent hellos from both roles')
    macs = {r: seen[r]['mac'] for r in ROLES}
    if len(set(macs.values())) != 2 or not 1 <= channel <= 13:
        raise ValueError('Require distinct stations and a channel from 1 to 13')
    generation = max(old['generation'] if old else 0, *(seen[r]['generation'] for r in ROLES)) + 1
    if generation > MAX_GENERATION:
        raise ValueError('Generation exhausted')
    if old and macs == old['macs']:
        data['previous'] = old
    else:
        data.pop('previous', None)
    data['pair'] = dict(macs=macs, channel=channel, generation=generation,
                        pmk=secrets.token_hex(16), lmk=secrets.token_hex(16),
                        states=dict.fromkeys(ROLES, 'pending'), confirmed=False)


class Pairing:
    def __init__(self, root=ROOT):
        self.root = root
        self.sessions = {}

    def receive(self, topic, payload):
        role, op = TOPICS[topic]
        msg = _decode(payload, op)
        if not msg:
            return []
        with journal(self.root) as data:
            pair = data['pair']
            if op == 'hello':
                now = time.time()
                seen = data['seen'].get(role, {})
                # Do not let a replayed hello restore an earlier ACK challenge.
                recent = data.setdefault('nonces', {}).setdefault(role, [])
                if msg['nonce'] in recent and recent[-1] != msg['nonce']:
                    return []
                if msg['nonce'] not in recent:
                    recent.append(msg['nonce'])
                    del recent[:-64]
                self.sessions.pop(role, None)
                if (seen.get('mac') != msg['mac'] or seen.get('generation') != msg['generation']
                        or now - seen['time'] >= 30):
                    data['seen'][role] = dict(mac=msg['mac'], generation=msg['generation'], time=now)
                if not pair:
                    return []
                if pair['macs'][role] != msg['mac'] or msg['generation'] > pair['generation']:
                    pair['confirmed'] = False
                    return []
                if pair['states'][role] == 'active' and msg['generation'] < pair['generation']:
                    # Never automatically reissue keys to a reset or rolled-back device.
                    pair['confirmed'] = False
                    return []
                self.sessions[role] = (msg['nonce'], pair['generation'])
            elif not pair or self.sessions.get(role) != (msg['nonce'], msg['generation']) or msg['generation'] != pair['generation']:
                return []
            elif msg['state'] == 'staged':
                if pair['states'][role] != 'pending':
                    return []
                pair['states'][role] = 'staged'
                if 'pending' in pair['states'].values():
                    return []
            else:
                if 'pending' in pair['states'].values() or pair['states'][role] != 'staged':
                    return []
                pair['states'][role] = 'active'
                return []

            # Publish only after the transition has been persisted by journal().
            targets = [role] if op == 'hello' else ROLES
            replies = []
            for target in targets:
                session = self.sessions.get(target)
                if not session or session[1] != pair['generation'] or pair['states'][target] == 'active':
                    continue
                config = dict(v=1, nonce=session[0], mac=pair['macs'][target], generation=pair['generation'])
                if pair['states'][target] == 'pending':
                    other = 'node2' if target == 'node1' else 'node1'
                    config.update(action='stage', peer=pair['macs'][other], channel=pair['channel'],
                                  pmk=pair['pmk'], lmk=pair['lmk'])
                elif 'pending' not in pair['states'].values():
                    config['action'] = 'activate'
                else:
                    continue
                replies.append((f'{PREFIX}{target}/config', json.dumps(config, separators=(',', ':'))))
            return replies


def status(data):
    pair = data['pair']
    return {'seen': data['seen'], 'approved': None if not pair else {
        k: pair[k] for k in ('generation', 'macs', 'channel', 'states', 'confirmed')}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for action in ('approve', 'rotate'):
        commands.add_parser(action).add_argument('--channel', type=int, required=True)
    commands.add_parser('status')
    commands.add_parser('confirm')
    args = parser.parse_args()
    try:
        with journal(ROOT) as data:
            snapshot = status(data)
            print(json.dumps(snapshot, indent=2))
        if args.command == 'status':
            return
        prompt = ('Observed fresh encrypted frames on the receiver for this generation?' if args.command == 'confirm'
                  else 'Verified both station addresses and revoked any replaced login?')
        if input(prompt + ' Type yes: ') != 'yes':
            return
        with journal(ROOT) as data:
            current = status(data)
            if current['approved'] != snapshot['approved'] or any(
                    current['seen'].get(r, {}).get(k) != snapshot['seen'].get(r, {}).get(k)
                    for r in ROLES for k in ('mac', 'generation')):
                raise ValueError('Pair changed; review again')
            if args.command == 'confirm':
                pair = data['pair']
                if not pair or any(pair['states'][r] != 'active' or data['seen'][r]['mac'] != pair['macs'][r]
                                   or data['seen'][r]['generation'] != pair['generation']
                                   or not 0 <= time.time() - data['seen'][r]['time'] <= 90 for r in ROLES):
                    raise ValueError('Wait for both active ACKs and matching post-activation hellos')
                pair['confirmed'] = True
            else:
                approve(data, args.channel, args.command == 'rotate')
        print('Recorded. Run pairing.py status to inspect progress.')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
