"""Gets the language model ready before the first question.

Its computer may be switched on after the robot, and a cold load takes up to half a minute. The robot's own looks and
lines ask nothing meanwhile (``running``): they would give up long before the model is there, and one that had given up
still went before the first answer (seen 2026-12-29). A question of a person is asked at any time.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Optional

import requests

from modules.common.remote_server import with_key

logger = logging.getLogger("agent.warm_up")

_CONNECT_S = 2.0


class ModelWarmUp:
    def __init__(self, cfg: Optional[Dict[str, Any]], base_url: str, request: Callable[[], Dict[str, Any]], read_ahead: Callable[[], None]) -> None:
        """``request`` gives a chat request without words, which only loads the model; ``read_ahead`` follows it."""
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self._retry_s = float(cfg.get("retry_s", 2.0))
        self._load_s = float(cfg.get("load_s", 180.0))
        self._url = f"{base_url}/api/chat"
        self._key = with_key(base_url)
        self._request, self._read_ahead = request, read_ahead
        self._stop, self._away = threading.Event(), False
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.enabled and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="model-warm-up", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        started = time.monotonic()
        try:
            while not self._is_loaded():
                if self._stop.wait(self._retry_s):
                    return
            self._read_ahead()
        except Exception as exc:
            logger.warning("The language model was not made ready, the first question will do it: %s", exc)
        else:
            logger.info("The language model is ready (%.0f s after the start)", time.monotonic() - started)

    def _is_loaded(self) -> bool:
        """Load it; ``False`` while its computer is not there. An answer that says no is an error: asking again won't help."""
        try:
            answer = requests.post(self._url, json=self._request(), timeout=(_CONNECT_S, self._load_s), **self._key)
        except requests.RequestException as exc:
            if not self._away:
                logger.info("The model's computer is not there yet (%s), it is asked again", type(exc).__name__)
            self._away = True
            return False
        if answer.status_code != 200:
            raise RuntimeError(f"HTTP {answer.status_code} {answer.text[:160]}")
        return True


__all__ = ["ModelWarmUp"]
