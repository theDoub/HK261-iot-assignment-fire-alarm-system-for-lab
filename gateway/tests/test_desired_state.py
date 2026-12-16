"""DesiredAlarm.save keeps the new in-memory state when the state file cannot be written."""

import json

import desired_state
from desired_state import DesiredAlarm

PREVIOUS = {"alarm": [True, False], "muted": False, "revision": 1}
CHANGES = {"alarm": (True, True), "muted": True, "revision": 2}
EXPECTED = DesiredAlarm((True, True), True, 2)


def _previous_file(tmp_path):
    path = tmp_path / "alarm.json"
    path.write_text(json.dumps(PREVIOUS), encoding="utf-8")
    return path


def _raise_oserror(*args, **kwargs):
    raise OSError("simulated state write failure")


def test_save_returns_new_state_when_temporary_file_cannot_be_created(tmp_path, monkeypatch, caplog):
    path = _previous_file(tmp_path)
    before = path.read_text(encoding="utf-8")
    monkeypatch.setattr(desired_state, "NamedTemporaryFile", _raise_oserror)

    with caplog.at_level("ERROR", logger="gateway.desired_state"):
        saved = DesiredAlarm.load(path).save(path, **CHANGES)

    assert saved == EXPECTED
    assert path.read_text(encoding="utf-8") == before
    assert "Could not persist gateway state" in caplog.text
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_removes_temporary_file_and_keeps_old_state_when_replace_fails(tmp_path, monkeypatch, caplog):
    path = _previous_file(tmp_path)
    before = path.read_text(encoding="utf-8")
    monkeypatch.setattr(desired_state.os, "replace", _raise_oserror)

    with caplog.at_level("ERROR", logger="gateway.desired_state"):
        saved = DesiredAlarm.load(path).save(path, **CHANGES)

    assert saved == EXPECTED
    assert path.read_text(encoding="utf-8") == before
    assert "Could not persist gateway state" in caplog.text
    assert list(tmp_path.glob("*.tmp")) == []
