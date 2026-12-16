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


def test_load_dismissed_revision_backwards_compatibility_and_invalid(tmp_path, caplog):
    path = _previous_file(tmp_path)
    assert DesiredAlarm.load(path).dismissed_revision == 0
    path.write_text(json.dumps(dict(PREVIOUS, dismissedRevision=1)), encoding="utf-8")
    assert DesiredAlarm.load(path).dismissed_revision == 1
    for value in (True, -1, "1", None):
        path.write_text(json.dumps(dict(PREVIOUS, dismissedRevision=value)), encoding="utf-8")
        assert DesiredAlarm.load(path) == DesiredAlarm()
    assert "Ignoring unreadable gateway state file" in caplog.text
