# Broker documentation regression: the shipped config stays authenticated and
# listener-explicit, and the ACL keeps the monitor login read-only and off $SYS.
import ssl
from pathlib import Path


from config import GatewayConfig

GATEWAY = Path(__file__).resolve().parents[1]


def _active_lines(name: str) -> list[str]:
    return [line.strip() for line in (GATEWAY / name).read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def test_conf_binds_loopback_and_requires_credentials():
    conf = _active_lines("mosquitto.conf")
    listeners = [line for line in conf if line.startswith("listener ")]
    assert listeners == ["listener 8883 127.0.0.1"]
    listener = conf[conf.index(listeners[0]) + 1:]
    assert "certfile gateway/tls/broker.crt" in listener
    assert "keyfile gateway/tls/broker.key" in listener
    assert "tls_version tlsv1.2" in listener
    assert "allow_anonymous false" in conf
    assert "password_file gateway/mosquitto.passwd" in conf
    assert "acl_file gateway/mosquitto.acl" in conf


def test_local_tls_is_unverified_and_cloud_tls_is_verified(gateway):
    assert ("tls", {"cert_reqs": ssl.CERT_NONE}) in gateway.local.events
    assert ("tls_insecure", True) in gateway.local.events
    assert ("tls", {}) in gateway.cloud.events
    assert not any(event[0] == "tls_insecure" for event in gateway.cloud.events)


def test_legacy_coreiot_port_warns_without_changing_port(monkeypatch, caplog):
    monkeypatch.setenv("COREIOT_PORT", "1883")
    config = GatewayConfig.from_env()
    assert config.coreiot_port == 1883
    assert "COREIOT_PORT=1883" in caplog.text
    assert "TLS remains required" in caplog.text


def test_monitor_is_read_only_and_not_on_sys_topics():
    lines = _active_lines("mosquitto.acl")
    start = lines.index("user monitor")
    monitor = lines[start + 1:]
    assert monitor and all(line.startswith("topic read ") for line in monitor)
    assert not any(line.split(maxsplit=2)[2].lstrip("/").startswith("$SYS") for line in monitor)
