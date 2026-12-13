"""Persist the cloud alarm and its mute latch across gateway restarts."""

from __future__ import annotations

import json
import logging
import os
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

logger = logging.getLogger("gateway.desired_state")


@dataclass(frozen=True)
class DesiredAlarm:
    alarm: tuple[bool, bool] | None = None
    muted: bool = False

    @property
    def active(self) -> bool:
        return self.alarm is not None and any(self.alarm)

    @classmethod
    def load(cls, path: Path) -> DesiredAlarm:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            alarm = data.get("alarm") if isinstance(data, dict) else None
            if (not isinstance(alarm, list) or len(alarm) != 2
                    or not all(isinstance(output, bool) for output in alarm)
                    or not isinstance(data.get("muted"), bool)
                    or (data["muted"] and not any(alarm))):
                raise ValueError("Invalid alarm or mute state")
            return cls((alarm[0], alarm[1]), data["muted"])
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, RecursionError) as exc:
            logger.warning("Ignoring unreadable gateway state file %s: %s", path, exc)
            return cls()

    def save(self, path: Path) -> None:
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                    prefix=f"{path.name}.", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({"alarm": self.alarm, "muted": self.muted}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        except OSError:
            logger.exception("Could not persist gateway state to %s", path)
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
