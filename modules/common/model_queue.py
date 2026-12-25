"""The language model answers one request at a time: a person goes first, the robot's own thoughts wait behind.

From a question until its answer is written nothing of the robot's own is let through, also not while the camera looks or
a tool works in between. An own request gives up when it waited too long, and is cut off when somebody asks something.
"""
from __future__ import annotations

import heapq
import itertools
import threading
from contextlib import contextmanager
from typing import Any, Callable, Dict, Hashable, Iterable, Iterator, List, Optional, Set

from .abortable import Abandoned, iterate
from .ollama_compat import call_ollama_chat, chat_accepts_kwarg

PERSON, OWN = 0, 2  # what lies between waits behind a person, but not for the end of the turn


class ModelBusy(TimeoutError):
    """Somebody else needs the model; the robot's own request is asked later or not at all."""


class _Place:
    """One place in the queue. It can be left from any thread, waiting or served, and more than once."""

    def __init__(self, priority: int, number: int) -> None:
        self.priority = priority
        self.number = number
        self.called = threading.Event()
        self.left = False

    def __lt__(self, other: "_Place") -> bool:
        return (self.priority, self.number) < (other.priority, other.number)


class ModelQueue:
    def __init__(self) -> None:
        self.own_wait_s = 10.0
        self.own_silence_s = 30.0  # a computer that was switched off never ends an own request
        self._lock = threading.Lock()
        self._counter = itertools.count()
        self._served: Optional[_Place] = None
        self._queue: List[_Place] = []
        self._asking: Set[Hashable] = set()

    @property
    def person_waits(self) -> bool:
        return bool(self._asking)

    def person_asks(self, turn: Hashable) -> None:
        with self._lock:
            self._asking.add(turn)

    def person_is_answered(self, turn: Hashable) -> None:
        with self._lock:
            self._asking.discard(turn)
            self._let_next_in()

    def line_up(self, priority: int = 1) -> _Place:
        """The lowest number goes first."""
        with self._lock:
            place = _Place(int(priority), next(self._counter))
            heapq.heappush(self._queue, place)
            self._let_next_in()
        return place

    def wait(self, place: _Place, wait_s: Optional[float] = None) -> None:
        """Until it is its turn. ``ModelBusy`` after ``wait_s``; the robot's own requests never wait for ever."""
        if wait_s is None and place.priority >= OWN:
            wait_s = self.own_wait_s
        if not place.called.wait(wait_s):
            raise ModelBusy("others needed the model")
        if place.left:
            raise Abandoned

    def leave(self, place: _Place) -> None:
        with self._lock:
            if place.left:
                return
            place.left = True
            if self._served is place:
                self._served = None
            else:
                self._queue.remove(place)
                heapq.heapify(self._queue)
                place.called.set()  # whoever waits for it can stop
            self._let_next_in()

    @contextmanager
    def acquire(self, priority: int = 1, wait_s: Optional[float] = None) -> Iterator[None]:
        place = self.line_up(priority)
        try:
            self.wait(place, wait_s)
            yield
        finally:
            self.leave(place)

    def _let_next_in(self) -> None:
        if self._served is not None or not self._queue or (self._asking and self._queue[0].priority >= OWN):
            return
        self._served = heapq.heappop(self._queue)
        self._served.called.set()


MODEL_QUEUE = ModelQueue()


class StreamedAnswer:
    """The pieces of an answer. The model is taken until the last one came, or until nobody wants the rest."""

    def __init__(self, pieces: Iterable[Any], priority: int) -> None:
        self._place = MODEL_QUEUE.line_up(priority)
        self._pieces = pieces
        self._reading = self._read()

    def __iter__(self) -> Iterator[Any]:
        return self._reading

    def _read(self) -> Iterator[Any]:
        try:
            MODEL_QUEUE.wait(self._place)
            yield from self._pieces
        finally:
            self.give_up()

    def give_up(self) -> None:
        """The next one can go, also while this one is still silent."""
        MODEL_QUEUE.leave(self._place)

    def close(self) -> None:
        self.give_up()
        self._reading.close()
        hang_up = getattr(self._pieces, "close", None)
        if callable(hang_up):
            hang_up()


def until_a_person_asks(make: Callable[[], Iterable[Any]]) -> Iterator[Any]:
    """The pieces of an answer to the robot itself; ``ModelBusy`` as soon as somebody asks something."""
    try:
        yield from iterate(
            make, lambda: MODEL_QUEUE.person_waits,
            quiet_s=MODEL_QUEUE.own_silence_s, still_there=lambda: False, checks=1,
        )
    except Abandoned:
        raise ModelBusy("somebody asked something") from None


def ask_for_itself(client: Any, **request: Any) -> Dict[str, Any]:
    """The answer to a request of the robot's own, read piece by piece so that a person can cut it off (``ModelBusy``)."""
    client = getattr(client, "__dict__", {}).get("_inner", client)  # the agent's wrapper would line up a second time
    if chat_accepts_kwarg(client, "stream"):
        request["stream"] = True

    def pieces() -> Iterable[Any]:
        answer = call_ollama_chat(client, **request)
        return [answer] if hasattr(answer, "get") else answer

    content, calls = "", []
    with MODEL_QUEUE.acquire(OWN):
        for piece in until_a_person_asks(pieces):
            message = piece.get("message") or {}
            content += str(message.get("content") or "")
            calls.extend(message.get("tool_calls") or [])
    return {"message": {"role": "assistant", "content": content, **({"tool_calls": calls} if calls else {})}}


__all__ = [
    "MODEL_QUEUE", "OWN", "PERSON", "ModelBusy", "ModelQueue", "StreamedAnswer", "ask_for_itself", "until_a_person_asks",
]
