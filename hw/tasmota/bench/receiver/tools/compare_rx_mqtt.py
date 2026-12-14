#!/usr/bin/env python3
"""Offline comparison of sanitized receiver records against MQTT SENSOR payloads.

Keyed by (boot, seq), this reports, per sample:

  match         smoke equal (or the same smokeFault), ahtMs equal when either side carries it,
                and Temperature/Humidity within half a display step of --decimals
  mismatch      both sides present but a channel or value differs
  missing_rx    MQTT published the key, the receiver never logged it
  peer_only    normal 1 Hz receiver snapshot not selected by MQTT
  missing_mqtt gap over 7 s between MQTT snapshots or to a receiver capture boundary

Usage (no network, no broker, nothing is published):

  python3 compare_rx_mqtt.py --rx receiver.log --mqtt sensor.ndjson
  python3 compare_rx_mqtt.py --self-test

Inputs are NDJSON, one JSON object per line:

  --rx    receiver stdout; only {"ev":"rx",...} lines with sender ms are compared
  --mqtt  one tele/lab_node1/SENSOR payload per line; the nested Fire object carries
          v/boot/seq/ms/smoke|smokeFault/ahtMs and the driver object carries
          Temperature/Humidity (never from Global)

Use time-aligned captures from a healthy window. From cadence alone we can detect a
missing-publication gap, not infer exact missing keys or distinguish loss from a broker outage.
Exit status: 0 when MQTT samples match and no gap is detected, 1 on differences or gaps,
2 on bad input or no comparable MQTT samples (e.g. a broker-down-only capture).
Keep captures sanitized: this reader uses only the fields above and never prints other content.
"""

import argparse
import json
import math
import sys
from collections import defaultdict

UINT32 = 1 << 32
MQTT_MAX_GAP_MS = 7000


