"""Learns from people, not from its own success: did they answer, did they smile, did they ask for silence?

After every line the robot says unasked it watches for a reaction. The kind of line that people like
gets more likely, the kind they ignore or stop gets rarer. The effect is small, bounded and fades.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
import threading
from typing import Any, Dict, Optional, Tuple

from modules.common.failure_log import note_failure

from .short_commands import ShortCommands

logger = logging.getLogger("autonomy.reactions")

_DAY_S = 86400.0


class QuietWords(ShortCommands):
    """Recognises "sus", "biraz sessiz ol lütfen" and "tamam, konuşabilirsin", and nothing longer."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        cfg = cfg if isinstance(cfg, dict) else {}
        super().__init__(cfg.get("filler"), quiet=cfg.get("ask"), talk=cfg.get("release"))

    def meaning(self, text: str) -> str:
        """ "quiet", "talk" or an empty string."""
        return "" if "?" in str(text) else super().meaning(text)


class ReactionLearner:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        cfg = cfg if isinstance(cfg, dict) else {}
        self.enabled = bool(cfg.get("enabled", True))
        self._path = Path(str(cfg["path"])) if cfg.get("path") else None
        self._window_s = float(cfg.get("answer_window_s", 25.0))
        self._limit = float(cfg.get("limit", 0.2))
        self._half_life_s = max(1.0, float(cfg.get("half_life_days", 5.0)) * _DAY_S)
        self._steps = {"answered": 0.05, "smiled": 0.04, "ignored": -0.02, "silenced": -0.12, **(cfg.get("steps") or {})}
        self._lock = threading.RLock()
        self._weights: Dict[str, Tuple[float, float]] = self._load()  # kind -> (weight, learned at)
        self._pending: Optional[Tuple[str, float, bool]] = None  # kind, said at, person was smiling already
        self._now = 0.0
        self.changed = False  # something was learned that is not on disk yet

    # -- what happened -------------------------------------------------------------
    def said(self, kind: str, now: float, *, smiling: bool = False) -> None:
        """The robot said something unasked to somebody: watch what they do."""
        with self._lock:
            self.watch(now)
            self._pending = (kind, now, smiling)

    def answered(self, now: float) -> None:
        self._settle("answered", now)

    def smiled(self, now: float) -> None:
        with self._lock:
            if self._pending is not None and not self._pending[2]:
                self._settle("smiled", now)

    def silenced(self, now: float) -> None:
        """Somebody asked for silence: whatever was said last was too much."""
        self._settle("silenced", now)

    def watch(self, now: float, *, still_here: bool = True) -> None:
        """No reaction in time counts as ignored, but only by somebody who was there to hear it."""
        with self._lock:
            self._now = now
            if self._pending is not None and now - self._pending[1] > self._window_s:
                self._settle("ignored" if still_here else "", now, late=True)

    # -- what it means ---------------------------------------------------------------
    def weight(self, kind: str) -> float:
        with self._lock:
            value, at = self._weights.get(kind, (0.0, self._now))
            return value * math.pow(0.5, max(0.0, self._now - at) / self._half_life_s) if self.enabled else 0.0

    def status(self) -> Dict[str, float]:
        with self._lock:
            return {kind: round(self.weight(kind), 3) for kind in sorted(self._weights)}

    def _settle(self, reaction: str, now: float, *, late: bool = False) -> None:
        with self._lock:
            self._now = now
            pending, self._pending = self._pending, None
            if pending is None or not reaction or not self.enabled:
                return
            if not late and now - pending[1] > self._window_s:
                return
            kind = pending[0]
            value = self.weight(kind) + float(self._steps.get(reaction, 0.0))
            self._weights[kind] = (max(-self._limit, min(self._limit, value)), now)
            self.changed = True
        logger.info("Reaction to '%s': %s -> %+.2f", kind, reaction, self.weight(kind))

    # -- keeping it ----------------------------------------------------------------------
    def _load(self) -> Dict[str, Tuple[float, float]]:
        if self._path is None or not self._path.is_file():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return {str(kind): (float(v["weight"]), float(v["at"])) for kind, v in raw.items()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            note_failure("reading learned reactions", exc, logger)
            return {}

    def save(self) -> None:
        self.changed = False
        if self._path is None:
            return
        with self._lock:
            data = {kind: {"weight": round(value, 4), "at": at} for kind, (value, at) in self._weights.items()}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._path)
        except OSError as exc:
            note_failure("saving learned reactions", exc, logger)


__all__ = ["QuietWords", "ReactionLearner"]
