"""Thread-safe atomic file writes with unique temporary files and explicit POSIX permissions."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
import threading
from pathlib import Path

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.Lock] = {}


def path_lock(path: Path) -> threading.Lock:
    """Return a per-canonical-path threading.Lock to serialize concurrent writers."""
    key = str(path.resolve())
    with _LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            if len(_PATH_LOCKS) > 2048:
                _PATH_LOCKS.clear()
            lock = threading.Lock()
            _PATH_LOCKS[key] = lock
        return lock


def atomic_write_text(
    path: Path,
    content: str,
    *,
    mode: int | None = None,
    preserve_mode: bool = False,
) -> None:
    """Write *content* atomically via a unique temp file in ``path.parent``.

    - When *mode* is given (e.g. ``0o600``), applies that mode to the temporary file on POSIX
      before replacing the target (eliminating the world-readable TOCTOU window).
    - When *preserve_mode* is True and *path* already exists, preserves its POSIX permission bits;
      if creating a new file without an explicit *mode*, applies ``0o644`` masked by current umask.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path_lock(path)
    with lock:
        target_mode: int | None = mode
        if target_mode is None and preserve_mode and os.name != "nt":
            try:
                target_mode = stat.S_IMODE(path.stat().st_mode)
            except OSError:
                # Apply default readable permissions for new non-secret workspace files
                cur_umask = os.umask(0o022)
                os.umask(cur_umask)
                target_mode = 0o666 & ~cur_umask

        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=str(path.parent),
        )
        tmp_path = Path(tmp_name)
        try:
            if target_mode is not None and os.name != "nt":
                with contextlib.suppress(OSError):
                    os.fchmod(fd, target_mode)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
                fh.flush()
                with contextlib.suppress(OSError):
                    os.fsync(fh.fileno())
            os.replace(tmp_path, path)
            if target_mode is not None and os.name != "nt":
                with contextlib.suppress(OSError):
                    os.chmod(path, target_mode)
        except Exception:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
            raise
