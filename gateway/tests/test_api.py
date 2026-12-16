"""T10 HTTP API tests with mock MQTT transport."""

import json
from dataclasses import replace

from fastapi.testclient import TestClient

import desired_state
from api import create_app
from config import TOPIC_NODE1_LWT, TOPIC_NODE1_STATE, TOPIC_NODE2_STATE
from conftest import Harness
from pairing import PREFIX, Pairing, journal, status


def _http(gateway, pairing=None):
    service = gateway.service
    return TestClient(create_app(service.state, service.config, service.mute, service.unmute,
                                 service.dismiss, pairing or service.pairing))


def _hello(i, generation=0, **changes):
    return dict({"v": 1, "mac": f"02000000000{i}", "generation": generation,
                 "nonce": str(i) * 32}, **changes)


def _send(pairing, i, body):
    op = "ack" if "state" in body else "hello"
    return {topic: json.loads(data) for topic, data in
            pairing.receive(f"{PREFIX}node{i}/{op}", json.dumps(body).encode())}


def _pairing_http(tmp_path, config, token="fixture-token"):
    pairing = Pairing(tmp_path / "private")
    gateway = Harness(replace(config, api_token=token))
    return gateway, pairing, TestClient(
        create_app(gateway.service.state, gateway.service.config, gateway.service.mute,
                   gateway.service.unmute, gateway.service.dismiss, pairing))


def test_health_tracks_local_mqtt_connection(gateway):
    with _http(gateway) as http:
        assert http.get("/api/health").json()["localMqttConnected"] is True
        gateway.local.disconnect()
        assert http.get("/api/health").json()["localMqttConnected"] is False
        gateway.local.connect_ok()
        assert http.get("/api/health").json()["localMqttConnected"] is True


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


def test_pairing_requires_configured_token(tmp_path, config, fake_mqtt):
    for token in ("", "   "):
        gateway, pairing, http = _pairing_http(tmp_path, config, token=token)
        with http:
            for method, path, body in (
                ("get", "/api/pairing", None),
                ("post", "/api/pairing/approve", {"revision": "x", "verified": True, "channel": 6}),
            ):
                result = getattr(http, method)(path, **({"json": body} if body else {}))
                assert result.status_code == 403
                assert result.headers["cache-control"] == "no-store"
        assert not pairing.root.exists()


def test_pairing_rejects_missing_or_wrong_token(tmp_path, config, fake_mqtt):
    gateway, pairing, http = _pairing_http(tmp_path, config)
    with http:
        for headers in ({}, {"X-Gateway-Token": "wrong"}):
            assert http.get("/api/pairing", headers=headers).status_code == 401
            result = http.post("/api/pairing/confirm", json={"revision": "x", "verified": True}, headers=headers)
            assert result.status_code == 401
            assert result.headers["cache-control"] == "no-store"
        assert not pairing.root.exists()
        ok = http.get("/api/pairing", headers={"X-Gateway-Token": "fixture-token"})
        assert ok.status_code == 200
        assert ok.headers["cache-control"] == "no-store"


def test_pairing_rejects_invalid_requests(tmp_path, config, fake_mqtt):
    gateway, pairing, http = _pairing_http(tmp_path, config)
    headers = {"X-Gateway-Token": "fixture-token"}
    with http:
        assert http.post("/api/pairing/nope", json={}, headers=headers).status_code == 404
        assert http.post("/api/pairing/approve", content="{}", headers={
            "X-Gateway-Token": "fixture-token", "Content-Type": "text/plain",
        }).status_code == 415
        bad_bodies = [
            (b"{", "approve"),
            (json.dumps([1]).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True, "channel": True}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True, "channel": 6.0}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True, "channel": 0}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True, "channel": 14}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": 1, "channel": 6}).encode(), "approve"),
            (json.dumps({"revision": 1, "verified": True, "channel": 6}).encode(), "approve"),
            (json.dumps({"revision": " ", "verified": True, "channel": 6}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True, "channel": 6, "extra": 1}).encode(), "approve"),
            (json.dumps({"revision": "x", "verified": True, "channel": 6}).encode(), "confirm"),
            (json.dumps({"revision": "x", "verified": False}).encode(), "confirm"),
        ]
        for payload, action in bad_bodies:
            result = http.post(f"/api/pairing/{action}", content=payload,
                               headers={**headers, "Content-Type": "application/json"})
            assert result.status_code == 422, (payload, action, result.text)
            assert isinstance(result.json()["detail"], str)
            assert result.headers["cache-control"] == "no-store"
    assert not pairing.root.exists()


