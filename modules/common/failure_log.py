"""Count errors the robot survives on purpose, so "it carried on" never means "nobody noticed"."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict

_lock = threading.Lock()
_failures: Dict[str, Dict[str, Any]] = {}


def note_failure(where: str, error: Any, logger: logging.Logger, repeat_s: float = 60.0) -> None:
    """Count one failure of `where`; warn about the first and then at most once per `repeat_s`."""
    now = time.monotonic()
    with _lock:
        entry = _failures.setdefault(where, {"count": 0, "last_error": "", "warned_at": None})
        entry["count"] += 1
        entry["last_error"] = str(error)[:200]
        count, due = entry["count"], entry["warned_at"] is None or now - entry["warned_at"] >= repeat_s
        if due:
            entry["warned_at"] = now
    if due:
        logger.warning("%s failed (%d so far): %s", where, count, error)


def failure_counts() -> Dict[str, Dict[str, Any]]:
    """Failures since start, shown by the gateway's /status."""
    with _lock:
        return {where: {"count": e["count"], "last_error": e["last_error"]} for where, e in _failures.items()}


__all__ = ["note_failure", "failure_counts"]
