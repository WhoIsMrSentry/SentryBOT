"""'Where is my key?': look here, then where it was last, then around; otherwise tell what is remembered.

A small room: things at fixed angles, a camera on a fast head, and a model that names what is in its picture.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from modules.cognitive_memory.db import SocialDB, reset_default, set_default  # noqa: E402
from modules.vlm_bridge.services import vision_prompts  # noqa: E402
from modules.vlm_bridge.services.head_control_arbiter import HeadControlArbiter  # noqa: E402
from modules.vlm_bridge.services.object_finder import ObjectFinder  # noqa: E402
from modules.vlm_bridge.services.processor_follow import ProcessorFollowMixin  # noqa: E402

FOLLOW = {
    "hfov_deg": 66, "vfov_deg": 52, "camera_on_head": True, "frame_latency_s": 0.0, "servo_deg_per_s": 5000,
    "min_pan": 35, "max_pan": 145, "min_tilt": 65, "max_tilt": 125, "max_rate_hz": 1000,
}
FINDING = {"search_max_s": 3, "look_pans": [90, 135, 45], "show_it_s": 0.2, "arrive_max_s": 0.5}


class Room(ProcessorFollowMixin):
    """The vision processor as far as the finder needs it, with the room in front of it."""

    def __init__(self, things):
        self.things = things  # name -> (pan, tilt)
        self._follow_cfg, self._follow_active, self._follow_last_track_ts = FOLLOW, False, 0.0
        self.head_arbiter = HeadControlArbiter(FOLLOW)
        self.moves, self.asked, self.where = [], [], "masanın üstünde"
        self.head_arbiter.set_move_callback(lambda pan, tilt: self.moves.append((pan, tilt)))
        self.vlm_client, self.answers, self.light = self, True, 120
        self.mode = "free"
        self.soft_gaze = type("Gaze", (), {"mode": lambda _s: self.mode})()
        self.camera, self.told = True, []

    @property
    def surroundings(self):
        return SimpleNamespace(saw=lambda names, seen_at: self.told.append(names))

    def is_local_camera_available(self):
        return self.camera

    def _grab_frame(self):
        frame = np.full((480, 640, 3), self.light, np.uint8)
        for x, y in self.in_view().values():  # what stands there changes the picture
            frame[max(0, int(y * 480) - 20):int(y * 480) + 20, max(0, int(x * 640) - 20):int(x * 640) + 20] = 255
        return frame

    def in_view(self):
        pan, tilt = self.head_arbiter.position_at(time.time())
        at = {n: (0.5 + (p - pan) / 66, 0.5 + (t - tilt) / 52) for n, (p, t) in self.things.items()}
        return {n: (x, y) for n, (x, y) in at.items() if 0 < x < 1 and 0 < y < 1}

    def analyze_frame(self, _frame, *, custom_prompt="", **_kwargs):
        self.asked.append(custom_prompt)
        if not self.answers:
            return None
        boxes = {
            n: [int(1000 * v) for v in (y - 0.04, x - 0.03, y + 0.04, x + 0.03)] for n, (x, y) in self.in_view().items()
        }
        if custom_prompt == vision_prompts.STOCK:
            return {"things": [{"name": n, "box_2d": b, "where": self.where} for n, b in boxes.items()]}
        for name, box in boxes.items():
            if name in custom_prompt:
                return {"found": True, "box_2d": box, "where": self.where}
        return {"found": False}


@pytest.fixture
def memory(tmp_path):
    db = SocialDB(tmp_path / "social.sqlite3")
    set_default(db)
    yield db.things
    reset_default()


def _finder(room, **cfg):
    return ObjectFinder({**FINDING, **cfg}, room)


def test_a_thing_in_front_of_it_is_found_with_one_look(memory):
    room = Room({"anahtar": (110, 95)})
    result = _finder(room).find("anahtar")
    assert result["found"] and result["looked"] == 1
    assert result["thing"]["place"] == "masanın üstünde" and result["thing"]["side"] == "right"
    assert room.moves == [pytest.approx((110, 95), abs=1.5)]  # it looks at the thing
    [known] = memory.find("anahtar")
    assert known["place"] == "masanın üstünde" and known["pan"] == pytest.approx(110, abs=1.5)


def test_it_first_looks_where_it_saw_the_thing_last(memory):
    memory.saw("anahtar", place="rafta", pan=140, tilt=95, seen_at=time.time() - 600)
    room = Room({"anahtar": (143, 95)})
    result = _finder(room).find("anahtar")
    assert result["found"] and result["looked"] == 2
    assert room.moves[0] == pytest.approx((140, 95), abs=0.5)


def test_it_looks_around_and_returns_when_there_is_nothing(memory):
    memory.saw("anahtar", place="rafta", seen_at=time.time() - 7200)
    room = Room({"bardak": (90, 90)})
    result = _finder(room).find("anahtar")
    assert not result["found"] and result["ok"] and result["looked"] == 3
    assert {round(pan) for pan, _tilt in room.moves} == {135, 45, 90}
    assert room.moves[-1] == pytest.approx((90, 90), abs=0.5)
    [known] = result["remembered"]
    assert known["place"] == "rafta" and known["ago_s"] == pytest.approx(7200, abs=5)


def test_other_looks_leave_the_head_alone_during_the_search(memory):
    room, refused = Room({}), []
    ask = room.analyze_frame

    def ask_and_disturb(*args, **kwargs):
        refused.append(room.head_arbiter.move(90 - len(refused) * 9, 70, source="gaze", priority=25)["ok"])
        return ask(*args, **kwargs)

    room.analyze_frame = ask_and_disturb
    _finder(room).find("anahtar")
    assert refused == [False, False, False]
    time.sleep(0.01)
    assert room.head_arbiter.move(60, 70, source="gaze", priority=25)["ok"]  # free again afterwards


def test_a_silent_computer_ends_the_search_at_once(memory):
    memory.saw("anahtar", place="rafta", seen_at=time.time() - 60)
    room = Room({"anahtar": (90, 90)})
    room.answers = False
    result = _finder(room).find("anahtar")
    assert not result["ok"] and result["reason"] == "no_answer" and len(room.asked) == 1 and room.moves == []
    assert result["remembered"][0]["place"] == "rafta"


@pytest.mark.parametrize(("change", "reason"), [({"light": 3}, "dark"), ({"camera": False}, "no_picture")])
def test_it_does_not_ask_about_a_picture_it_cannot_see(memory, change, reason):
    room = Room({"anahtar": (90, 90)})
    vars(room).update(change)
    result = _finder(room).find("anahtar")
    assert result["reason"] == reason and room.asked == []


def test_while_following_somebody_the_head_stays_with_them(memory):
    room = Room({"anahtar": (140, 90)})
    room._follow_active = True
    result = _finder(room).find("anahtar")
    assert not result["found"] and result["looked"] == 1 and room.moves == []


def test_a_search_can_be_stopped(memory):
    room = Room({})
    finder, ask = _finder(room), room.analyze_frame
    room.analyze_frame = lambda *a, **k: finder.stop_search() or ask(*a, **k)
    result = finder.find("anahtar")
    assert result["looked"] == 1 and not result["found"]


def test_only_one_search_at_a_time(memory):
    room, inside = Room({}), threading.Event()
    room.analyze_frame = lambda *_a, **_k: inside.set() or time.sleep(0.2) or {"found": False}
    finder = _finder(room, look_pans=[])
    first = threading.Thread(target=finder.find, args=("anahtar",))
    first.start()
    inside.wait(1)
    assert finder.find("gözlük")["reason"] == "busy"
    first.join()


def test_things_lying_around_are_written_down_with_their_place(memory):
    room = Room({"anahtar": (100, 95), "bardak": (106, 95), "kitap": (70, 95)})
    assert _finder(room).take_stock() == 3
    assert room.told == [["anahtar", "bardak", "kitap"]]  # also known when somebody asks what is around
    [key] = memory.find("anahtarım")
    assert key["place"] == "masanın üstünde" and key["near"] == ["bardak"]
    assert key["pan"] == pytest.approx(100, abs=1.5)


def test_walls_and_tables_are_no_things(memory):
    room = Room({})
    room.analyze_frame = lambda *_a, **_k: {"things": [
        {"name": "Masa", "box_2d": [450, 0, 700, 1000]}, {"name": "perde", "box_2d": [0, 0, 700, 990]},
        {"name": "kitap", "box_2d": [450, 200, 600, 300], "where": "masa üzerinde"}, {"name": ""}, "?",
    ]}
    assert _finder(room).take_stock() == 1
    assert [t["name"] for t in memory.recent()] == ["kitap"]


def test_an_unchanged_view_is_not_asked_again_but_still_counts_as_seen(memory):
    room = Room({"kitap": (90, 95)})
    finder = _finder(room)
    finder.take_stock()
    first = memory.find("kitap")[0]["seen_at"]
    time.sleep(0.02)
    finder.take_stock()
    assert len(room.asked) == 1 and memory.find("kitap")[0]["seen_at"] > first
    room.things["anahtar"] = (100, 90)
    finder.take_stock()
    assert len(room.asked) == 2 and memory.find("anahtar")


@pytest.mark.parametrize(("change", "looks"), [
    ({}, True), ({"mode": "still"}, False), ({"mode": "off"}, False), ({"_follow_active": True}, False),
])
def test_it_takes_stock_only_when_nobody_needs_it(memory, change, looks):
    room = Room({"kitap": (90, 95)})
    vars(room).update(change)
    finder = _finder(room, stock_every_s=0.02)
    finder.start()
    time.sleep(0.15)
    finder.stop()
    assert bool(room.asked) is looks


def test_without_a_memory_it_still_looks(tmp_path):
    reset_default()
    assert _finder(Room({"anahtar": (90, 90)})).find("anahtar")["found"]


def test_the_agent_reaches_it_through_the_gateway(memory):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from modules.vlm_bridge.api.router import get_router

    room = Room({"anahtar": (90, 90)})
    room.object_finder = _finder(room)
    app = FastAPI()
    app.include_router(get_router(room))
    client = TestClient(app)
    answer = client.post("/vlm/things/find", json={"name": "Anahtar"}).json()
    assert answer["found"] and answer["thing"]["name"] == "anahtar" and answer["thing"]["side"] == "ahead"
    assert client.post("/vlm/things/find", json={"name": " "}).status_code == 400
    assert client.post("/vlm/things/stop").json() == {"ok": True}


def test_the_shipped_settings_are_used():
    from modules.vlm_bridge.config_loader import load_config
    from modules.vlm_bridge.services import object_finder

    shipped = load_config()["vision"]["finding"]
    assert set(shipped) == set(object_finder._DEFAULTS)


@pytest.mark.parametrize("at", [70, 90, 110])
def test_in_a_wide_picture_the_direction_is_right_too(memory, at):
    """Two halves are asked about; the box of the second one starts in the middle of the picture."""
    room = Room({})
    room._grab_frame = lambda: np.full((720, 1280, 3), 120, np.uint8)
    asked = []

    def ask(frame, **_kwargs):
        asked.append(frame.shape)
        x = (0.5 + (at - 90) / 66 - (0 if len(asked) == 1 else 0.25)) / 0.75
        if not 0.05 < x < 0.95:
            return {"found": False}
        return {"found": True, "box_2d": [480, int(1000 * x) - 20, 520, int(1000 * x) + 20], "where": "masada"}

    room.analyze_frame = ask
    result = _finder(room, look_pans=[]).find("anahtar")
    assert result["found"] and result["thing"]["pan"] == pytest.approx(at, abs=1)
    assert set(asked) == {(720, 960, 3)} and len(asked) == (2 if at == 110 else 1)


def test_it_tells_what_it_looks_for_only_while_it_looks(memory):
    room = Room({"anahtar": (90, 90)})
    finder, during = _finder(room), []
    look = room.analyze_frame
    room.analyze_frame = lambda *args, **kwargs: (during.append(finder.looking_for), look(*args, **kwargs))[1]
    finder.find("anahtar")
    assert set(during) == {"anahtar"} and finder.looking_for == ""