def test_pairing_redacts_status_and_revision_is_stable_across_ages(tmp_path, config, fake_mqtt):
    gateway, pairing, http = _pairing_http(tmp_path, config)
    headers = {"X-Gateway-Token": "fixture-token"}
    _send(pairing, 1, _hello(1))
    _send(pairing, 2, _hello(2))
    with http:
        first = http.get("/api/pairing", headers=headers)
        assert first.status_code == 200
        data = first.json()
        assert set(data) == {"seen", "approved", "revision"}
        assert data["approved"] is None
        assert set(data["seen"]) == {"node1", "node2"}
        for role, entry in data["seen"].items():
            assert set(entry) == {"mac", "generation", "ageSec", "fresh"}
            assert entry["fresh"] is True and entry["ageSec"] >= 0
        assert str(1) * 32 not in first.text and str(2) * 32 not in first.text
        with journal(pairing.root) as journal_data:
            journal_data["seen"]["node1"]["time"] -= 1
        second = http.get("/api/pairing", headers=headers).json()
        assert second["revision"] == data["revision"]
        assert second["seen"]["node1"]["ageSec"] > data["seen"]["node1"]["ageSec"]
        with journal(pairing.root) as journal_data:
            journal_data["seen"]["node1"]["time"] -= 100
        aged = http.get("/api/pairing", headers=headers).json()
        assert aged["seen"]["node1"]["fresh"] is False and aged["seen"]["node1"]["ageSec"] > 90
        assert aged["revision"] == data["revision"]


def test_pairing_stale_review_and_full_flow(tmp_path, config, fake_mqtt):
    gateway, pairing, http = _pairing_http(tmp_path, config)
    headers = {"X-Gateway-Token": "fixture-token"}
    _send(pairing, 1, _hello(1))
    _send(pairing, 2, _hello(2))
    with http:
        initial = http.get("/api/pairing", headers=headers).json()
        approve = http.post("/api/pairing/approve", headers=headers, json={
            "revision": initial["revision"], "verified": True, "channel": 6,
        })
        assert approve.status_code == 200
        approved = approve.json()
        assert approved["approved"]["generation"] == 1
        assert approved["approved"]["channel"] == 6
        assert approved["approved"]["states"] == {"node1": "pending", "node2": "pending"}
        assert approved["approved"]["confirmed"] is False
        assert approved["revision"] != initial["revision"]
        assert all(secret not in approve.text for secret in ("pmk", "lmk", "nonce", str(1) * 32, str(2) * 32))

        stale = http.post("/api/pairing/rotate", headers=headers, json={
            "revision": initial["revision"], "verified": True, "channel": 7,
        })
        assert stale.status_code == 409 and isinstance(stale.json()["detail"], str)
        assert http.get("/api/pairing", headers=headers).json()["approved"]["generation"] == 1

        a = _send(pairing, 1, _hello(1))[f"{PREFIX}node1/config"]
        b = _send(pairing, 2, _hello(2))[f"{PREFIX}node2/config"]
        stage = {"v": 1, "generation": 1, "state": "staged"}
        _send(pairing, 1, dict(stage, nonce=a["nonce"]))
        assert set(_send(pairing, 2, dict(stage, nonce=b["nonce"]))) == {
            f"{PREFIX}node1/config", f"{PREFIX}node2/config"}
        _send(pairing, 1, dict(stage, state="active", nonce=a["nonce"]))
        _send(pairing, 2, dict(stage, state="active", nonce=b["nonce"]))
        _send(pairing, 1, _hello(1, 1, nonce="a" * 32))
        _send(pairing, 2, _hello(2, 1, nonce="b" * 32))
        active = http.get("/api/pairing", headers=headers).json()
        assert active["approved"]["states"] == {"node1": "active", "node2": "active"}
        assert active["approved"]["confirmed"] is False

        stale = http.post("/api/pairing/confirm", headers=headers, json={
            "revision": approved["revision"], "verified": True,
        })
        assert stale.status_code == 409 and isinstance(stale.json()["detail"], str)
        assert http.get("/api/pairing", headers=headers).json()["approved"]["confirmed"] is False

        confirm = http.post("/api/pairing/confirm", headers=headers, json={
            "revision": active["revision"], "verified": True,
        })
        assert confirm.status_code == 200
        confirmed = confirm.json()
        assert confirmed["approved"]["confirmed"] is True
        assert confirm.headers["cache-control"] == "no-store"
        assert all(word not in confirm.text for word in ("pmk", "lmk"))

        rotate = http.post("/api/pairing/rotate", headers=headers, json={
            "revision": confirmed["revision"], "verified": True, "channel": 13,
        })
        assert rotate.status_code == 200
        rotated = rotate.json()
        assert rotated["approved"]["generation"] == 2
        assert rotated["approved"]["channel"] == 13
        assert rotated["approved"]["states"] == {"node1": "pending", "node2": "pending"}
        assert rotated["approved"]["confirmed"] is False
        precondition = http.post("/api/pairing/confirm", headers=headers, json={
            "revision": rotated["revision"], "verified": True,
        })
        assert precondition.status_code == 409 and isinstance(precondition.json()["detail"], str)
        with journal(pairing.root) as journal_data:
            assert status(journal_data)["approved"]["generation"] == 2


