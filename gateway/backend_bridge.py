"""Optional non-blocking REST bridge from the gateway to the Spring Boot `be/` app (N05).

Every call comes from the bridge's own thread with a bounded timeout and every failure is logged,
so a dead or slow backend never reaches the core MQTT pipeline.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from uuid import UUID

from config import _parse_bool

logger = logging.getLogger("gateway.backend_bridge")

DEFAULT_TIMEOUT_SEC = 2.0
DEFAULT_POLL_SEC = 3.0
DEFAULT_MUTE_WINDOW_SEC = 3600.0
# Alarm state is checked this often so a start or clear reaches be/ well inside five seconds.
ALARM_POLL_SEC = 1.0
# Rejected credentials are retried at this interval instead of every cycle.
LOGIN_RETRY_SEC = 30.0
# A call be/ refused (a rejected body, a suppressed device) is retried at this interval.
REJECTED_RETRY_SEC = 60.0
# An unreachable backend is reported once per outage recovery.
API_PREFIX = "/api"
MUTE_NOTE = "Buzzer silenced through the gateway"


def _uuid(value: Any) -> str | None:
    """be/ identifies every row by a UUID string; anything else is an unusable response."""
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value))
    except (ValueError, AttributeError):
        return None


def _mute_sent(result: Any) -> bool:
    """The gateway reports queued=False when the command could not reach Node 2."""
    return not (isinstance(result, dict) and result.get("queued") is False)


def _decode(raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw[:300].decode("utf-8", "replace")


def _number(value: Any) -> float | None:
    """be/ Info stores each channel as a plain Double; smoke stays in raw sensor mV."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _sensor_info(snapshot: dict[str, Any]) -> dict[str, float | None]:
    node1 = snapshot.get("node1") or {}
    node2 = snapshot.get("node2") or {}
    return {
        "temperature": _number(node1.get("temperature")),
        "smoke": _number(node2.get("smoke")),
        "gas": None, "flame": None, "sound": None, "light": None,
    }


def _parse_ts(value: Any) -> datetime | None:
    """Parse a Java OffsetDateTime; 3.11 needs the colon in a +0700 offset."""
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        if not isinstance(value, str) or len(value) < 5 or value[-5] not in "+-":
            return None
        try:
            parsed = datetime.fromisoformat(f"{value[:-2]}:{value[-2:]}")
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _newest_suppression(listed: list[Any], since: datetime, window: float) -> str | None:
    """Newest ACTIVE suppression created during this incident and still inside the mute window."""
    now = datetime.now(timezone.utc)
    newest: tuple[datetime, str] | None = None
    for item in listed:
        if not isinstance(item, dict) or item.get("isActive") is not True:
            continue
        start = _parse_ts(item.get("startTime"))
        end = _parse_ts(item.get("endTime"))
        if start is None or end is None or end <= now:
            # be/ can leave isActive true on an expired row; an expired mute must not silence now.
            continue
        # A suppression from before this alarm episode belongs to an older incident; honouring it
        # would let a stale Mobile App mute silence a new alarm.
        if start < since or start > now:
            continue
        if newest is None or start > newest[0]:
            newest = (start, str(item.get("id")))
    # be/ keeps a suppression active until it is deactivated, so a mute left open for too long is
    # ignored rather than silencing every later alarm.
    if newest is None or now > newest[0] + timedelta(seconds=window):
        return None
    return newest[1]


