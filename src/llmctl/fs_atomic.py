"""Thread-safe atomic file writes with unique temporary files and explicit POSIX permissions."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
import threading
import time
from pathlib import Path

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.Lock] = {}


def _read_process_umask() -> int:
    """Read current POSIX umask without mutating process-global state across threads."""
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("Umask:"):
                return int(line.split(":", 1)[1].strip(), 8)
    except (OSError, ValueError):
        pass
    return 0o022


def path_lock(path: Path) -> threading.Lock:
    """Return a per-canonical-path threading.Lock to serialize concurrent writers."""
    key = str(path.resolve())
    with _LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            if len(_PATH_LOCKS) > 2048:
                # Only prune idle locks; never evict a lock currently held by another thread.
                for stale_k in [k for k, lk in _PATH_LOCKS.items() if not lk.locked()]:
                    _PATH_LOCKS.pop(stale_k, None)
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
                target_mode = 0o666 & ~_read_process_umask()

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
            if os.name == "nt":
                for retry in range(5):
                    try:
                        os.replace(tmp_path, path)
                        break
                    except PermissionError:
                        if retry == 4:
                            raise
                        time.sleep(0.01 * (retry + 1))
            else:
                os.replace(tmp_path, path)
            if target_mode is not None and os.name != "nt":
                with contextlib.suppress(OSError):
                    os.chmod(path, target_mode)
        except Exception:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
            raise
