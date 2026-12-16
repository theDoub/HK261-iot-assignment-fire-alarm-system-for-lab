"""T10 HTTP API tests with mock MQTT transport."""

import json
from dataclasses import replace

from fastapi.testclient import TestClient

import desired_state
from api import create_app
from conftest import Harness


def _http(gateway):
    service = gateway.service
    return TestClient(create_app(service.state, service.config, service.mute))


def test_post_requires_json_before_dispatch(gateway):
    with _http(gateway) as http:
        result = http.post("/api/mute", content="{}", headers={
            "Origin": "https://elsewhere.example", "Content-Type": "text/plain",
        })
        assert result.status_code == 415
        assert "access-control-allow-origin" not in result.headers
        assert http.post("/api/ack").status_code == 415
        assert http.post("/api/mute", content=b"{", headers={"Content-Type": "application/json"}).status_code == 422
        assert gateway.commands == []


def test_token_is_enforced_and_local_mute_supersedes_cloud_rpc(fake_mqtt, config):
    gateway = Harness(replace(config, api_token="fixture-token"))
    gateway.alarm(1)
    with _http(gateway) as http:
        assert http.post("/api/mute", json={}).status_code == 401
        assert http.post("/api/ack", json={}, headers={"X-Gateway-Token": "bad"}).status_code == 401
        assert http.get("/api/state").status_code == 200
        assert len(gateway.commands) == 1
        result = http.post("/api/mute", content="{}", headers={
            "Content-Type": "application/json; charset=utf-8", "X-Gateway-Token": "fixture-token",
        })
        assert result.status_code == 200
        assert result.json()["queued"] is True
        assert len(gateway.commands) == 2
        assert gateway.commands[-1] == {"id": result.json()["cmdId"], "method": "setBuzzer", "params": False}
        assert gateway.replies == {1: {"success": False, "error": "Superseded by a newer command"}}
    assert json.loads(config.state_file.read_text()) == {"alarm": [True, True], "muted": True, "revision": 0}


def test_mute_succeeds_in_memory_when_state_file_cannot_be_written(gateway, monkeypatch, caplog):
    gateway.alarm(1)

    def fail(*args, **kwargs):
        raise OSError("simulated state write failure")

    monkeypatch.setattr(desired_state, "NamedTemporaryFile", fail)
    with _http(gateway) as http:
        result = http.post("/api/mute", json={})
        assert result.status_code == 200
        assert result.json()["queued"] is True
    assert gateway.service.state.desired_outputs() == (False, True, True)
    assert "Could not persist gateway state" in caplog.text


def test_alarm_endpoint_is_removed(gateway):
    with _http(gateway) as http:
        assert http.post("/api/alarm", json={"buzzerStatus": False, "ledStatus": False}).status_code == 404
    assert gateway.commands == []


def test_devices_lists_child_names_and_last_seen(gateway, config):
    gateway.sensor(temp=None)
    gateway.now = 1.5
    gateway.node2()
    gateway.presence(False)
    gateway.now = 3.2
    with _http(gateway) as http:
        assert http.get("/api/devices").json() == [
            {"name": config.sensor_device_name, "role": "sensor", "online": True, "lastSeenAgoSec": 3.2},
            {"name": config.actuator_device_name, "role": "actuator", "online": False, "lastSeenAgoSec": 1.7},
        ]


def test_ack_records_episode_without_command_and_clears_when_both_sources_end(gateway):
    with _http(gateway) as http:
        assert http.post("/api/ack", json={}).json() == {"acknowledged": False, "ackAgoSec": None}
        gateway.alarm(1)
        assert http.post("/api/ack", json={}).json() == {"acknowledged": True, "ackAgoSec": 0.0}
        assert len(gateway.commands) == 1
        gateway.now = 2
        gateway.node2(status="LOCAL_ALARM", buzzer=True, led=True)
        gateway.alarm(2, active=False)
        state = http.get("/api/state").json()
        assert (state["acknowledged"], state["ackAgoSec"]) == (True, 2.0)
        assert http.post("/api/ack", json={}).json() == {"acknowledged": True, "ackAgoSec": 2.0}
        assert len(gateway.commands) == 2
        gateway.node2()
        state = http.get("/api/state").json()
        assert (state["acknowledged"], state["ackAgoSec"]) == (False, None)
        gateway.node2(status="LOCAL_ALARM", buzzer=True, led=True)
        assert http.post("/api/ack", json={}).json() == {"acknowledged": True, "ackAgoSec": 0.0}
        assert len(gateway.commands) == 2


def test_cors_allows_dev_origin_not_foreign_origin(gateway):
    with _http(gateway) as http:
        foreign = http.get("/api/state", headers={"Origin": "https://elsewhere.example"})
        assert "access-control-allow-origin" not in foreign.headers
        local = http.options("/api/mute", headers={
            "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, X-Gateway-Token",
        })
        assert local.status_code == 200
        assert local.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert set(local.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST"}
        assert "access-control-allow-credentials" not in local.headers

def test_state_keeps_smoke_on_node1_and_drops_unavailable_readings(gateway):
    with _http(gateway) as http:
        gateway.sensor(420)
        gateway.node2()
        state = http.get("/api/state").json()
        assert state["node1"]["smoke"] == 420
        assert state["node1"]["smokeFault"] is None
        assert {"smoke", "rawSmoke", "sampleId"}.isdisjoint(state["node2"])
        gateway.sensor("saturated", temp=None)
        sensor = http.get("/api/state").json()["node1"]
        assert sensor["smokeFault"] == "saturated"
        assert sensor["smoke"] is sensor["temperature"] is sensor["humidity"] is None
