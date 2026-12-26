"""Finds things: "where is my key?".

Asked for a thing it looks at the picture it has, then to the place where it saw the thing last, then around, and
stops at the first picture with the thing in it. While nobody needs it, it writes down what lies around and where, so
that it can still tell where something was. The vision model on the PC does the seeing, the memory is
``SocialDB.things``. Only the head moves, never the wheels.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

from modules.cognitive_memory.db import get_default
from modules.cognitive_memory.services.text_utils import same_thing, tr_lower
from modules.common.failure_log import note_failure

from . import vision_prompts
from .camera_shot import Shot, changed_cells, take_shot, thumbnail
from .model_gate import SEARCH, STOCK
from .picture_fit import picture_share, pieces

logger = logging.getLogger("vlm_bridge.object_finder")

SOURCE = "agent_core"
_DEFAULTS: Dict[str, Any] = {
    "priority": 65,
    "search_max_s": 10,
    "look_pans": [90, 135, 45],
    "look_tilt": 90,
    "arrive_max_s": 3,
    "settle_s": 0.2,
    "show_it_s": 5,
    "answer_tokens": 500,
    "dark_below": 12,
    "stock_every_s": 60,
    "not_things": ["masa", "duvar", "zemin", "yer", "tavan", "pencere", "perde", "kapı", "halı", "insan", "kişi"],
}
_SAME_VIEW = 1 / 3  # of the picture; a direction that shows less than this anew is not worth a turn
_BACKGROUND_WIDTH = 0.9  # what fills the picture from side to side is furniture
_NEAR = 0.25  # of the picture
_LAST_ANSWER_S = 6.0  # the last question of a search may still run when its time is over

Pose = Tuple[float, float]
Box = Tuple[float, float, float, float]


def _box(raw: Any, frame: Any, left: float = 0.0, width: float = 1.0) -> Optional[Box]:
    """[ymin, xmin, ymax, xmax] in thousandths of the canvas -> x1, y1, x2, y2 as parts of the camera picture.

    ``left`` and ``width`` say which part of it ``frame`` is.
    """
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    try:
        y1, x1, y2, x2 = (float(value) / 1000 for value in raw)
    except (TypeError, ValueError):
        return None
    share_x, share_y = picture_share(frame)
    x1, y1, x2, y2 = x1 / share_x, y1 / share_y, min(1.0, x2 / share_x), min(1.0, y2 / share_y)
    return (left + width * x1, y1, left + width * x2, y2) if 0 <= x1 < x2 and 0 <= y1 < y2 else None


def _middle(box: Box) -> Tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class ObjectFinder:
    """``find`` answers a person; ``start`` keeps the memory of things up to date."""

    def __init__(self, cfg: Optional[Dict[str, Any]], processor: Any) -> None:
        self.cfg = {**_DEFAULTS, **(cfg or {})}
        self.processor = processor
        self._searching = threading.Lock()
        self.looking_for = ""  # the thing it searches at this moment
        self._give_up = threading.Event()
        self._last_stock: Optional[Tuple[Pose, Any, List[Dict[str, Any]]]] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # -- a person asks -----------------------------------------------------------------
    def find(self, name: str) -> Dict[str, Any]:
        """Look for a thing now; the answer also says what is remembered of it."""
        name = " ".join(tr_lower(name).split())
        if not self._searching.acquire(blocking=False):
            return self._answer(name, reason="busy")
        try:
            self._give_up.clear()
            self.looking_for = name
            return self._search(name)
        finally:
            self.looking_for = ""
            self._searching.release()

    def stop_search(self) -> None:
        """The person said something else: stop after the picture it is looking at."""
        self._give_up.set()

    def _search(self, name: str) -> Dict[str, Any]:
        until = time.monotonic() + float(self.cfg["search_max_s"])
        may_turn = self._take_head()
        home, poses = self._heading(), self._poses(name) if may_turn else iter(())
        looked, turned, reason = 0, False, ""
        while True:
            shot, reason = self._picture()
            if shot is None:
                break
            thing, reason = self._look_for(name, shot)
            if reason:
                break
            looked += 1
            if thing:
                return self._answer(name, looked=looked, thing=self._found(thing, shot, may_turn))
            pose = next(poses, None)
            if pose is None or time.monotonic() > until or not self._turn_to(pose):
                break
            turned = True
        if turned:
            self._move(home)
        if may_turn:
            self.processor.head_arbiter.unlock(SOURCE)
        return self._answer(name, looked=looked, reason=reason)

    def _look_for(self, name: str, shot: Shot) -> Tuple[Optional[Dict[str, Any]], str]:
        """The thing if it is in the picture; a wide picture is looked at in two enlarged halves."""
        question = vision_prompts.FIND.format(name=name)
        for frame, left, width in pieces(shot.frame):
            if self._give_up.is_set():
                break
            answer = self._ask(question, frame, SEARCH)
            if answer is None:
                return None, "no_answer"
            if answer.get("found") is True:
                box = _box(answer.get("box_2d"), frame, left, width)
                pan, tilt = self._direction(box, shot) if box else self._heading()
                place = str(answer.get("where") or "").strip()
                return {"name": name, "place": place, "near": [], "pan": pan, "tilt": tilt}, ""
        return None, ""

    def _found(self, thing: Dict[str, Any], shot: Shot, may_turn: bool) -> Dict[str, Any]:
        """Remember the place and look at the thing for a while."""
        self._remember([thing], shot.taken_at)
        if may_turn:
            self._move((thing["pan"], thing["tilt"]))
            self.processor.head_arbiter.lock_source(SOURCE, duration_s=float(self.cfg["show_it_s"]))
        return {**thing, "side": self.processor.side_of(thing["pan"])}

    def _answer(
        self, name: str, *, looked: int = 0, thing: Optional[Dict[str, Any]] = None, reason: str = ""
    ) -> Dict[str, Any]:
        known: List[Dict[str, Any]] = []
        others: List[Dict[str, Any]] = []
        db = get_default()
        if thing is None and db is not None:
            known = self._with_age(db.things.find(name))
            others = [] if known else self._with_age(db.things.recent(5))
        return {
            "ok": looked > 0, "found": thing is not None, "looked": looked, "reason": reason,
            "thing": thing, "remembered": known, "others": others,
        }

    @staticmethod
    def _with_age(things: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        now = time.time()
        return [{**thing, "ago_s": max(0.0, now - thing["seen_at"])} for thing in things]

    # -- what lies around --------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None or float(self.cfg["stock_every_s"]) <= 0:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="object-finder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._give_up.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=1.0)

    def _run(self) -> None:
        while not self._stop.wait(float(self.cfg["stock_every_s"])):
            try:
                if self._has_time():
                    self.take_stock()
            except Exception as exc:
                note_failure("things lying around", exc, logger)

    def _has_time(self) -> bool:
        """Nobody talks to it, it follows nobody, it does not sleep and it is not searching."""
        return self.processor.soft_gaze.mode() == "free" and not self._follows() and not self._searching.locked()

    def take_stock(self) -> int:
        """Write down the things in view; the model is not asked again about an unchanged picture."""
        shot, _reason = self._picture()
        if shot is None or not self._still():
            return 0
        pose, thumb = self._heading(), thumbnail(shot.frame)
        if self._last_stock is None or self._changed(pose, thumb):
            answer = self._ask(vision_prompts.STOCK, shot.frame, STOCK)
            if answer is None:
                return 0
            self._last_stock = (pose, thumb, self._things_in(answer, shot))
        things = self._last_stock[2]
        self._remember(things, shot.taken_at)
        self.processor.surroundings.saw([thing["name"] for thing in things], shot.taken_at)
        return len(things)

    def _changed(self, pose: Pose, thumb: Any) -> bool:
        assert self._last_stock is not None
        last_pose, last_thumb, _things = self._last_stock
        return math.dist(pose, last_pose) > 3 or changed_cells(thumb, last_thumb) >= 2

    def _things_in(self, answer: Dict[str, Any], shot: Shot) -> List[Dict[str, Any]]:
        listed = answer.get("things")
        boxes: Dict[str, Box] = {}
        places: Dict[str, str] = {}
        for item in listed if isinstance(listed, list) else []:
            name = tr_lower(item.get("name")).strip() if isinstance(item, dict) else ""
            box = _box(item.get("box_2d"), shot.frame) if name else None
            if box is None or name in boxes or self._is_background(name, box):
                continue
            boxes[name], places[name] = box, str(item.get("where") or "").strip()
        return [self._thing(name, places[name], boxes, shot) for name in boxes]

    def _is_background(self, name: str, box: Box) -> bool:
        return box[2] - box[0] > _BACKGROUND_WIDTH or any(same_thing(word, name) for word in self.cfg["not_things"])

    def _thing(self, name: str, place: str, boxes: Dict[str, Box], shot: Shot) -> Dict[str, Any]:
        middle = _middle(boxes[name])
        away = {other: math.dist(middle, _middle(box)) for other, box in boxes.items() if other != name}
        near = sorted((other for other in away if away[other] < _NEAR), key=lambda other: away[other])[:2]
        pan, tilt = self._direction(boxes[name], shot)
        return {"name": name, "place": place, "near": near, "pan": pan, "tilt": tilt}

    @staticmethod
    def _remember(things: List[Dict[str, Any]], seen_at: float) -> None:
        db = get_default()
        for thing in things if db is not None else []:
            db.things.saw(**thing, seen_at=seen_at)

    # -- the camera --------------------------------------------------------------------
    def _picture(self) -> Tuple[Optional[Shot], str]:
        return take_shot(self.processor, self.cfg["dark_below"])

    def _ask(self, question: str, frame: Any, reason: str) -> Optional[Dict[str, Any]]:
        client = self.processor.vlm_client
        if client is None:
            return None
        return client.analyze_frame(
            frame, reason=reason, custom_prompt=question, num_predict=int(self.cfg["answer_tokens"])
        )

    # -- the head ----------------------------------------------------------------------
    def _take_head(self) -> bool:
        """Reserve the head for the search, unless it belongs to somebody or cannot turn the camera."""
        arbiter = self.processor.head_arbiter
        if arbiter is None or self._follows() or not self.processor._follow_cfg.get("camera_on_head", True):
            return False
        status = arbiter.get_status()
        if status["lock_remaining_s"] > 0 and status["source_lock"] != SOURCE:
            return False
        arbiter.lock_source(SOURCE, duration_s=float(self.cfg["search_max_s"]) + _LAST_ANSWER_S)
        return True

    def _poses(self, name: str) -> Iterator[Pose]:
        """Where it saw the thing last, then always the nearest place it has not looked at yet."""
        db = get_default()
        known = db.things.find(name) if db is not None else []
        last = [(thing["pan"], thing["tilt"]) for thing in known if thing["pan"] is not None][:1]
        around = [(float(pan), float(self.cfg["look_tilt"])) for pan in self.cfg["look_pans"]]
        seen = [self._heading()]
        while last or around:
            pose = last.pop() if last else min(around, key=lambda spot: math.dist(spot, seen[-1]))
            if pose in around:
                around.remove(pose)
            if not any(self._shows_the_same(pose, spot) for spot in seen):
                seen.append(pose)
                yield pose

    def _shows_the_same(self, one: Pose, other: Pose) -> bool:
        cfg = self.processor._follow_cfg
        view = float(cfg.get("hfov_deg", 66.0)), float(cfg.get("vfov_deg", 52.0))
        return all(abs(a - b) < _SAME_VIEW * size for a, b, size in zip(one, other, view))

    def _turn_to(self, pose: Pose) -> bool:
        """Turn there and wait until a picture is sharp. False: the head does not turn, or the search is over."""
        if self._give_up.is_set() or not self._move(pose):
            return False
        until = time.monotonic() + float(self.cfg["arrive_max_s"])
        while not self._still() and time.monotonic() < until:
            if self._give_up.wait(0.02):
                return False
        return True

    def _move(self, pose: Pose) -> bool:
        pan, tilt = self.processor._clamp_head(*pose)
        result = self.processor._move_head(pan, tilt, SOURCE, int(self.cfg["priority"]), smooth=False)
        return bool(result.get("ok")) or result.get("reason") == "deadband"

    def _still(self) -> bool:
        """The head has stood still for a moment, so the newest picture shows where it points."""
        arbiter = self.processor.head_arbiter
        if arbiter is None:
            return True
        return math.dist(arbiter.position_at(time.time() - float(self.cfg["settle_s"])), self._heading()) < 1.0

    def _heading(self) -> Pose:
        arbiter, cfg = self.processor.head_arbiter, self.processor._follow_cfg
        if arbiter is None:
            return float(cfg.get("center_pan", 90)), float(cfg.get("center_tilt", 90))
        position = arbiter.current_position
        return position["pan"], position["tilt"]

    def _direction(self, box: Box, shot: Shot) -> Pose:
        x, y = _middle(box)
        return self.processor.aim_at(x, y, 1.0, 1.0, at=shot.taken_at)

    def _follows(self) -> bool:
        return bool(getattr(self.processor, "_follow_active", False))


__all__ = ["ObjectFinder"]
