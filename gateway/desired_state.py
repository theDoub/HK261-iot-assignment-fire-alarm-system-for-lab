"""Persist the cloud alarm, its mute latch, and the last applied revision across restarts."""

from __future__ import annotations

import json
import logging
import os
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

logger = logging.getLogger("gateway.desired_state")


@dataclass(frozen=True)
class DesiredAlarm:
    alarm: tuple[bool, bool] | None = None
    muted: bool = False
    # Last cloud setAlarm revision in epoch ms; older commands are stale and are never replayed.
    revision: int = 0
    # Revision of the last dismissed alarm; the cloud may repeat it until it processes the dismissal.
    dismissed_revision: int = 0

    @property
    def active(self) -> bool:
        return self.alarm is not None and any(self.alarm)

    @classmethod
    def load(cls, path: Path) -> DesiredAlarm:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            alarm = data.get("alarm") if isinstance(data, dict) else None
            revision = data.get("revision", 0)
            dismissed_revision = data.get("dismissedRevision", 0)
            if (not isinstance(alarm, list) or len(alarm) != 2
                    or not all(isinstance(output, bool) for output in alarm)
                    or not isinstance(data.get("muted"), bool)
                    or (data["muted"] and not any(alarm))
                    or type(revision) is not int or revision < 0
                    or type(dismissed_revision) is not int or dismissed_revision < 0):
                raise ValueError("Invalid alarm, mute, or revision state")
            return cls((alarm[0], alarm[1]), data["muted"], revision, dismissed_revision)
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, RecursionError) as exc:
            logger.warning("Ignoring unreadable gateway state file %s: %s", path, exc)
            return cls()

    def save(self, path: Path, **changes: Any) -> DesiredAlarm:
        """Atomically write this state with ``changes`` applied and return the new state.

        If the write fails the error is logged and the new state is still returned, so live alarm
        handling continues; the file then keeps the previous persisted state.
        """
        persisted = replace(self, **changes)
        temporary: Path | None = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                    prefix=f"{path.name}.", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({"alarm": persisted.alarm, "muted": persisted.muted,
                           "revision": persisted.revision, "dismissedRevision": persisted.dismissed_revision}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        except OSError:
            logger.exception("Could not persist gateway state to %s", path)
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
        return persisted
