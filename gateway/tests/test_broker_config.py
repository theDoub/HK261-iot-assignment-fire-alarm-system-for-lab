# Broker documentation regression: the shipped config stays authenticated and
# listener-explicit, and the ACL keeps the monitor login read-only and off $SYS.
from pathlib import Path

GATEWAY = Path(__file__).resolve().parents[1]


def _active_lines(name: str) -> list[str]:
    return [line.strip() for line in (GATEWAY / name).read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def test_conf_binds_loopback_and_requires_credentials():
    conf = _active_lines("mosquitto.conf")
    assert "listener 1883 127.0.0.1" in conf
    assert "allow_anonymous false" in conf
    assert not any(line.startswith("listener 1883 0.0.0.0") for line in conf)
    assert "password_file gateway/mosquitto.passwd" in conf
    assert "acl_file gateway/mosquitto.acl" in conf


def test_monitor_is_read_only_and_not_on_sys_topics():
    lines = _active_lines("mosquitto.acl")
    start = lines.index("user monitor")
    monitor = lines[start + 1:]
    assert monitor and all(line.startswith("topic read ") for line in monitor)
    assert not any(line.split(maxsplit=2)[2].lstrip("/").startswith("$SYS") for line in monitor)
