"""Waiting that can be given up: a new question must not wait for the LLM call or tool of the old one."""
from __future__ import annotations

import contextvars
import queue
import threading
import time
from typing import Any, Callable, Iterable, Iterator, Optional, Tuple

_POLL_S = 0.02
_ITEM, _END, _ERROR = "item", "end", "error"


class Abandoned(Exception):
    """Nobody needs the result any more."""


class _Watch:
    """Finds out whether a silent other side is still there. It asks beside the waiting, which goes on meanwhile."""

    def __init__(self, quiet_s: float, still_there: Optional[Callable[[], bool]], checks: int) -> None:
        self._quiet_s = quiet_s
        self._checks = checks
        self._still_there = still_there if quiet_s > 0 else None
        self.heard()

    def __bool__(self) -> bool:
        return self._still_there is not None

    def heard(self) -> None:
        """It spoke or it answered; what an older question brings no longer matters."""
        self._heard_at = time.monotonic()
        self._unanswered = 0
        self._answer: "Optional[queue.Queue[bool]]" = None

    def is_gone(self) -> bool:
        if self._still_there is None or time.monotonic() - self._heard_at < self._quiet_s:
            return False
        if self._answer is None:
            self._answer = queue.Queue()
            threading.Thread(target=self._ask, args=(self._answer,), name="agent-still-there", daemon=True).start()
            return False
        if self._answer.empty():
            return False
        if self._answer.get():
            self.heard()
            return False
        self._answer = None
        self._unanswered += 1
        return self._unanswered >= self._checks

    def _ask(self, answer: "queue.Queue[bool]") -> None:
        try:
            answer.put(bool(self._still_there()))
        except Exception:
            answer.put(False)


def iterate(
    make: Callable[[], Iterable[Any]],
    cancelled: Optional[Callable[[], bool]] = None,
    *,
    quiet_s: float = 0.0,
    still_there: Optional[Callable[[], bool]] = None,
    checks: int = 2,
) -> Iterator[Any]:
    """Yield what `make()` yields, but raise `Abandoned` as soon as `cancelled()`, even in the middle of a wait.

    Nothing for `quiet_s`: ask `still_there()`, and raise `ConnectionError` when it says no `checks` times in a
    row. A computer that was switched off does not say goodbye, but one that is busy writing the answer may be
    late with its "yes". Whatever arrives while it is asked still counts.

    The abandoned source is closed as soon as it moves again; for a streamed LLM answer that hangs up,
    and the server stops working on it. A source with ``give_up()`` is told at once.
    """
    watch = _Watch(quiet_s, still_there, checks)
    if cancelled is None and not watch:
        yield from make()
        return
    out: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
    gone = threading.Event()
    source: Any = None

    def read() -> None:
        nonlocal source
        try:
            source = make()
            for item in () if gone.is_set() else source:
                if gone.is_set():
                    break
                out.put((_ITEM, item))
            out.put((_END, None))
        except BaseException as exc:  # handed to the thread that waits
            out.put((_ERROR, exc))
        finally:
            close = getattr(source, "close", None)
            if gone.is_set() and callable(close):
                close()

    threading.Thread(target=contextvars.copy_context().run, args=(read,), name="agent-wait", daemon=True).start()
    watch.heard()
    try:
        while True:
            if cancelled is not None and cancelled():
                raise Abandoned
            try:
                kind, value = out.get(timeout=_POLL_S)
            except queue.Empty:
                if watch.is_gone() and out.empty():
                    raise ConnectionError("the server stopped answering") from None
                continue
            watch.heard()
            if kind == _END:
                return
            if kind == _ERROR:
                raise value
            yield value
    finally:
        gone.set()
        give_up = getattr(source, "give_up", None)
        if callable(give_up):
            give_up()


def call(fn: Callable[[], Any], cancelled: Optional[Callable[[], bool]] = None) -> Any:
    """`fn()`, or `Abandoned` as soon as `cancelled()`; an abandoned `fn` finishes on its own, unheard."""
    return next(iter(iterate(lambda: [fn()], cancelled)))


__all__ = ["Abandoned", "call", "iterate"]
