"""The running robot as the terminal console sees it: its live picture, its log, and orders to it."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional

import httpx

from ..services.async_log_streamer import PIPE_LOG_RE, AsyncLogStreamer
from ..story import Story

_AGAIN_AFTER_S = 2.0
_SILENT_S = 6.0  # the robot sends ten pictures a second; after this long without one the line is dead
_MOST_EVENTS = 400
_OWN_LINES = 600
_WHY = {
    "Not Found": "Bu modül çalışmıyor.", "arduino service unavailable": "Kart modülü çalışmıyor.",
    "unknown_key": "Bu ayar çalışan robotta değiştirilemiyor.", "apply_failed": "Robot bu ayarı kabul etmedi.",
}


def resolve_base_url(explicit: Optional[str] = None) -> str:
    address = explicit or os.environ.get("SENTRY_GATEWAY_URL", "").strip()
    if address:
        return address.rstrip("/")
    from modules.gateway.url import resolve_gateway_base_url

    return resolve_gateway_base_url(port=8080)


def _keys() -> Dict[str, str]:
    """Only a robot on another computer asks for them."""
    api = os.environ.get("SENTRY_API_KEY", "").split(",")[0].strip()
    token = os.environ.get("SENTRYBOT_RUNTIME_CONSOLE_TOKEN", "").strip()
    return {name: value for name, value in (("X-API-Key", api), ("X-Auth-Token", token)) if value}


class RobotError(Exception):
    """What went wrong, in words for the person at the terminal."""


class NeedsKey(RobotError):
    pass


class RobotLink:
    """Keeps the last picture of the robot. The stream sends everything first and then only what is different."""

    def __init__(self, base_url: Optional[str] = None, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.base_url = resolve_base_url(base_url)
        self.state = "lost"  # "open", "lost" or "key"
        self.now: Dict[str, Any] = {}
        self.events: Dict[int, Dict[str, Any]] = {}
        self._http = httpx.AsyncClient(base_url=self.base_url, headers=_keys(), timeout=5.0, transport=transport)

    @property
    def is_here(self) -> bool:
        """The robot runs on this computer, so its files are the ones that lie here."""
        return httpx.URL(self.base_url).host in {"127.0.0.1", "localhost", "::1"}

    @property
    def open(self) -> bool:
        return self.state == "open"

    async def close(self) -> None:
        await self._http.aclose()

    async def follow(self, tell: Callable[[Dict[str, Any]], None]) -> None:
        """Runs as long as the console does. `tell` hears each picture, and an empty one when the line breaks."""
        while True:
            state = "lost"
            try:
                async with self._http.stream("GET", "/runtime_console/stage/stream", timeout=httpx.Timeout(5.0, read=_SILENT_S)) as answer:
                    state = "key" if answer.status_code in (401, 403) else "lost"
                    answer.raise_for_status()
                    async for line in answer.aiter_lines():
                        if line.startswith("data: "):
                            self.state = "open"
                            tell(self._take(json.loads(line[6:])))
            except (httpx.HTTPError, ValueError):
                pass
            self.state = state
            tell({})
            await asyncio.sleep(_AGAIN_AFTER_S)

    def _take(self, picture: Dict[str, Any]) -> Dict[str, Any]:
        self.now.update(picture)
        if "modules" in picture:
            self.events.clear()  # a new connection: after a restart of the robot the old numbers mean nothing
        for event in picture.get("story") or []:
            self.events[event["id"]] = event
        for old in list(self.events)[: max(0, len(self.events) - _MOST_EVENTS)]:
            del self.events[old]
        return picture

    async def ask(self, path: str, body: Optional[Mapping[str, Any]] = None, timeout: float = 5.0) -> Any:
        """The answer as it is, also when the robot says that something is wrong."""
        try:
            if body is None:
                answer = await self._http.get(path, timeout=timeout)
            else:
                answer = await self._http.post(path, json=dict(body), timeout=timeout)
        except httpx.TimeoutException:
            raise RobotError("Robot zamanında cevap vermedi.") from None
        except httpx.HTTPError:
            raise RobotError("Robota ulaşılamıyor.") from None
        if answer.status_code in (401, 403):
            raise NeedsKey("Robot bir anahtar istiyor; .env dosyasındaki SENTRY_API_KEY değerine bakın.")
        if answer.headers.get("content-type", "").startswith("image/"):
            return answer.content
        try:
            data = answer.json()
        except ValueError:
            data = {}
        if answer.is_error:
            reason = data.get("detail") if isinstance(data, dict) else None
            raise RobotError(_words(reason) or f"Robot {answer.status_code} döndürdü.")
        return data

    async def call(self, path: str, body: Optional[Mapping[str, Any]] = None, timeout: float = 5.0) -> Dict[str, Any]:
        """Does something on the robot; an answer with `ok: false` is an error too."""
        data = await self.ask(path, body or {}, timeout)
        if isinstance(data, dict) and data.get("ok") is False:
            raise RobotError(_words(data.get("exception") or data.get("error") or data.get("reason")) or "Robot bunu yapamadı.")
        return data

    async def order(self, action: str, **values: Any) -> Dict[str, Any]:
        """One order for the board. The robot builds and checks it, see contract.py."""
        return await self.call("/runtime_console/hardware/action", {"action": action, **values})


def _words(reason: Any) -> str:
    return _WHY.get(reason, reason) if isinstance(reason, str) else ""


class Pulse:
    """How busy everything was in the last moments, for the small graphs. Real loudness, light and work."""

    def __init__(self, modules: Mapping[str, Any]) -> None:
        self.modules: Dict[str, Deque[float]] = {name: deque([0.0] * 12, 12) for name in modules if name != "sistem"}
        self.microphone: Deque[float] = deque([0.0] * 38, 38)
        self.processor: Deque[float] = deque([0.0] * 38, 38)

    def beat(self, now: Mapping[str, Any]) -> None:
        lines = (now.get("slow") or {}).get("lines") or {}
        lights = max((max(led) for led in now.get("leds") or []), default=0) / 255.0
        fresh = {
            "duyma": now.get("mic"), "ses": now.get("voice"), "yuz": lights,
            "hareket": 1.0 if now.get("drive") or now.get("turn") else 0.0,
        }
        for name, past in self.modules.items():
            past.append(float((fresh[name] if name in fresh else (lines.get(name) or {}).get("busy")) or 0.0))
        self.microphone.append(float(now.get("mic") or 0.0))
        used = ((now.get("slow") or {}).get("host") or {}).get("cpu_pct")
        self.processor.append(float(used or 0.0) / 100.0)


class OwnLog:
    """What the log file tells while the robot itself cannot: it still starts, or it has fallen over."""

    def __init__(self, root: Path) -> None:
        self._file = AsyncLogStreamer(root)
        self._since = 0.0
        self.story = Story()

    def begin(self, since: float) -> None:
        """Starts anew with what was written after `since`; earlier lines belong to another run."""
        self._since, self.story = since, Story()
        self._feed(self._file.first_lines(_OWN_LINES))

    def read_on(self) -> None:
        self._feed(self._file.new_lines())

    def events(self) -> List[Dict[str, Any]]:
        """Numbers below zero, so that they never meet the numbers of the robot itself."""
        return [{**event, "id": -event["id"]} for event in self.story.since(0, _MOST_EVENTS)[1]]

    def _feed(self, lines: List[str]) -> None:
        records: List[List[str]] = []
        for line in lines:
            if PIPE_LOG_RE.match(line):
                records.append([line.strip()])
            elif records and line.strip():  # the lines of a traceback belong to the record before them
                records[-1].append(line.rstrip())
        for index, (first, *trace) in enumerate(records):
            if index and [first, *trace] == records[index - 1]:
                continue  # two loggers wrote the same line
            parts = PIPE_LOG_RE.match(first)
            at = _today(parts["time"]) if parts else 0.0
            if parts and at >= self._since:
                level = logging.getLevelName(parts["level"].upper())
                self.story.feed(parts["logger"], level if isinstance(level, int) else logging.INFO, parts["message"], at, trace="\n".join(trace))


def _today(clock: str) -> float:
    """The log file writes only the hour; a time that has not come yet was yesterday."""
    hours, minutes, secs = (int(part) for part in re.split(":", clock))
    now = time.time()
    day = time.localtime(now)
    at = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, hours, minutes, secs, 0, 0, -1))
    return at if at <= now + 60 else at - 86400.0


__all__ = ["NeedsKey", "OwnLog", "Pulse", "RobotError", "RobotLink", "resolve_base_url"]
