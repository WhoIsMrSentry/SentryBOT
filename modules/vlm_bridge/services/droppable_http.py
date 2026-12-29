"""An HTTP request that another thread can hang up, so that the PC stops working on it."""
from __future__ import annotations

import http.client
import json
import selectors
import socket
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from .model_gate import Dropped

_CONNECT_S = 4.0  # a computer that is there answers the door at once
_LOOK_UP_S = 0.05  # Windows does not wake a thread that waits on a socket another thread has closed


class DroppableRequest:
    def __init__(self, url: str, timeout_s: float, headers: Optional[Dict[str, str]] = None) -> None:
        self._url = urlsplit(url)
        self._headers = {"Content-Type": "application/json", **(headers or {})}
        self._timeout_s = timeout_s
        self._lock = threading.Lock()
        self._socket: Optional[socket.socket] = None
        self._dropped = False

    def post(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """The JSON answer; ``Dropped`` when somebody hung up."""
        kind = http.client.HTTPSConnection if self._url.scheme == "https" else http.client.HTTPConnection
        connection = kind(self._url.hostname or "", self._url.port, timeout=min(_CONNECT_S, self._timeout_s))
        try:
            connection.connect()
            connection.sock.settimeout(self._timeout_s)
            with self._lock:
                if self._dropped:
                    raise Dropped
                self._socket = connection.sock
            connection.request("POST", self._url.path, json.dumps(payload), self._headers)
            self._wait_for_answer(connection.sock)
            answer = connection.getresponse()
            body = answer.read()
            if answer.status != 200:
                raise ConnectionError(f"HTTP {answer.status}: {body[:200]!r}")
            return json.loads(body)
        except Exception:
            if self._dropped:
                raise Dropped from None
            raise
        finally:
            with self._lock:
                self._socket = None
            connection.close()

    def _wait_for_answer(self, sock: socket.socket) -> None:
        until = time.monotonic() + self._timeout_s
        with selectors.DefaultSelector() as answered:
            answered.register(sock, selectors.EVENT_READ)
            while not answered.select(_LOOK_UP_S):
                if self._dropped:
                    raise Dropped
                if time.monotonic() > until:
                    raise TimeoutError(f"no answer within {self._timeout_s:.0f} s")

    def hang_up(self) -> None:
        with self._lock:
            self._dropped = True
            if self._socket is None:
                return
            try:
                self._socket.shutdown(socket.SHUT_RDWR)  # the PC stops writing
            except OSError:
                pass  # it has just ended


__all__ = ["DroppableRequest"]