def test_pairing_root_path_prefix_requires_auth(tmp_path, config, fake_mqtt):
    gateway, pairing, http = _pairing_http(tmp_path, config)
    prefixed = TestClient(http.app, root_path="/prefix")
    with prefixed:
        for headers in ({}, {"X-Gateway-Token": "wrong"}):
            assert prefixed.get("/prefix/api/pairing", headers=headers).status_code == 401
            result = prefixed.post("/prefix/api/pairing/confirm", headers=headers,
                                   json={"revision": "x", "verified": True})
            assert result.status_code == 401
            assert result.headers["cache-control"] == "no-store"
        assert not pairing.root.exists()
        ok = prefixed.get("/prefix/api/pairing", headers={"X-Gateway-Token": "fixture-token"})
        assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"


def test_pairing_storage_errors_are_opaque(tmp_path, config, fake_mqtt):
    gateway, pairing, http = _pairing_http(tmp_path, config)
    headers = {"X-Gateway-Token": "fixture-token"}
    pairing.root.mkdir()
    pairing.root.chmod(0o755)
    with http:
        for result in (
            http.get("/api/pairing", headers=headers),
            http.post("/api/pairing/approve", headers=headers,
                      json={"revision": "x", "verified": True, "channel": 6}),
        ):
            assert result.status_code == 500
            assert result.json() == {"detail": "Pairing journal unavailable"}
            assert str(pairing.root) not in result.text
            assert result.headers["cache-control"] == "no-store"


def test_token_is_enforced_and_local_mute_supersedes_cloud_rpc(fake_mqtt, config):
    gateway = Harness(replace(config, api_token="fixture-token"))
    gateway.alarm(1)
    with _http(gateway) as http:
        assert http.post("/api/mute", json={}).status_code == 401
        assert http.post("/api/unmute", json={}).status_code == 401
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
    assert json.loads(config.state_file.read_text()) == {"alarm": [True, True], "muted": True, "revision": 0, "dismissedRevision": 0}


def test_unmute_preserves_alarm_and_rejects_stale_or_inactive_reports(gateway):
    with _http(gateway) as http:
        gateway.node2()
        assert http.post("/api/unmute", json={}).status_code == 409
        gateway.alarm(1)
        gateway.node2(True, True)
        http.post("/api/mute", json={})
        gateway.node2(False, True, muted=True)
        gateway.now = 60
        assert http.post("/api/unmute", json={}).status_code == 409
        gateway.node2(False, True, muted=True)
        assert http.post("/api/unmute", json={}).json()["queued"]
        assert gateway.commands[-1]["params"] == {"buzzerStatus": True, "ledStatus": True, "muted": False}
        assert gateway.service.state.desired_outputs() == (True, True, False)
        gateway.node2(True, True)
        assert http.post("/api/unmute", json={}).status_code == 409


def test_unmute_local_alarm_does_not_latch_cloud_outputs(gateway):
    gateway.node2(False, True, muted=True, status="LOCAL_ALARM")
    with _http(gateway) as http:
        assert http.post("/api/unmute", json={}).json()["queued"]
        assert gateway.commands[-1]["method"] == "setAlarm"
        assert gateway.commands[-1]["params"] == {"buzzerStatus": False, "ledStatus": False, "muted": False}
        gateway.node2()
        assert not http.get("/api/state").json()["alarmActive"]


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


