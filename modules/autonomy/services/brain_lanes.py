"""Background lanes and senses of the autonomy brain.

The brain loop decides. Whatever has to wait for a service, a servo, a language model or a database
runs on a lane: jobs of one lane keep their order, and a slow lane never holds up another one.
"""
from __future__ import annotations

from collections import deque
import logging
import threading
import time
from typing import Any, Callable, Deque, Dict, NamedTuple, Optional

from modules.common.failure_log import note_failure

logger = logging.getLogger("autonomy.lanes")

# notes: event messages · body: scenes, light, motion · deeds: companion goals · words: lines the
# robot thinks up itself · thoughts: LLM reactions to events · chores: short look-ups · memory: dreams
LANES = ("notes", "body", "deeds", "words", "thoughts", "chores", "memory")


class _Job(NamedTuple):
    fn: Callable[..., Any]
    args: tuple
    key: str
    max_age_s: float
    queued_at: float


class _Lane:
    def __init__(self, name: str, max_waiting: int) -> None:
        self.name = name
        self.dropped = 0
        self._max_waiting = max(1, max_waiting)
        self._jobs: Deque[_Job] = deque()
        self._ready = threading.Condition()
        self._open = True
        self._running: Optional[_Job] = None
        self._running_since = 0.0
        self._thread = threading.Thread(target=self._run, name=f"autonomy-{name}", daemon=True)
        self._thread.start()

    def submit(self, job: _Job) -> bool:
        """Queue a job; False when the same key is already waiting or running."""
        with self._ready:
            if not self._open:
                return False
            active = [*self._jobs, self._running] if self._running else self._jobs
            if job.key and any(other.key == job.key for other in active):
                return False
            overflow = len(self._jobs) >= self._max_waiting
            if overflow:
                self._jobs.popleft()  # the newest reaction matters most
                self.dropped += 1
            self._jobs.append(job)
            self._ready.notify()
        if overflow:
            note_failure(f"brain lane {self.name}", "queue full, oldest job dropped", logger)
        return True

    def clear(self) -> int:
        with self._ready:
            count = len(self._jobs)
            self._jobs.clear()
            return count

    def close(self) -> None:
        with self._ready:
            self._open = False
            self._jobs.clear()
            self._ready.notify()

    def join(self, timeout_s: float) -> None:
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=max(0.0, timeout_s))

    def status(self) -> Dict[str, Any]:
        with self._ready:
            busy_s = time.monotonic() - self._running_since if self._running else 0.0
            return {"waiting": len(self._jobs), "busy_s": round(busy_s, 2), "dropped": self.dropped}

    def _next(self) -> Optional[_Job]:
        with self._ready:
            self._running = None
            while self._open and not self._jobs:
                self._ready.wait()
            if not self._open:
                return None
            self._running, self._running_since = self._jobs.popleft(), time.monotonic()
            return self._running

    def _run(self) -> None:
        while True:
            job = self._next()
            if job is None:
                return
            if job.max_age_s and time.monotonic() - job.queued_at > job.max_age_s:
                self.dropped += 1
                continue
            try:
                job.fn(*job.args)
            except Exception as exc:
                note_failure(f"brain lane {self.name}", exc, logger)


class BrainLanes:
    """The lanes of one brain; empty (not running) until `start`."""

    def __init__(self, max_waiting: int = 24) -> None:
        self._max_waiting = max_waiting
        self._lanes: Dict[str, _Lane] = {}

    @property
    def running(self) -> bool:
        return bool(self._lanes)

    def start(self) -> None:
        if not self._lanes:
            self._lanes = {name: _Lane(name, self._max_waiting) for name in LANES}

    def stop(self, timeout_s: float = 1.5) -> None:
        lanes, self._lanes = list(self._lanes.values()), {}
        for lane in lanes:
            lane.close()
        deadline = time.monotonic() + timeout_s
        for lane in lanes:
            lane.join(deadline - time.monotonic())

    def submit(self, lane: str, fn: Callable[..., Any], *args: Any, key: str = "", max_age_s: float = 0.0) -> bool:
        target = self._lanes.get(lane)
        return target is not None and target.submit(_Job(fn, args, key, max_age_s, time.monotonic()))

    def clear(self, *names: str) -> int:
        return sum(self._lanes[name].clear() for name in names if name in self._lanes)

    def status(self) -> Dict[str, Any]:
        return {name: lane.status() for name, lane in self._lanes.items()}


def offload(
    brain: Any, lane: str, fn: Callable[..., Any], *args: Any, key: str = "", max_age_s: float = 0.0
) -> bool:
    """Run `fn` on a lane of a living brain; a brain that is not started runs it right here.

    `key` skips the job while the same one is waiting or running, `max_age_s` drops it when its
    turn comes too late to make sense.
    """
    lanes = getattr(brain, "lanes", None)
    if not isinstance(lanes, BrainLanes) or not lanes.running:
        fn(*args)
        return True
    return lanes.submit(lane, fn, *args, key=key, max_age_s=max_age_s)


class SenseLoop:
    """Calls one sense every `interval_s()` seconds on its own thread, and at once after `wake`."""

    def __init__(self, name: str, sense: Callable[[], Any], interval_s: Callable[[], float]) -> None:
        self._name, self._sense, self._interval_s = name, sense, interval_s
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"autonomy-{name}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stopping.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                self._sense()
            except Exception as exc:
                note_failure(f"brain sense {self._name}", exc, logger)
            self._wake.wait(max(0.02, self._interval_s()))
            self._wake.clear()


__all__ = ["LANES", "BrainLanes", "SenseLoop", "offload"]