def _env_float(name: str, default: float, *, minimum: float) -> float | None:
    """Read a bounded float setting; None means a configured value is invalid."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value >= minimum else None


class BackendBridge:
    """Login, alert lifecycle and mute suppression polling for one backend account."""

    def __init__(
        self,
        base_url: str,
        email: str,
        password: str,
        device_id: str,
        snapshot: Callable[[], dict[str, Any]],
        mute: Callable[[], object],
        clock: Callable[[], float],
        *,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        poll_interval: float = DEFAULT_POLL_SEC,
        mute_window: float = DEFAULT_MUTE_WINDOW_SEC,
    ) -> None:
        base = base_url.rstrip("/")
        self._base_url = base if base.endswith(API_PREFIX) else base + API_PREFIX
        self._email = email
        self._password = password
        self._device_id = device_id
        self._snapshot = snapshot
        self._mute = mute
        self._clock = clock
        self._timeout = timeout
        self._poll_interval = poll_interval
        self._mute_window = mute_window
        self._token: str | None = None
        # Everything below is owned by the worker thread once start() runs.
        # The current backend alert for the alarm episode: (id, captured the alarm's mute).
        self._alert: tuple[str, bool] | None = None
        self._incident_start: datetime | None = None
        self._retries: dict[str, float] = {}
        self._next_alarm = 0.0
        self._next_poll: dict[str, float] = {}
        self._suppression: dict[str, str | None] = {}
        self._muted: set[tuple[str, str]] = set()
        self._unreachable = False
        self._stop_event = threading.Event()
        self._worker = threading.Thread(target=self._run, name="backend-bridge", daemon=True)

    @classmethod
    def from_env(
        cls, snapshot: Callable[[], dict[str, Any]], mute: Callable[[], object],
    ) -> "BackendBridge | None":
        """Build the bridge from ENABLE_BACKEND_BRIDGE and its settings; None when not configured."""
        if not _parse_bool(os.getenv("ENABLE_BACKEND_BRIDGE")):
            return None
        base_url = os.getenv("BACKEND_URL", "").strip()
        email = os.getenv("BACKEND_EMAIL", "").strip()
        password = os.getenv("BACKEND_PASSWORD", "")
        device_id = _uuid(os.getenv("BACKEND_DEVICE_ID", "").strip())
        if not all((base_url, email, password, device_id)):
            logger.error("ENABLE_BACKEND_BRIDGE is set but BACKEND_URL, BACKEND_EMAIL, BACKEND_PASSWORD "
                         "or BACKEND_DEVICE_ID is missing or not a UUID; the backend bridge stays disabled")
            return None
        timeout = _env_float("BACKEND_TIMEOUT_SEC", DEFAULT_TIMEOUT_SEC, minimum=0.1)
        poll_interval = _env_float("BACKEND_POLL_SEC", DEFAULT_POLL_SEC, minimum=0.1)
        mute_window = _env_float("BACKEND_MUTE_WINDOW_SEC", DEFAULT_MUTE_WINDOW_SEC, minimum=0.0)
        if timeout is None or poll_interval is None or mute_window is None:
            logger.error("ENABLE_BACKEND_BRIDGE is set but a backend timing value is not a valid number; "
                         "the backend bridge stays disabled")
            return None
        return cls(
            base_url, email, password, device_id, snapshot, mute, time.monotonic,
            timeout=timeout, poll_interval=poll_interval, mute_window=mute_window,
        )

    def start(self) -> None:
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._worker.is_alive():
            self._worker.join(timeout=self._timeout * 3)

    # --- worker ---------------------------------------------------------------------------

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._sync()
            except Exception:
                logger.exception("Backend bridge cycle failed")
            self._stop_event.wait(self._wait_seconds())

    def _future_retries(self, now: float) -> list[float]:
        """Deadlines still ahead; a stale past entry must not pin the loop to a zero wait."""
        return [deadline for deadline in self._retries.values() if deadline > now]

    def _wait_seconds(self) -> float:
        now = self._clock()
        if self._token is None:
            # Nothing can be sent before the next login attempt.
            deadlines = self._future_retries(now) or [now + self._poll_interval]
            return max(0.0, min(deadlines) - now)
        deadlines = [self._next_alarm]
        if self._alert is not None:
            deadlines.append(self._next_poll.get(self._device_id, 0.0))
        deadlines.extend(self._future_retries(now))
        return max(0.0, min(deadlines) - now)

    def _sync(self) -> None:
        if self._token is None and (self._expired("login") or not self._login()):
            return
        now = self._clock()
        if now >= self._next_alarm:
            self._next_alarm = now + ALARM_POLL_SEC
            self._sync_alarm(self._snapshot())
        self._sync_suppressions()

    # --- alarm lifecycle --------------------------------------------------------------------

    def _sync_alarm(self, snapshot: dict[str, Any]) -> None:
        """Create the alert once per alarm episode and resolve it once when the alarm ends."""
        active = snapshot.get("alarmActive") is True
        if self._alert is not None and active:
            return
        if active:
            started = datetime.now(timezone.utc)
            alert = self._create_alert("alarm", _sensor_info(snapshot), "Fire alarm")
            if alert is not None:
                self._alert = (alert, False)
                self._incident_start = started
                logger.info("Backend %s alert %s created", self._base_url, alert)
        elif self._alert is not None:
            self._clear()

    def _clear(self) -> None:
        alert, muted = self._alert
        payload: dict[str, Any] = {"status": "RESOLVED"}
        if muted:
            payload["note"] = MUTE_NOTE
        if self._call("clear", self._patch, f"alerts/{alert}/status", payload) is None:
            return
        self._alert = None
        self._incident_start = None
        logger.info("Backend %s alert %s resolved", self._base_url, alert)

    def _reject(self, key: str, reason: str) -> None:
        self._retries[key] = self._clock() + REJECTED_RETRY_SEC
        logger.warning("Backend %s returned %s", self._base_url, reason)

    def _create_alert(self, key: str, info: dict[str, Any], title: str) -> str | None:
        """POST the Info row, then its alert for the configured device."""
        created = self._call(key, self._post, f"devices/{self._device_id}/infos", info)
        if created is None:
            return None
        info_id = _uuid(created.get("id")) if isinstance(created, dict) else None
        if info_id is None:
            self._reject(key, "an Info row without a UUID id")
            return None
        alert = self._call(key, self._post, f"devices/{self._device_id}/alerts", {
            "infoId": info_id, "level": "HIGH", "title": title,
        })
        if alert is None:
            return None
        alert_id = _uuid(alert.get("id")) if isinstance(alert, dict) else None
        if alert_id is None:
            self._reject(key, "an alert without a UUID id")
            return None
        return alert_id

    # --- mute suppressions ---------------------------------------------------------------

    def _sync_suppressions(self) -> None:
        """Forward a Mobile App mute from this incident to Node 2 once per suppression id."""
        device = self._device_id
        if self._alert is None or self._incident_start is None:
            return
        if self._clock() < self._next_poll.get(device, 0.0):
            return
        self._next_poll[device] = self._clock() + self._poll_interval
        listed = self._call(f"suppressions:{device}", self._get,
                            f"devices/{device}/suppressions?isActive=true")
        if not isinstance(listed, list):
            return
        newest = _newest_suppression(listed, self._incident_start, self._mute_window)
        self._suppression[device] = newest
        if newest is None or (device, newest) in self._muted:
            return
        if _mute_sent(self._mute()):
            self._muted.add((device, newest))
            logger.info("Backend %s suppression %s muted the buzzer", self._base_url, newest)
            if self._alert is not None and not self._alert[1]:
                self._alert = (self._alert[0], True)

    def _expired(self, key: str) -> bool:
        return self._retries.get(key, 0.0) > self._clock()

    # --- HTTP -----------------------------------------------------------------------------

    def _call(self, key: str, method: Callable[..., tuple[int, Any]], path: str,
              payload: dict[str, Any] | None = None) -> Any:
        """Run one bounded call; None means it was refused or unreachable, so retry later."""
        if self._expired(key):
            return None
        status, body = method(path, payload)
        if status == 0:
            self._report_unreachable()
            self._retries[key] = self._clock() + self._poll_interval
            return None
        self._reachable()
        if status == 401:
            self._token = None
            return None
        if status >= 500:
            self._report_unreachable()  # server-side failure: retry at the network cadence
            self._retries[key] = self._clock() + self._poll_interval
            return None
        if status >= 300:
            self._retries[key] = self._clock() + REJECTED_RETRY_SEC
            logger.warning("Backend %s rejected %s (HTTP %s): %s", self._base_url, path, status, body)
            return None
        self._retries.pop(key, None)
        return body

    def _get(self, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
        return self._send("GET", path)

    def _post(self, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
        return self._send("POST", path, payload)

    def _patch(self, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
        return self._send("PATCH", path, payload)

    def _send(self, method: str, path: str, payload: dict[str, Any] | None = None,
              *, auth: bool = True) -> tuple[int, Any]:
        data = None if payload is None else json.dumps(payload).encode()
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        request = urllib.request.Request(f"{self._base_url}/{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return response.status, _decode(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, _decode(exc.read())
        except (urllib.error.URLError, OSError, TimeoutError):
            return 0, None

    def _login(self) -> bool:
        status, body = self._send("POST", "auth/login", {"email": self._email, "password": self._password},
                                  auth=False)
        token = body.get("accessToken") if isinstance(body, dict) else None
        if status == 200 and isinstance(token, str) and token:
            if self._token is None:
                logger.info("Backend %s session established", self._base_url)
            self._token = token
            self._retries.pop("login", None)
            self._reachable()
            return True
        self._token = None
        if status in (400, 401, 403):
            self._retries["login"] = self._clock() + LOGIN_RETRY_SEC
            logger.error("Backend %s rejected BACKEND_EMAIL/BACKEND_PASSWORD (HTTP %s)",
                         self._base_url, status)
        else:
            self._report_unreachable()
            self._retries["login"] = self._clock() + self._poll_interval
        return False

    def _report_unreachable(self) -> None:
        if not self._unreachable:
            logger.warning("Backend %s unreachable; the core gateway continues without it", self._base_url)
            self._unreachable = True

    def _reachable(self) -> None:
        if self._unreachable:
            logger.info("Backend %s reachable again", self._base_url)
            self._unreachable = False