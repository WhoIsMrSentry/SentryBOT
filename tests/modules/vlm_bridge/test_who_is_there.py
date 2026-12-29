"""Who is in front of the camera: one list, names only after several looks, and "I see nothing" is not "nobody"."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.vlm_bridge.services.people_watch import PeopleWatch  # noqa: E402
from modules.vlm_bridge.services.processor import VisionProcessor  # noqa: E402
from modules.vlm_bridge.services.scene_text import NOT_SEEING  # noqa: E402

FRAME = np.full((480, 640, 3), 90, np.uint8)
STEP = 0.1  # seconds between two pictures


class Faces:
    """Stands in for YuNet and SFace: the faces that are in the picture and whose they look like."""

    def __init__(self, known=("Emir",)):
        self.known_face_names = list(known)
        self.shown = {}  # x -> what each look says, one after the other
        self.looks = 0

    def show(self, x, *says):
        self.shown[x] = list(says)

    def find_faces(self, _frame, _closely=True):
        return [{"bbox": [x, 100, x + 80, 200], "raw_face": x, "confidence": 0.9} for x in self.shown]

    def identify_face_with_score(self, _frame, raw_face=None):
        self.looks += 1
        says = self.shown[raw_face]
        name = says.pop(0) if len(says) > 1 else says[0]
        return name, 0.0 if name == "Unknown" else 0.8


class World:
    def __init__(self, known=("Emir",), **cfg):
        self.faces, self.told, self.visits, self.now = Faces(known), [], [], 100.0
        people = {"Emir": ("owner", 5), "Ali": ("friend", 3)}

        def record(name):
            relationship, level = people.get(name, ("unknown", 0))
            return SimpleNamespace(
                person_id=name.lower(), relationship=relationship, recognition_level=level, seen_count=4)

        identity = SimpleNamespace(recognize=lambda name, confidence, visit: self.visits.append((name, visit)) or record(name), get_person=record)
        self.watch = PeopleWatch(
            cfg, faces=self.faces, identity=identity, publish=lambda event, data: self.told.append((event, data["name"])))

    def run(self, seconds):
        for _ in range(round(seconds / STEP)):
            self.now += STEP
            self.results = self.watch.look(FRAME, now=self.now)
        return self

    def names(self):
        return [r["name"] for r in self.watch.results(self.now)]


def test_looking_aside_is_not_another_visit():
    world = World()
    for away_s in (0, 10, 400):  # just there, turned round, was away
        world.faces.shown.clear()
        world.run(away_s)
        world.faces.show(200, "Emir")
        world.run(2)
    assert world.visits == [("Emir", True), ("Emir", False), ("Emir", True)]


def test_the_owner_is_greeted_once_and_not_again_after_a_short_gap():
    world = World()
    world.faces.show(200, "Emir")
    world.run(2)
    assert world.told == [("person_seen", "Emir"), ("owner_seen", "Emir")]
    world.faces.shown.clear()
    world.run(1)
    assert world.names() == ["Emir"]  # looked aside: still there
    world.faces.show(220, "Emir")
    world.run(2)
    assert len(world.told) == 2
    world.faces.shown.clear()
    world.run(3)
    assert world.told[2:] == [("person_lost", "Emir")] and world.names() == []


def test_a_stranger_never_gets_a_name_from_one_wrong_look():
    world = World()
    world.faces.show(200, "Unknown", "Emir", "Unknown")
    world.run(0.2)
    assert "Emir" not in world.names()
    world.run(20)
    assert world.names() == ["Unknown"] and world.told == [("person_seen", "Unknown")]


def test_a_known_face_keeps_its_name_through_one_bad_look():
    world = World()
    world.faces.show(200, "Emir", "Emir", "Emir", "Unknown", "Emir")
    world.run(20)
    assert world.names() == ["Emir"]
    assert [event for event, _name in world.told] == ["person_seen", "owner_seen"]


def test_the_next_person_does_not_inherit_the_clothes_and_age_of_the_last():
    world = World()
    world.faces.show(200, "Emir")
    world.run(2)
    (emir,) = world.watch.list.here(world.now)
    world.watch.described(emir, {"age_range": "20-30", "clothes": "mavi gömlek", "emotion": "joy"}, world.now)
    assert world.watch.not_described(world.now) is None
    world.faces.show(210, "Unknown")
    del world.faces.shown[200]
    world.run(12)
    (stranger,) = world.watch.results(world.now)
    assert (stranger["name"], stranger["age_range"], stranger["clothes"]) == ("Unknown", "", "")
    assert world.watch.not_described(world.now) is not None  # so the model is asked about them


def test_two_people_are_told_apart_and_keep_their_numbers():
    world = World(known=("Emir", "Ali"))
    world.faces.show(100, "Emir")
    world.faces.show(400, "Ali")
    world.run(2)
    numbers = {r["name"]: r["track_id"] for r in world.results}
    for step in range(10):  # they walk towards each other
        world.faces.shown = {100 + 9 * step: ["Emir"], 400 - 9 * step: ["Ali"]}
        world.run(STEP)
    assert {r["name"]: r["track_id"] for r in world.results} == numbers and len(numbers) == 2


def test_recognising_is_rare_once_it_knows_who_it_is():
    world = World()
    world.faces.show(200, "Emir")
    world.run(10)
    assert world.faces.looks <= 8  # 100 pictures


def test_a_far_face_is_somebody_but_not_named():
    world = World(min_face_px=120)
    world.faces.show(200, "Emir")
    world.run(2)
    assert world.names() == ["Unknown"] and world.faces.looks == 0


def test_a_switched_off_camera_is_not_an_empty_room():
    world = World()
    world.faces.show(200, "Emir")
    world.run(2)
    world.watch.camera_off()
    world.watch.list.pop_gone(world.now + 60)
    assert world.names() == [] and ("person_lost", "Emir") not in world.told


@pytest.fixture
def vision():
    return VisionProcessor({"vision": {"camera_off_after_s": 0.6}, "vision_llm": {"enabled": False}})


def test_without_the_camera_chip_a_person_is_found_in_the_picture(vision):
    """Phase 6: the picture alone is enough, no detections from the IMX500."""
    faces = Faces()
    faces.show(200, "Emir")
    vision.people_watch.faces = faces
    assert not vision._onsensor_active()
    for _ in range(4):
        vision._note_frame(FRAME)
        vision._take_in(FRAME)
    assert [r["name"] for r in vision.latest_results] == ["Emir"]
    assert "Emir" in vision.get_latest_visual_context()["text"]


def test_no_pictures_means_it_does_not_see(vision):
    from modules.vlm_bridge.api.config_routes import latest_context

    assert latest_context(vision) == {"available": False, "context": None, "reason": "camera_off", "text": NOT_SEEING}
    vision._take_in(FRAME)
    vision._note_frame(FRAME)  # after the looking, which takes longer than a picture stays fresh on a busy computer
    assert "kimse" in latest_context(vision)["text"]  # it sees, and there is nobody
    assert vision._grab_frame() is not None
    time.sleep(0.7)
    vision._capture_thread = SimpleNamespace(is_alive=lambda: True)  # the camera hangs
    assert vision._grab_frame() is None
    assert latest_context(vision)["text"] == NOT_SEEING
