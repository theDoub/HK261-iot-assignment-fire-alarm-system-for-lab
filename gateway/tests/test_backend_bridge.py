"""Backend bridge tests: deterministic fake HTTP transport, no network or real clock."""

import json
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from uuid import UUID

import pytest

import backend_bridge
from backend_bridge import BackendBridge

DEVICE = "11111111-1111-1111-1111-111111111111"


def uid(number: int) -> str:
    return f"00000000-0000-0000-0000-{number:012d}"


class Response:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._raw = b"" if body is None else json.dumps(body).encode()
        self.headers = Message()

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "Response":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class FakeBackend:
    """Records requests and replays a queue of replies; an unreachable backend raises URL errors."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, object]] = []
        self.replies: dict[tuple[str, str], list[object]] = {}
        self.down = False
        self.ids = 0

    def reply(self, method: str, path: str, *bodies: object) -> None:
        self.replies.setdefault((method, path), []).extend(bodies)

    def urlopen(self, request, timeout=None):
        method, path = request.get_method(), request.full_url.split("/api/", 1)[1]
        body = json.loads(request.data) if request.data else None
        self.requests.append((method, path, body))
        assert timeout == 2.0
        if self.down:
            raise urllib.error.URLError("connection refused")
        queued = self.replies.get((method, path))
        if queued:
            reply = queued.pop(0)
            if isinstance(reply, Exception):
                raise reply
            status, payload = reply
            if status >= 400:
                raise urllib.error.HTTPError(request.full_url, status, "error", Message(), None)
            return Response(status, payload)
        self.ids += 1
        return Response(201, {"id": uid(self.ids), "accessToken": "token"})

    def paths(self, method: str | None = None) -> list[str]:
        return [path for verb, path, _ in self.requests if method in (None, verb)]


@pytest.fixture
def backend(monkeypatch):
    fake = FakeBackend()
    monkeypatch.setattr(backend_bridge.urllib.request, "urlopen", fake.urlopen)
    return fake


@pytest.fixture
def now():
    return [1000.0]


@pytest.fixture
def mute_calls():
    return []


def make_bridge(backend, now, mute_calls):
    def snapshot():
        return {"alarmActive": False, "node1": {}, "node2": {}}

    def mute():
        mute_calls.append(now[0])
        return {"queued": True}

    return BackendBridge(
        "http://backend.local:8080", "ops@example.com", "secret", DEVICE,
        snapshot, mute, lambda: now[0], poll_interval=3.0, mute_window=3600.0,
    )


def suppression(started: datetime, *, identity: str = uid(90), ended: datetime | None = None,
                active: bool = True) -> dict[str, object]:
    return {
        "id": identity, "isActive": active, "startTime": started.isoformat(),
        "endTime": (ended or started + timedelta(hours=1)).isoformat(),
    }


def log_in(backend):
    backend.reply("POST", "auth/login", (200, {"accessToken": "token"}))


def test_from_env_is_off_by_default_and_needs_valid_settings(monkeypatch, caplog):
    monkeypatch.setenv("ENABLE_BACKEND_BRIDGE", "false")
    assert BackendBridge.from_env(dict, dict) is None

    monkeypatch.setenv("ENABLE_BACKEND_BRIDGE", "true")
    monkeypatch.delenv("BACKEND_URL", raising=False)
    assert BackendBridge.from_env(dict, dict) is None
    assert "stays disabled" in caplog.text

    base = {
        "BACKEND_URL": "http://backend.local:8080/api", "BACKEND_EMAIL": "ops@example.com",
        "BACKEND_PASSWORD": "secret", "BACKEND_DEVICE_ID": DEVICE,
    }
    for name, value in base.items():
        monkeypatch.setenv(name, value)
    bridge = BackendBridge.from_env(dict, dict)
    assert bridge is not None
    assert bridge._base_url == "http://backend.local:8080/api"
    assert bridge._timeout == 2.0 and bridge._poll_interval == 3.0

    # An unparsable timing value disables the bridge instead of breaking gateway startup.
    monkeypatch.setenv("BACKEND_TIMEOUT_SEC", "soon")
    assert BackendBridge.from_env(dict, dict) is None
    assert "not a valid number" in caplog.text
    monkeypatch.delenv("BACKEND_TIMEOUT_SEC")

    # A device id that is not a be/ UUID is rejected the same way.
    monkeypatch.setenv("BACKEND_DEVICE_ID", "device-1")
    assert BackendBridge.from_env(dict, dict) is None
    assert "not a UUID" in caplog.text


def test_alert_is_created_once_per_episode_and_resolved_once(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {
        "alarmActive": True,
        "node1": {"temperature": 41.5, "smoke": 620.0}, "node2": {"smoke": 1},
    }
    bridge._sync()
    bridge._sync()
    assert backend.paths("POST") == ["auth/login", f"devices/{DEVICE}/infos", f"devices/{DEVICE}/alerts"]
    info = backend.requests[1][2]
    assert info == {
        "temperature": 41.5, "smoke": 620.0, "gas": None, "flame": None, "sound": None, "light": None,
    }
    alert = backend.requests[2][2]
    assert alert == {"infoId": uid(1), "level": "HIGH", "title": "Fire alarm"}
    assert bridge._alert == (uid(2), False)

    bridge._snapshot = lambda: {"alarmActive": False}
    now[0] += 1.0
    bridge._sync()
    bridge._sync()
    assert backend.requests[-1] == ("PATCH", f"alerts/{uid(2)}/status", {"status": "RESOLVED"})
    assert backend.paths("PATCH") == [f"alerts/{uid(2)}/status"]
    assert bridge._alert is None


def test_alarm_clear_is_polled_within_one_second(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    bridge._sync()
    assert bridge._alert is not None

    bridge._snapshot = lambda: {"alarmActive": False}
    now[0] += 1.0
    bridge._sync()
    assert backend.paths("PATCH") == [f"alerts/{uid(2)}/status"]


def test_server_error_is_retried_on_the_network_cadence(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    backend.reply("POST", f"devices/{DEVICE}/infos", (500, None))
    bridge._sync()
    assert bridge._alert is None
    now[0] += 1.0
    bridge._sync()
    assert bridge._alert is None  # 3 s network retry, not the 1 s alarm poll
    now[0] += 2.0
    bridge._sync()
    assert bridge._alert is not None


@pytest.mark.parametrize("broken", ["info", "alert"])
def test_created_rows_must_carry_a_uuid(backend, now, mute_calls, caplog, broken):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    if broken == "info":
        backend.reply("POST", f"devices/{DEVICE}/infos", (201, {"id": "not-a-uuid"}))
    else:
        backend.reply("POST", f"devices/{DEVICE}/alerts", (201, {"id": "not-a-uuid"}))
    bridge._sync()
    assert bridge._alert is None
    assert "without a UUID id" in caplog.text
    assert f"alerts/{uid(2)}/status" not in backend.paths("PATCH")


def test_suppression_mutes_once_per_id_within_the_incident(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true", (200, []))
    bridge._sync()
    assert bridge._alert is not None

    started = datetime.now(timezone.utc)
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true",
                  (200, [suppression(started)]))
    now[0] += 3.0
    bridge._sync()
    now[0] += 1.0
    bridge._sync()
    assert mute_calls == [1003.0]
    assert backend.paths("GET").count(f"devices/{DEVICE}/suppressions?isActive=true") == 2


def test_expired_suppression_is_ignored_even_when_active(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    expired = datetime.now(timezone.utc) - timedelta(minutes=5)
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true",
                  (200, [suppression(expired, ended=expired + timedelta(minutes=1))]))
    bridge._sync()
    assert bridge._alert is not None
    assert mute_calls == []


def test_suppression_from_an_earlier_incident_is_ignored(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    old_start = datetime.now(timezone.utc) - timedelta(hours=1)
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true",
                  (200, [suppression(old_start, identity=uid(91))]))
    bridge._sync()
    assert bridge._alert is not None
    assert mute_calls == []


def test_suppression_window_bounds_an_unclosed_mute(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true", (200, []))
    bridge._sync()
    assert bridge._alert is not None

    # Started inside this incident, but the window has passed, so it must not mute now.
    bridge._mute_window = -60.0
    bridge._incident_start = datetime.now(timezone.utc) - timedelta(minutes=30)
    started = datetime.now(timezone.utc) - timedelta(minutes=10)
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true",
                  (200, [suppression(started, identity=uid(92))]))
    now[0] += 3.0
    bridge._sync()
    assert mute_calls == []


def test_stale_retry_deadline_does_not_pin_the_loop_to_zero(now, mute_calls):
    bridge = make_bridge(None, now, mute_calls)
    bridge._token = "token"
    bridge._next_alarm = 1005.0
    bridge._retries = {"alarm": 100.0}  # already elapsed and never retried again
    assert bridge._wait_seconds() == 5.0
    bridge._retries["alarm"] = 1001.0
    assert bridge._wait_seconds() == 1.0
    bridge._token = None
    assert bridge._wait_seconds() == 1.0
    bridge._retries = {"login": 100.0}
    assert bridge._wait_seconds() == 3.0


def test_transport_failure_is_contained_and_logged_once(backend, now, mute_calls, caplog):
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    backend.down = True
    bridge._sync()
    bridge._sync()
    assert bridge._alert is None
    assert caplog.text.count("unreachable") == 1

    backend.down = False
    log_in(backend)
    now[0] += 3.0
    bridge._sync()
    assert bridge._alert is not None
    assert "reachable again" in caplog.text


def test_expired_session_is_reestablished(backend, now, mute_calls):
    log_in(backend)
    bridge = make_bridge(backend, now, mute_calls)
    bridge._snapshot = lambda: {"alarmActive": True}
    backend.reply("GET", f"devices/{DEVICE}/suppressions?isActive=true",
                  (401, None), (200, []))
    backend.reply("POST", "auth/login", (200, {"accessToken": "token"}))
    bridge._sync()
    assert bridge._token is None
    bridge._sync()
    assert backend.paths("POST").count("auth/login") == 2
    assert bridge._token == "token"


def test_rejected_credentials_back_off(backend, now, mute_calls, caplog):
    bridge = make_bridge(backend, now, mute_calls)
    backend.reply("POST", "auth/login", (401, None))
    bridge._sync()
    bridge._sync()
    assert backend.paths("POST") == ["auth/login"]
    assert "rejected BACKEND_EMAIL" in caplog.text
    now[0] += 30.0
    bridge._sync()
    assert backend.paths("POST") == ["auth/login", "auth/login"]


@pytest.mark.parametrize("value, expected", [
    ("2026-12-13T10:00:00+07:00", True),
    ("2026-12-13T10:00:00+0700", True),
    ("not a timestamp", False),
])
def test_java_timestamp_forms(value, expected):
    assert (backend_bridge._parse_ts(value) is not None) is expected


@pytest.mark.parametrize("value, expected", [
    (DEVICE, True), ("not-a-uuid", False), (None, False), (123, False),
])
def test_uuid_validation(value, expected):
    assert (backend_bridge._uuid(value) is not None) is expected
    if expected:
        assert backend_bridge._uuid(value) == str(UUID(value))