def iter_objects(path):
    """Yields (line_number, object); counts unparseable lines as None."""
    with open(path, "r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except ValueError:
                yield number, None
                continue
            yield number, value if isinstance(value, dict) else None


def rx_key(obj):
    if obj.get("ev") != "rx":
        return None
    return obj.get("boot"), obj.get("seq")


def mqtt_sample(obj):
    """Flattens one SENSOR payload into the receiver's field names, or None if it has no Fire."""
    fire = obj.get("Fire")
    if not isinstance(fire, dict) or fire.get("v") != 1:
        return None
    sample = {
        "boot": fire.get("boot"),
        "seq": fire.get("seq"),
        "ms": fire.get("ms"),
        "ahtMs": fire.get("ahtMs"),
        "temperature": None,
        "humidity": None,
    }
    if "smoke" in fire and "smokeFault" in fire:
        return None
    if "smoke" in fire:
        sample["smoke"] = fire["smoke"]
    elif "smokeFault" in fire:
        sample["smokeFault"] = fire["smokeFault"]
    else:
        return None
    for name, value in obj.items():
        if name in ("Fire", "Global") or not isinstance(value, dict):
            continue
        if "Temperature" in value and "Humidity" in value:
            sample["temperature"] = value["Temperature"]
            sample["humidity"] = value["Humidity"]
            break
    return sample


def as_number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def compare_sample(rx, mq, tolerance):
    """Returns a list of human-readable differences; empty means the sample matches."""
    problems = []
    if rx["ms"] != mq["ms"]:
        problems.append("ms differs")
    rx_smoke = "smoke" in rx
    mq_smoke = "smoke" in mq
    rx_fault = "smokeFault" in rx
    mq_fault = "smokeFault" in mq
    if rx_smoke != mq_smoke or rx_fault != mq_fault:
        problems.append("smoke channel differs")
    elif rx_smoke and rx["smoke"] != mq["smoke"]:
        problems.append("smoke %s != %s" % (rx["smoke"], mq["smoke"]))
    elif rx_fault and rx["smokeFault"] != mq["smokeFault"]:
        problems.append("smokeFault %s != %s" % (rx["smokeFault"], mq["smokeFault"]))

    rx_aht = rx.get("ahtMs") is not None
    mq_aht = mq.get("ahtMs") is not None
    if rx_aht != mq_aht:
        problems.append("ahtMs channel differs")
    elif rx_aht:
        if rx["ahtMs"] != mq["ahtMs"]:
            problems.append("ahtMs %s != %s" % (rx["ahtMs"], mq["ahtMs"]))
        else:
            for field in ("temperature", "humidity"):
                left = as_number(rx.get(field))
                right = as_number(mq.get(field))
                if left is None or right is None:
                    problems.append("%s missing on one side" % field)
                elif not math.isfinite(left) or not math.isfinite(right):
                    problems.append("%s is not finite" % field)
                elif abs(left - right) > tolerance:
                    problems.append("%s %s != %s" % (field, left, right))
    return problems


def times_by_boot(samples):
    times = defaultdict(list)
    for (boot, _), sample in samples.items():
        times[boot].append(sample["ms"])
    return times


def mqtt_gaps(receiver, mqtt):
    rx_times, mq_times = times_by_boot(receiver), times_by_boot(mqtt)
    for boot in sorted(rx_times.keys() | mq_times.keys()):
        peer, published = rx_times[boot], mq_times[boot]
        origin = (published or peer)[0]

        def relative(ms):
            # Bench captures are much shorter than half the uint32 clock range.
            return (ms - origin + UINT32 // 2) % UINT32 - UINT32 // 2

        points = sorted(relative(ms) for ms in published)
        if peer:
            edges = [relative(ms) for ms in peer]
            if not points or min(edges) < points[0]:
                points.insert(0, min(edges))
            if max(edges) > points[-1]:
                points.append(max(edges))
        for start, end in zip(points, points[1:]):
            if end - start > MQTT_MAX_GAP_MS:
                first, last = (origin + start) % UINT32, (origin + end) % UINT32
                yield ("missing_mqtt", f"boot={boot} ms={first}..{last}", f"{end - start} ms gap")


def compare(receiver, mqtt, decimals):
    """Compares samples by key and checks for gaps in the slower MQTT stream."""
    tolerance = 10.0 ** -decimals / 2.0 + 1e-6
    verdicts = []
    for key in sorted(set(receiver) | set(mqtt)):
        boot, seq = key
        label = "boot=%s seq=%s" % (boot, seq)
        if key not in receiver:
            verdicts.append(("missing_rx", label, "in MQTT, no receiver record"))
        elif key not in mqtt:
            verdicts.append(("peer_only", label, ""))
        else:
            problems = compare_sample(receiver[key], mqtt[key], tolerance)
            if problems:
                verdicts.append(("mismatch", label, "; ".join(problems)))
            else:
                verdicts.append(("match", label, ""))
    return verdicts + list(mqtt_gaps(receiver, mqtt))


def u32(value):
    return type(value) is int and 0 <= value < UINT32


def load(paths, flatten):
    samples = {}
    ignored = 0
    for path in paths:
        for _, obj in iter_objects(path):
            sample = None if obj is None else flatten(obj)
            if sample is not None:
                boot, seq, record = sample
                if (isinstance(boot, str) and len(boot) == 8
                        and all(c in "0123456789abcdef" for c in boot)
                        and u32(seq) and u32(record.get("ms"))):
                    samples[boot, seq] = record
                    continue
            ignored += 1
    return samples, ignored


def rx_flatten(obj):
    key = rx_key(obj)
    if key is None or key[0] is None or key[1] is None:
        return None
    return key[0], key[1], dict(obj)


def mqtt_flatten(obj):
    sample = mqtt_sample(obj)
    if sample is None:
        return None
    return sample["boot"], sample["seq"], sample


def input_problem(receiver, mqtt):
    """An empty sample set is a mis-captured input, never a pass."""
    if not receiver:
        return "no receiver samples in --rx (expected {\"ev\":\"rx\"} lines with sender ms)"
    if not mqtt:
        return "no SENSOR samples in --mqtt (wrong file, missing Fire, or a -v topic prefix)"
    return None


def report(verdicts, rx_samples, mqtt_samples, ignored_rx, ignored_mqtt, decimals):
    counts = {"match": 0, "mismatch": 0, "missing_rx": 0, "missing_mqtt": 0, "peer_only": 0}
    for kind, label, detail in verdicts:
        counts[kind] += 1
        if kind not in ("match", "peer_only"):
            print("%-12s %s  %s" % (kind, label, detail))
    print(
        "matched=%d mismatch=%d missing_rx=%d missing_mqtt_gaps=%d peer_only=%d "
        "rx_samples=%d mqtt_samples=%d "
        "ignored_rx=%d ignored_mqtt=%d aht_decimals=%d"
        % (
            counts["match"],
            counts["mismatch"],
            counts["missing_rx"],
            counts["missing_mqtt"],
            counts["peer_only"],
            rx_samples,
            mqtt_samples,
            ignored_rx,
            ignored_mqtt,
            decimals,
        )
    )
    ok = counts["mismatch"] == 0 and counts["missing_rx"] == 0 and counts["missing_mqtt"] == 0
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


def self_test():
    boot = "7ab032cf"
    rx, mqtt = {}, {}
    for seq in range(60):
        # Exercise sender millis wrap and a nonzero cadence phase in the same capture.
        ms = (UINT32 - 20000 + seq * 1000) % UINT32
        sample = {"v": 1, "boot": boot, "seq": seq, "ms": ms}
        if seq < 29:
            sample.update(smoke=420, ahtMs=ms, temperature=31.54, humidity=55.0)
        else:
            sample.update(smokeFault="invalid")
        rx[boot, seq] = sample
        if seq % 5 == 3:
            payload = {"Fire": sample, "Global": {"Temperature": 42, "Humidity": 0}}
            if "ahtMs" in sample:
                payload["AHT2X"] = {"Temperature": 31.5, "Humidity": 55.0}
            mqtt[boot, seq] = mqtt_sample(payload)

    verdicts = compare(rx, mqtt, 1)
    assert [kind for kind, _, _ in verdicts].count("match") == 12, verdicts
    assert [kind for kind, _, _ in verdicts].count("peer_only") == 48, verdicts

    dropped = dict(mqtt)
    del dropped[boot, 18]
    gaps = list(mqtt_gaps(rx, dropped))
    assert len(gaps) == 1 and gaps[0][2] == "10000 ms gap", gaps
    outage = {key: value for key, value in mqtt.items() if not 18 <= key[1] <= 38}
    gaps = list(mqtt_gaps(rx, outage))
    assert len(gaps) == 1 and gaps[0][2] == "30000 ms gap", gaps
    for end in (10, 50):
        trailing = {key: value for key, value in mqtt.items() if key[1] < end}
        assert len(list(mqtt_gaps(rx, trailing))) == 1
    leading = {key: value for key, value in mqtt.items() if key[1] >= 13}
    assert len(list(mqtt_gaps(rx, leading))) == 1

    bad_radio = dict(rx)
    del bad_radio[boot, 8]
    bad_radio[boot, 3] = dict(rx[boot, 3], smoke=421)
    # Global cannot fill in a missing AHT driver object, even if it has matching values.
    missing_aht = {"Fire": rx[boot, 13], "Global": {"Temperature": 31.5, "Humidity": 55.0}}
    bad_mqtt = dict(mqtt)
    bad_mqtt[boot, 13] = mqtt_sample(missing_aht)
    verdicts = {label: kind for kind, label, _ in compare(bad_radio, bad_mqtt, 1)}
    assert verdicts[f"boot={boot} seq=3"] == "mismatch", verdicts
    assert verdicts[f"boot={boot} seq=8"] == "missing_rx", verdicts
    assert verdicts[f"boot={boot} seq=13"] == "mismatch", verdicts
    # Display precision: 31.54 and 31.50 differ by 0.04, inside half a 0.1 step.
    assert compare_sample(
        {"ms": 1, "smoke": 1, "ahtMs": 1, "temperature": 31.54, "humidity": 55.0},
        {"ms": 1, "smoke": 1, "ahtMs": 1, "temperature": 31.50, "humidity": 55.0},
        0.050001,
    ) == []
    assert compare_sample(
        {"ms": 1, "smoke": 1, "ahtMs": 1, "temperature": 31.56, "humidity": 55.0},
        {"ms": 1, "smoke": 1, "ahtMs": 1, "temperature": 31.50, "humidity": 55.0},
        0.050001,
    ) != []
    # A SENSOR payload without Fire is not a comparison sample.
    assert mqtt_sample({"Time": "x", "AHT1X": {"Temperature": 1, "Humidity": 2}}) is None
    # Empty input is a capture mistake, not a pass.
    assert input_problem(rx, mqtt) is None
    assert input_problem({}, mqtt) is not None
    assert input_problem(rx, {}) is not None
    print("self-test ok")


def main():
    parser = argparse.ArgumentParser(
        description="Compare sanitized receiver records with MQTT SENSOR payloads by (boot, seq)."
    )
    parser.add_argument("--rx", nargs="+", metavar="FILE", help="receiver NDJSON log")
    parser.add_argument("--mqtt", nargs="+", metavar="FILE", help="SENSOR payload NDJSON")
    parser.add_argument(
        "--decimals",
        type=int,
        default=1,
        help="display precision of the MQTT AHT values (default 1)",
    )
    parser.add_argument("--self-test", action="store_true", help="run the built-in checks")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not args.rx or not args.mqtt:
        parser.error("--rx and --mqtt are required unless --self-test is used")

    receiver, ignored_rx = load(args.rx, rx_flatten)
    mqtt, ignored_mqtt = load(args.mqtt, mqtt_flatten)
    problem = input_problem(receiver, mqtt)
    if problem:
        print("error: " + problem, file=sys.stderr)
        return 2
    return report(
        compare(receiver, mqtt, args.decimals),
        len(receiver),
        len(mqtt),
        ignored_rx,
        ignored_mqtt,
        args.decimals,
    )


if __name__ == "__main__":
    sys.exit(main())
