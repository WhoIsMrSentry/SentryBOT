"""Where the robot looks when nobody told it where to look.

It looks at the person it sees: the eyes on the display go first, the head follows when the person stays
to the side, and the eyes return to the middle while the head arrives. Now and then the eyes look away, as
people do. With nobody there it looks around at irregular moments. An order ("follow me"), a gesture or a
conversation comes first; the wheels are never used.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from modules.common.failure_log import note_failure

logger = logging.getLogger("vlm_bridge.soft_gaze")

SOURCE = "gaze"
_DEFAULTS: Dict[str, Any] = {
    "enabled": True,
    "priority": 25,
    "step_s": 0.05,
    "eye_range_deg": 25,
    "mirror_eyes": False,
    "head_from_deg": 8,
    "head_after_s": 0.35,
    "lost_s": 2.5,
    "yield_s": 2.5,
    "fail_pause_max_s": 30,
    "aside_every_s": [4, 9],
    "aside_for_s": [0.5, 1.2],
    "about_every_s": [6, 18],
    "about_for_s": [1.5, 3.5],
    "about_pan_deg": 28,
    "about_tilt_deg": 8,
}
_SAME_PERSON_DEG = 12.0
_EYES_HOLD_S = 1.5

Pose = Tuple[float, float]


@dataclass
class _Person:
    name: str
    pan: float
    tilt: float
    size: float
    seen_at: float

    @property
    def known(self) -> bool:
        return self.name not in ("", "Unknown")

    def away_from(self, other: "_Person") -> float:
        return max(abs(self.pan - other.pan), abs(self.tilt - other.tilt))


def _clip(value: float) -> float:
    return max(-1.0, min(1.0, value))


class SoftGaze:
    """Owner of the look; ``seen`` gets every analysed frame, ``step`` runs about 20 times a second."""

    def __init__(self, cfg: Optional[Dict[str, Any]], processor: Any, rng: Any = None) -> None:
        self.cfg = {**_DEFAULTS, **(cfg or {})}
        self.processor = processor
        self.eyes: Optional[Callable[[float, float, float], None]] = None  # (x, y in -1..1, hold in s)
        self.mode: Callable[[], str] = lambda: "free"  # "free", "still" (in a talk) or "off"
        self._rng = rng or random
        self._lock = threading.Lock()
        self._people: List[_Person] = []
        self._target: Optional[_Person] = None
        self._spot: Optional[Pose] = None  # a place it looks at while nobody is there
        self._spot_until = 0.0
        self._next_about: Optional[float] = None
        self._asked, self._side = 0, 1  # looks around that somebody asked for
        self._next_aside: Optional[float] = None
        self._aside, self._aside_until = (0.0, 0.0), 0.0
        self._off_since: Optional[float] = None
        self._head_rests_until, self._fail_pause = 0.0, 0.0
        self._eyes_at, self._eyes_sent_at = (0.0, 0.0), 0.0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # -- what it is told ---------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.cfg["enabled"])

    @property
    def looking_at(self) -> str:
        """The person it looks at: a name, "Unknown" for a stranger, or an empty string."""
        target = self._target
        return target.name if target is not None else ""

    def people(self, now: float) -> List[Dict[str, Any]]:
        """Who is there at this moment, with the head angles at which they are seen."""
        lost_s = float(self.cfg["lost_s"])
        with self._lock:
            here = [person for person in self._people if now - person.seen_at <= lost_s]
        return [{"name": p.name if p.known else "", "pan": p.pan, "tilt": p.tilt} for p in here]

    def seen(self, faces: Sequence[Dict[str, Any]], frame_shape: Sequence[int]) -> None:
        """The people in one analysed frame."""
        if not self.enabled:
            return
        now = time.time()
        people = [person for person in (self._person(face, frame_shape, now) for face in faces) if person]
        if not people:
            return
        with self._lock:
            self._people = people
            if self._target is not None:
                self._keep_up(self._target, people)

    def look_about(self, times: int = 3) -> bool:
        """Look around a few times, also when somebody is there. False when it does not look by itself."""
        if not self.enabled or self.mode() == "off":
            return False
        with self._lock:
            self._asked, self._spot = max(1, int(times)), None
        return True

    # -- the loop ----------------------------------------------------------------------
    def start(self) -> None:
        if not self.enabled or self._thread is not None or self.processor.head_arbiter is None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="soft-gaze", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=1.0)

    def _run(self) -> None:
        while not self._stop.wait(float(self.cfg["step_s"])):
            try:
                self.step(time.time())
            except Exception as exc:
                note_failure("soft gaze", exc, logger)

    def step(self, now: float) -> None:
        mode = self.mode() if self.enabled else "off"
        if mode == "off":
            self._off_since = self._next_about = self._next_aside = None
            return
        with self._lock:
            aim, at_person = self._aim(now, mode)
        if aim is None:
            self._off_since = None
            return
        head = self.processor.head_arbiter.position_at(now)
        self._turn_eyes(aim, head, self._look_aside(now, aim, head, mode) if at_person else (0.0, 0.0), now)
        self._turn_head(aim, now)

    # -- where to ----------------------------------------------------------------------
    def _aim(self, now: float, mode: str) -> Tuple[Optional[Pose], bool]:
        """The angles to look at and whether a person is there."""
        looks_around = self._spot is not None and now < self._spot_until
        if self._asked and not looks_around:
            self._asked -= 1
            self._side = -self._side
            return self._look_at_spot(self._side * self._rng.uniform(0.5, 1.0), now), False
        person = self._somebody(now)
        if looks_around and (person is None or self._asked):
            return self._spot, False
        self._spot = None
        if person is not None:
            self._next_about = None
            return (person.pan, person.tilt), True
        self._next_aside = None
        if mode != "free" or self._follows():
            self._next_about = None
        elif self._next_about is None:
            self._next_about = now + self._between("about_every_s")
        elif now >= self._next_about:
            self._next_about = None
            return self._look_at_spot(self._rng.triangular(-1.0, 1.0, 0.0), now), False
        return None, False

    def _look_at_spot(self, side: float, now: float) -> Pose:
        cfg = self.processor._follow_cfg
        up_down = self._rng.uniform(-1.0, 1.0) * float(self.cfg["about_tilt_deg"])
        self._spot = self.processor._clamp_head(
            float(cfg.get("center_pan", 90)) + side * float(self.cfg["about_pan_deg"]),
            float(cfg.get("center_tilt", 90)) + up_down,
        )
        self._spot_until = now + self._between("about_for_s")
        return self._spot

    def _somebody(self, now: float) -> Optional[_Person]:
        """Whom it looks at: the same person as before, else a known face, else the nearest one."""
        lost_s = float(self.cfg["lost_s"])
        if self._target is not None and now - self._target.seen_at > lost_s:
            self._target = None
        if self._target is None:
            here = [person for person in self._people if now - person.seen_at <= lost_s]
            self._target = max(here, key=lambda person: (person.known, person.size), default=None)
        return self._target

    def _look_aside(self, now: float, aim: Pose, head: Pose, mode: str) -> Pose:
        """Nobody stares: a short glance past the person, or a change to somebody else who is there."""
        if now < self._aside_until:
            return self._aside
        if self._next_aside is None:
            self._next_aside = now + self._between("aside_every_s")
        if now < self._next_aside:
            return 0.0, 0.0
        self._next_aside = None
        if mode == "free" and self._look_at_somebody_else():
            return 0.0, 0.0
        side = self._eye(aim[0] - head[0], "invert_pan", -1)
        away = -1 if side > 0.2 else 1 if side < -0.2 else self._rng.choice((-1, 1))
        self._aside = (away * self._rng.uniform(0.45, 0.9), self._rng.uniform(-0.3, 0.5))
        self._aside_until = now + self._between("aside_for_s")
        return self._aside

    def _look_at_somebody_else(self) -> bool:
        with self._lock:
            target = self._target
            others = [p for p in self._people if target is not None and p.away_from(target) > _SAME_PERSON_DEG]
            if not others or self._rng.random() < 0.5:
                return False
            self._target = self._rng.choice(others)
            return True

    # -- eyes and head -----------------------------------------------------------------
    def _turn_eyes(self, aim: Pose, head: Pose, aside: Pose, now: float) -> None:
        if self.eyes is None:
            return
        x = _clip(_clip(self._eye(aim[0] - head[0], "invert_pan", -1)) + aside[0])
        y = _clip(_clip(self._eye(aim[1] - head[1], "invert_tilt", 1)) + aside[1])
        moved = max(abs(x - self._eyes_at[0]), abs(y - self._eyes_at[1]))
        if moved < 0.03 and now - self._eyes_sent_at < _EYES_HOLD_S / 2:
            return
        self._eyes_at, self._eyes_sent_at = (x, y), now
        self.eyes(x, y, _EYES_HOLD_S)

    def _eye(self, degrees: float, invert_key: str, sign: int) -> float:
        """An angle as a direction on the display; the robot's right is the left side of its face."""
        if invert_key == "invert_pan" and self.cfg["mirror_eyes"]:
            sign = -sign
        return sign * self.processor._axis_sign(invert_key) * degrees / float(self.cfg["eye_range_deg"])

    def _turn_head(self, aim: Pose, now: float) -> None:
        """One calm move, and only when the person (or the place) stays to the side."""
        if self._follows() or now < self._head_rests_until or self._head_is_taken(now):
            self._off_since = None
            return
        heading = self.processor.head_arbiter.current_position
        if max(abs(aim[0] - heading["pan"]), abs(aim[1] - heading["tilt"])) < float(self.cfg["head_from_deg"]):
            self._off_since = None
            return
        if self._off_since is None:
            self._off_since = now
        if now - self._off_since < float(self.cfg["head_after_s"]):
            return
        self._off_since = None
        result = self.processor._move_head(aim[0], aim[1], SOURCE, int(self.cfg["priority"]), smooth=False)
        if result.get("reason") == "move_error":
            first = float(self.processor._follow_cfg.get("send_fail_pause_s", 2.0))
            self._fail_pause = min(float(self.cfg["fail_pause_max_s"]), max(first, 2 * self._fail_pause))
            self._head_rests_until = now + self._fail_pause
        elif result.get("ok"):
            self._fail_pause = 0.0

    def _head_is_taken(self, now: float) -> bool:
        """An order, a gesture or a sound moved the head a moment ago."""
        moved_at, source = self.processor.head_arbiter.last_move
        return source != SOURCE and now - moved_at < float(self.cfg["yield_s"])

    def _follows(self) -> bool:
        return bool(getattr(self.processor, "_follow_active", False))

    # -- people ------------------------------------------------------------------------
    def _person(self, face: Dict[str, Any], frame_shape: Sequence[int], now: float) -> Optional[_Person]:
        box = face.get("bbox") or []
        if str(face.get("label") or "").lower() != "person" or len(box) != 4:
            return None
        x1, y1, x2, y2 = (float(value) for value in box)
        width, height = x2 - x1, y2 - y1
        if width <= 0 or height <= 0:
            return None
        whole_body = height > 1.8 * width
        eyes_y = y1 + height * (0.12 if whole_body else 0.45)
        pan, tilt = self.processor.aim_at((x1 + x2) / 2, eyes_y, frame_shape[1], frame_shape[0])
        return _Person(str(face.get("name") or "Unknown"), pan, tilt, width, now)

    @staticmethod
    def _keep_up(target: _Person, people: List[_Person]) -> None:
        """Move the target with its person; a single frame is noisy, so only half of the way."""
        same = next((person for person in people if target.known and person.name == target.name), None)
        if same is None:
            same = min(people, key=target.away_from)
            if same.away_from(target) > _SAME_PERSON_DEG:
                return
        target.pan += 0.5 * (same.pan - target.pan)
        target.tilt += 0.5 * (same.tilt - target.tilt)
        target.seen_at, target.size = same.seen_at, same.size
        if same.known:
            target.name = same.name

    def _between(self, key: str) -> float:
        low, high = self.cfg[key]
        return self._rng.uniform(float(low), float(high))


__all__ = ["SoftGaze", "SOURCE"]
