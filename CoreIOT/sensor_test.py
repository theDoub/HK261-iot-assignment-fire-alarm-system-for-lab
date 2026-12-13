"""Cross-platform sensor telemetry test sequence for CoreIOT (macOS / Linux / Windows)."""
import argparse
import getpass
import json
import sys
import time
import urllib.error
import urllib.request


# The rule chain counts at most one reading per 5 s slot: a step under 4 s is a
# duplicate and a step over 7 s (e.g. one missed tick) restarts the run, so keep
# consecutive samples about 5 s apart.
CADENCE_S = 5.0


def build_payload(temperature=None, smoke=None, sample_ts=None):
    payload = {}
    if temperature is not None:
        payload['temperature'] = temperature
    if smoke is not None:
        payload['smoke'] = smoke
    if not payload:
        raise ValueError('At least one of temperature or smoke must be provided')
    if sample_ts is None:
        sample_ts = int(time.time() * 1000)
    payload['sampleTs'] = int(sample_ts)
    return payload


def send_fire_data(base_url, token, temperature=None, smoke=None, sample_ts=None, timeout=10):
    payload = build_payload(temperature=temperature, smoke=smoke, sample_ts=sample_ts)
    data = json.dumps(payload).encode('utf-8')
    url = f"{base_url.rstrip('/')}/api/v1/{token}/telemetry"
    req = urllib.request.Request(
        url,
        data=data,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            pass
    except (urllib.error.URLError, TimeoutError, OSError):
        # Never echo the URL because it contains the device access token.
        raise RuntimeError(
            'Telemetry send failed. Check sensor token, connectivity and CoreIOT endpoint.'
        ) from None
    print(f'Sent: {payload}', flush=True)


def confirm_step(expected, manual, delay_s):
    if manual:
        input(f'Verify {expected} on dashboard, then press Enter: ')
    else:
        time.sleep(delay_s)


def run_sequence(send, manual, delay):
    """Replay the rule-chain test sequence; send(temperature=None, smoke=None) delivers one sample.

    Samples must stay 4-7 s apart: the chain counts one reading per 5 s slot, so a faster
    repeat is treated as a duplicate and a longer gap (a 10 s step is one missed tick)
    restarts the consecutive run.
    """
    print('TEST 1: NORMAL BASELINE (3 samples to ensure clean initial state)')
    for _ in range(3):
        send(temperature=28, smoke=100)
        confirm_step('NORMAL / OFF / OFF; no active alarm', manual, delay)

    print('TEST 2: TRANSIENT SPIKE (1 abnormal -> 1 normal, must NOT trigger alarm)')
    send(temperature=45, smoke=150)
    confirm_step('WARNING (count=1) / OFF / OFF', manual, delay)
    send(temperature=28, smoke=100)
    confirm_step('NORMAL (count=0) / OFF / OFF; 0 alarms created', manual, delay)

    print('TEST 2b: CADENCE GAP RESET (a skipped 5 s slot restarts the consecutive run)')
    send(temperature=45, smoke=150)
    confirm_step('WARNING (count=1) / OFF / OFF', manual, delay)
    time.sleep(10.0)  # one missed 5 s tick; the chain restarts the run above 7 s, in both modes
    send(temperature=46, smoke=200)
    confirm_step('WARNING (count=1 again, not 2: the gap reset the run) / OFF / OFF', manual, delay)
    send(temperature=28, smoke=100)
    confirm_step('NORMAL (count=0) / OFF / OFF', manual, delay)

    print('TEST 3: PARTIAL TELEMETRY + 3-CYCLE ACTIVATION')
    send(smoke=500)
    confirm_step('WARNING (count=1, smoke-only fault resilience) / OFF / OFF', manual, delay)
    send(temperature=46, smoke=200)
    confirm_step('WARNING (count=2) / OFF / OFF', manual, delay)
    send(temperature=47, smoke=500)
    confirm_step(
        'FIRE_ALARM (count=3) / ON / ON; one Critical alarm; exactly 1 notification; '
        'RPC setAlarm(ON, revision=R)',
        manual, max(delay, 10.0),
    )
    send(temperature=48, smoke=520)
    confirm_step(
        'FIRE_ALARM / ON / ON; 2nd setAlarm(ON, revision=R) repeated sync; still 1 notification',
        manual, delay,
    )

    print('TEST 4: REMOTE MUTE + POST-MUTE ABNORMAL RESILIENCE')
    input('Click Mute Buzzer on dashboard, verify FIRE_ALARM / OFF / ON, then press Enter: ')
    send(temperature=48, smoke=520)
    confirm_step(
        'FIRE_ALARM / OFF / ON; 3rd setAlarm(ON, revision=R) with the same revision must not '
        'un-mute; no duplicate alarm or notification',
        manual, delay,
    )

    print('TEST 4b: INVALID SMOKE SENTINEL (smoke=-1 must NOT count as clean air)')
    send(smoke=-1)
    confirm_step('FIRE_ALARM / OFF / ON (smoke=-1 alone is dropped; state untouched)', manual, delay)
    send(temperature=28, smoke=-1)
    confirm_step(
        'FIRE_ALARM / OFF / ON (invalid smoke is not normal evidence; smoke recovery count unchanged)',
        manual, delay,
    )

    print('TEST 5: ANTI-FLAPPING & 3-CYCLE AUTOMATIC RECOVERY')
    send(temperature=28, smoke=100)
    confirm_step('FIRE_ALARM / OFF / ON (1 normal sample must NOT clear alarm yet)', manual, delay)
    send(temperature=28, smoke=100)
    confirm_step('FIRE_ALARM / OFF / ON (2nd normal sample)', manual, delay)
    send(temperature=28, smoke=100)
    confirm_step(
        'NORMAL / OFF / OFF; alarm Cleared; setAlarm(OFF, revision=R2 > R); total notifications = 1',
        manual, delay,
    )

    print('TEST 6: REPEATED OFF SYNC (recovers a lost Cleared RPC)')
    send(temperature=28, smoke=100)
    confirm_step(
        'NORMAL / OFF / OFF; setAlarm(OFF, revision=R2) repeated on the accepted sample',
        manual, delay,
    )

    print('TEST SEQUENCE COMPLETED - verify dashboard, RPC log and notification inbox, then mark PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='https://app.coreiot.io')
    parser.add_argument('--manual', action='store_true', help='Pause for manual verification at each step')
    parser.add_argument('--delay', type=float, default=CADENCE_S + 0.5,
                        help='Seconds between samples in timed mode (must stay 4-7 s)')
    args = parser.parse_args()

    token = getpass.getpass('Enter Fire_Sensor_Test access token: ').strip()
    if not token:
        parser.error('Token cannot be empty')

    try:
        run_sequence(
            lambda **sample: send_fire_data(args.base_url, token, **sample),
            args.manual,
            args.delay,
        )
    except RuntimeError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print('\nTest sequence cancelled.')
        sys.exit(130)


if __name__ == '__main__':
    main()