def test_addresses_follow_live_reports_without_refreshing_sensor_data(gateway):
    gateway.sensor(2189)
    gateway.presence(True)
    actuator = dict(buzzerStatus=True, ledStatus=True, fireStatus="FIRE_ALARM", muted=False, gatewayOnline=True)
    with _http(gateway) as http:
        def addresses():
            state = http.get("/api/state").json()
            ips = [state[node]["ip"] for node in ("node1", "node2")]
            assert [device["ip"] for device in http.get("/api/devices").json()] == ips
            return ips

        for suffix in (1, 2):
            gateway.now = suffix
            expected = [f"192.168.1.1{suffix}", f"192.168.1.2{suffix}"]
            gateway.local.receive(TOPIC_NODE1_STATE, {"IPAddress": expected[0]})
            gateway.local.receive(TOPIC_NODE2_STATE, dict(actuator, ip=expected[1]))
            assert addresses() == expected
            assert http.get("/api/state").json()["node1"]["lastSeenAgoSec"] == suffix
            gateway.local.receive(TOPIC_NODE1_LWT, b"Offline")
            gateway.presence(False)
            assert addresses() == [None, None]
            gateway.local.receive(TOPIC_NODE1_LWT, b"Online")
            gateway.presence(True)
            assert addresses() == [None, None]
        gateway.local.receive(TOPIC_NODE1_STATE, {"IPAddress": expected[0]})
        gateway.local.receive(TOPIC_NODE2_STATE, dict(actuator, ip=expected[1]))
        gateway.now = 60
        gateway.sensor()
        assert addresses() == [None, None]
        for invalid in (None, 42, "0.0.0.0", "not-an-ip", "127.0.0.1", "224.0.0.1"):
            gateway.local.receive(TOPIC_NODE1_STATE, {"IPAddress": invalid})
            gateway.local.receive(TOPIC_NODE2_STATE, dict(actuator, ip=invalid))
            assert addresses() == [None, None]
            assert http.get("/api/state").json()["node2"]["buzzerStatus"]


def test_state_reports_cloud_detection_ready_or_null_for_legacy_boards(gateway):
    board = dict(buzzerStatus=False, ledStatus=False, fireStatus="NORMAL", muted=False, gatewayOnline=True)
    with _http(gateway) as http:
        assert http.get("/api/state").json()["node2"]["cloudDetectionReady"] is None
        gateway.node2()
        assert http.get("/api/state").json()["node2"]["cloudDetectionReady"] is None
        for value in (False, True):
            gateway.local.receive(TOPIC_NODE2_STATE, dict(board, cloudDetectionReady=value))
            assert http.get("/api/state").json()["node2"]["cloudDetectionReady"] is value


def test_devices_lists_child_names_and_last_seen(gateway, config):
    gateway.sensor(temp=None)
    gateway.now = 1.5
    gateway.node2()
    gateway.presence(False)
    gateway.now = 3.2
    with _http(gateway) as http:
        assert http.get("/api/devices").json() == [
            {"name": config.sensor_device_name, "role": "sensor", "online": True, "ip": None, "lastSeenAgoSec": 3.2},
            {"name": config.actuator_device_name, "role": "actuator", "online": False, "ip": None, "lastSeenAgoSec": 1.7},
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


def test_http_dismiss_and_acknowledgement(gateway):
    gateway.rpc(1, "setAlarm", {"buzzerStatus": True, "ledStatus": True, "revision": 100})
    gateway.node2(True, True)
    gateway.ack(gateway.commands[-1])
    with _http(gateway) as http:
        assert http.post("/api/ack", json={}).json()["acknowledged"] is True
        assert http.post("/api/dismiss", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415
        result = http.post("/api/dismiss", json={})
        assert result.json() == {"queued": True, "cmdId": gateway.commands[-1]["id"],
                                 "method": "dismissAlarm", "params": {}}
        assert http.get("/api/state").json()["acknowledged"] is True
        gateway.node2(dismissed=True)
        assert http.get("/api/state").json()["acknowledged"] is False
        gateway.ack(gateway.commands[-1])
        gateway.rpc(2, "setAlarm", {"buzzerStatus": True, "ledStatus": True, "revision": 101})
        assert http.get("/api/state").json()["acknowledged"] is False
    assert gateway.sensor_records[-1] == {"dismissedRevision": 100}
    assert gateway.sensor_timestamps[-1] is None


def test_dismiss_requires_configured_token(fake_mqtt, config):
    gateway = Harness(replace(config, api_token="fixture-token"))
    with _http(gateway) as http:
        assert http.post("/api/dismiss", json={}, headers={"X-Gateway-Token": "wrong"}).status_code == 401
