"""The door: who has the key comes in, as often and with as much as the settings allow."""
from __future__ import annotations

from collections import deque
import hmac
import time
from typing import Deque, Tuple

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def key_of(headers: Headers) -> str:
    kind, _, key = headers.get("authorization", "").partition(" ")
    return key.strip() if kind.lower() == "bearer" else headers.get("x-auth-token", "").strip()


class Guard:
    """Plain ASGI, so that an answer that is streamed also ends when the robot hangs up."""

    def __init__(self, app: ASGIApp, *, token: str, per_minute: int, max_body_mb: float, open_paths: Tuple[str, ...]) -> None:
        self.app = app
        self._token = token.encode()
        self._per_minute = per_minute
        self._max_body = int(max_body_mb * 1024 * 1024)
        self._open = open_paths
        self._lately: Deque[float] = deque()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None  # there is no websocket here
        status, reason = self._refusal(scope["path"], Headers(scope=scope))
        if status:
            return await JSONResponse({"detail": reason}, status)(scope, receive, send)
        return await self.app(scope, self._measured(receive), send)

    def _refusal(self, path: str, headers: Headers) -> Tuple[int, str]:
        if path.rstrip("/") not in self._open and not path.startswith("/studio/"):
            if self._token and not hmac.compare_digest(self._token, key_of(headers).encode()):
                return 401, "the key is missing or wrong"
        if self._too_often():
            return 429, "too many requests, wait a moment"
        size = headers.get("content-length", "0")
        if not size.isdigit() or int(size) > self._max_body:
            return 413, f"more than {self._max_body // 2**20} MB"
        return 0, ""

    def _too_often(self) -> bool:
        now = time.monotonic()
        while self._lately and now - self._lately[0] > 60:
            self._lately.popleft()
        if len(self._lately) >= self._per_minute:
            return True
        self._lately.append(now)
        return False

    def _measured(self, receive: Receive) -> Receive:
        """The size in the header can be left out, so what really arrives is counted as well."""
        received = 0

        async def measured() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self._max_body:
                raise HTTPException(413, f"more than {self._max_body // 2**20} MB")
            return message

        return measured
