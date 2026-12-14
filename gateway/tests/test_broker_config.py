# Broker documentation regression: the shipped config stays authenticated and
# listener-explicit, and the ACL keeps the monitor login read-only and off $SYS.
from dataclasses import replace
from pathlib import Path

import pytest

from config import GatewayConfig
from main import GatewayService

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


def test_local_client_refuses_missing_lab_ca(config, tmp_path):
    missing = tmp_path / "missing.crt"
    with pytest.raises(FileNotFoundError):
        GatewayService(replace(config, local_mqtt_ca_file=str(missing), coreiot_gateway_token=""))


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
