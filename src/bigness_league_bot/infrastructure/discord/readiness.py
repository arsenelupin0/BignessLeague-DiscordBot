from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import BinaryIO

if os.name == "posix":
    import fcntl

_INTERVAL_SECONDS = 10
_MARKER = b"ready"


class DiscordReadiness:
    """Keep the marker fresh only while Discord is connected and the loop responds."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._handle: BinaryIO | None = None
        self._timer: asyncio.TimerHandle | None = None
        if path is not None and path.exists():
            # A mistaken configuration must not erase a state or credentials file.
            if not path.is_file() or path.is_symlink() or path.stat().st_size > len(_MARKER):
                raise ValueError("BLBOT_HEALTH_FILE apunta a un archivo ajeno al control de salud.")
            if path.read_bytes() not in (b"", _MARKER):
                raise ValueError("BLBOT_HEALTH_FILE no contiene una marca de salud válida.")
            path.unlink()

    def ready(self) -> None:
        if self._path is None or self._handle is not None:
            return
        handle = self._path.open("xb")
        self._handle = handle
        try:
            if os.name == "posix":
                # The kernel also releases this lock after an abrupt container exit.
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            handle.write(_MARKER)
            handle.flush()
            self._refresh()
        except (OSError, RuntimeError):
            # A failed first refresh must not leave the marker locked or block the next ready event.
            self.offline()
            raise

    def _refresh(self) -> None:
        if self._path is not None and self._handle is not None:
            os.utime(self._handle.fileno() if os.utime in os.supports_fd else self._path)
            self._timer = asyncio.get_running_loop().call_later(_INTERVAL_SECONDS, self._refresh)

    def offline(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._handle is not None and self._path is not None:
            try:
                self._handle.close()
            finally:
                self._handle = None
                self._path.unlink(missing_ok=True)


def is_ready(path: Path) -> bool:
    try:
        with path.open("rb") as marker:
            if marker.read(len(_MARKER) + 1) != _MARKER:
                return False
            age = time.time() - os.fstat(marker.fileno()).st_mtime
            if not 0 <= age < 3 * _INTERVAL_SECONDS:
                return False
            if os.name == "posix":
                try:
                    fcntl.flock(marker, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
                return False
            return True
    except OSError:
        return False
