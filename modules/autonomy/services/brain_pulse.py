"""Timing of the living robot: how steady the brain loop runs and how fast it answers a person."""
from __future__ import annotations

from collections import deque
import threading
from typing import Any, Deque, Dict, Tuple

from modules.common.latency_trace import latency_trace

_WINDOW_S = 60.0


class BrainPulse:
    """Loop passes of the last minute."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._passes: Deque[Tuple[float, float]] = deque()  # (end, duration)

    def beat(self, started: float, ended: float) -> None:
        with self._lock:
            self._passes.append((ended, ended - started))
            while self._passes and ended - self._passes[0][0] > _WINDOW_S:
                self._passes.popleft()

    def snapshot(self) -> Dict[str, float]:
        with self._lock:
            passes = list(self._passes)
        ends = [end for end, _duration in passes]
        gaps = [b - a for a, b in zip(ends, ends[1:])]
        span = ends[-1] - ends[0] if len(ends) > 1 else 0.0
        return {
            "hz": round((len(ends) - 1) / span, 1) if span else 0.0,
            "longest_gap_ms": round(max(gaps, default=0.0) * 1000.0, 1),
            "slowest_pass_ms": round(max((d for _end, d in passes), default=0.0) * 1000.0, 1),
        }


def begin_turn(turn_id: str, heard_at: float) -> None:
    """Time a spoken turn; agent and speech output add their stages to the trace of the same id."""
    latency_trace.ensure(turn_id, {"component": "speech_turn", "heard_at": heard_at})
    latency_trace.mark(turn_id, "speech.answering")


def turn_stages_ms(turn_id: str) -> Dict[str, float]:
    """Milliseconds from the end of the sentence to the first time each stage was reached."""
    trace: Dict[str, Any] = latency_trace.get(turn_id) or {}
    heard_at = trace.get("metadata", {}).get("heard_at")
    stages: Dict[str, float] = {}
    if heard_at:
        for event in trace["events"]:
            stages.setdefault(event["event"], round((event["at"] - heard_at) * 1000.0, 1))
    return stages


__all__ = ["BrainPulse", "begin_turn", "turn_stages_ms"]
