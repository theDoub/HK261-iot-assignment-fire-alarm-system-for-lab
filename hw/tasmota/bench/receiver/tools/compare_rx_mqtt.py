#!/usr/bin/env python3
"""Offline comparison of sanitized receiver records against MQTT SENSOR payloads.

Keyed by (boot, seq), this reports, per sample:

  match         smoke equal (or the same smokeFault), ahtMs equal when either side carries it,
                and Temperature/Humidity within half a display step of --decimals
  mismatch      both sides present but a channel or value differs
  missing_rx    MQTT published the key, the receiver never logged it
  missing_mqtt  the receiver logged the key, MQTT never published it

Usage (no network, no broker, nothing is published):

  python3 compare_rx_mqtt.py --rx receiver.log --mqtt sensor.ndjson
  python3 compare_rx_mqtt.py --self-test

Inputs are NDJSON, one JSON object per line:

  --rx    receiver stdout; only {"ev":"rx",...} lines are compared, other events are counted
  --mqtt  one tele/lab_node1/SENSOR payload per line; the nested Fire object carries
          v/boot/seq/ms/smoke|smokeFault/ahtMs and the driver object carries
          Temperature/Humidity

Exit status: 0 when every key matches, 1 on any mismatch or missing sample, 2 on bad input.
Keep captures sanitized: this reader uses only the fields above and never prints other content.
"""

import argparse
import json
import math
import sys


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
        if name == "Fire" or not isinstance(value, dict):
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


def compare(receiver, mqtt, decimals):
    """Compares two {key: sample} maps. Returns (verdicts, ignored_counts)."""
    tolerance = 10.0 ** -decimals / 2.0 + 1e-6
    verdicts = []
    for key in sorted(set(receiver) | set(mqtt)):
        boot, seq = key
        label = "boot=%s seq=%s" % (boot, seq)
        if key not in receiver:
            verdicts.append(("missing_rx", label, "in MQTT, no receiver record"))
        elif key not in mqtt:
            verdicts.append(("missing_mqtt", label, "in receiver, no MQTT record"))
        else:
            problems = compare_sample(receiver[key], mqtt[key], tolerance)
            if problems:
                verdicts.append(("mismatch", label, "; ".join(problems)))
            else:
                verdicts.append(("match", label, ""))
    return verdicts


def load(paths, flatten):
    samples = {}
    ignored = 0
    for path in paths:
        for _, obj in iter_objects(path):
            sample = None if obj is None else flatten(obj)
            if sample is None or sample[0] is None or sample[1] is None:
                ignored += 1
                continue
            samples[(sample[0], sample[1])] = sample[2]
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
        return "no receiver samples in --rx (wrong file, or no {\"ev\":\"rx\"} lines)"
    if not mqtt:
        return "no SENSOR samples in --mqtt (wrong file, missing Fire, or a -v topic prefix)"
    return None


def report(verdicts, rx_samples, mqtt_samples, ignored_rx, ignored_mqtt, decimals):
    counts = {"match": 0, "mismatch": 0, "missing_rx": 0, "missing_mqtt": 0}
    for kind, label, detail in verdicts:
        counts[kind] += 1
        if kind != "match":
            print("%-12s %s  %s" % (kind, label, detail))
    print(
        "matched=%d mismatch=%d missing_rx=%d missing_mqtt=%d rx_samples=%d mqtt_samples=%d "
        "ignored_rx=%d ignored_mqtt=%d aht_decimals=%d"
        % (
            counts["match"],
            counts["mismatch"],
            counts["missing_rx"],
            counts["missing_mqtt"],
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
    rx = {
        ("7ab032cf", 42): {"smoke": 420, "ahtMs": 40000, "temperature": 31.50, "humidity": 55.00},
        ("7ab032cf", 43): {"smokeFault": "invalid"},
        ("7ab032cf", 44): {"smoke": 421, "ahtMs": 45000, "temperature": 31.5, "humidity": 55.0},
        ("7ab032cf", 45): {"smoke": 420, "ahtMs": 50000, "temperature": 31.5, "humidity": 55.0},
    }
    mqtt = {
        ("7ab032cf", 42): {"smoke": 420, "ahtMs": 40000, "temperature": 31.5, "humidity": 55.0},
        ("7ab032cf", 43): {"smokeFault": "invalid", "ahtMs": None},
        ("7ab032cf", 44): {"smoke": 422, "ahtMs": 45000, "temperature": 31.5, "humidity": 55.0},
        ("7ab032cf", 46): {"smoke": 420, "ahtMs": 55000, "temperature": 31.5, "humidity": 55.0},
    }
    verdicts = {label: kind for kind, label, _ in compare(rx, mqtt, 1)}
    assert verdicts["boot=7ab032cf seq=42"] == "match", verdicts
    assert verdicts["boot=7ab032cf seq=43"] == "match", verdicts
    assert verdicts["boot=7ab032cf seq=44"] == "mismatch", verdicts
    assert verdicts["boot=7ab032cf seq=45"] == "missing_mqtt", verdicts
    assert verdicts["boot=7ab032cf seq=46"] == "missing_rx", verdicts
    # Display precision: 31.54 and 31.50 differ by 0.04, inside half a 0.1 step.
    assert compare_sample(
        {"smoke": 1, "ahtMs": 1, "temperature": 31.54, "humidity": 55.0},
        {"smoke": 1, "ahtMs": 1, "temperature": 31.50, "humidity": 55.0},
        0.050001,
    ) == []
    assert compare_sample(
        {"smoke": 1, "ahtMs": 1, "temperature": 31.56, "humidity": 55.0},
        {"smoke": 1, "ahtMs": 1, "temperature": 31.50, "humidity": 55.0},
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
