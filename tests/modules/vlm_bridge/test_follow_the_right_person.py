"""The head stays on the person who was asked for, not on whoever is first in the list."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.gateway.services.bootstrap_ai import _wire_owner_name  # noqa: E402
from modules.vlm_bridge.services.person_identity import PersonIdentityManager  # noqa: E402
from modules.vlm_bridge.services.processor_follow import ProcessorFollowMixin  # noqa: E402
from modules.vlm_bridge.services.processor_identity import ProcessorIdentityMixin  # noqa: E402

FRAME = np.zeros((480, 640, 3), np.uint8)


class _Vision(ProcessorIdentityMixin, ProcessorFollowMixin):
    """The follow part of VisionProcessor with people instead of a camera."""

    def __init__(self, people, faces=()):
        self._follow_cfg = {"track_interval_s": 0.0}
        self.processing_mode, self._camera_hardware_available = "remote", True
        self.event_bus = self.head_arbiter = None
        self.person_identity, self.face_manager = people, SimpleNamespace(known_face_names=list(faces))
        self.latest_results, self.looks_at = [], []
        self._onsensor_bus, self._follow_last_track_ts = None, 0.0
        self.stop_follow()

    def _move_head(self, pan, tilt, source, priority, smooth=True):
        self.looks_at.append(("right" if pan > 90 else "left", source))
        return {"ok": True}

    def _sweep_on_target_lost(self):
        self.looks_at.append("searches")

    def sees(self, *people):
        self.latest_results = list(people)
        self._follow_in(FRAME, self.latest_results)
        return self.looks_at[-1]


def _person(name, x, track_id, level=0):
    return {"label": "person", "name": name, "track_id": track_id, "recognition_level": level, "bbox": [x, 100, x + 80, 200]}


@pytest.fixture
def people(tmp_path):
    manager = PersonIdentityManager(store_path=str(tmp_path / "people.json"), social_db=False)
    manager.owner_is_called("Emir", "Patron")
    return manager


def test_the_owner_is_followed_and_not_the_first_person(people):
    vision = _Vision(people, faces=["Ayşe", "Emir"])
    said = vision.start_follow("owner")
    assert (said["ok"], said["target"], said["owner"], said["in_view"]) == (True, "Emir", True, False)
    guest, owner = _person("Ayşe", 20, 1), _person("Emir", 500, 2, level=5)
    assert vision.sees(guest) == "searches"  # somebody else is no reason to look at them
    assert vision.sees(guest, owner) == ("right", "owner_follow")
    assert vision.follow_status()["in_view"] is True
    assert vision.sees(guest, {**owner, "name": "Unknown", "recognition_level": 0}) == ("right", "owner_follow")
    assert vision.sees(guest, _person("Ali", 500, 2)) == "searches"  # it was somebody else after all


def test_a_guest_is_followed_by_name_and_a_stranger_is_refused(people):
    vision = _Vision(people, faces=["Ayşe"])
    assert vision.start_follow("ayşe")["target"] == "Ayşe"
    assert vision.sees(_person("Emir", 20, 1, level=5), _person("Ayşe", 500, 2)) == ("right", "active_speaker")
    refused = vision.start_follow("Mehmet")
    assert (refused["ok"], refused["error"]) == (False, "face_unknown")
    assert vision.follow_status()["target"] == "Ayşe"  # a refusal changes nothing


def test_without_a_name_the_nearest_person_is_kept(people):
    vision = _Vision(people)
    said = vision.start_follow("owner")  # nobody has shown the owner's face
    assert said["ok"] and said["target"] is None and said["note"] == "owner_face_unknown"
    near, other = _person("Unknown", 500, 7), _person("Unknown", 20, 8)
    assert vision.sees(near, other)[0] == "right"
    assert vision.sees(other, near)[0] == "right"  # somebody else came nearer
    assert vision.sees(other)[0] == "left"  # the first one left
    vision.stop_follow()
    assert vision.follow_status()["active"] is False


def test_the_settings_say_who_the_owner_is(people):
    people.recognize("patron")
    assert people.get_owner().name == "patron" and people.is_owner("EMIR") and not people.is_owner("Ayşe")
    people.remember_person("Ayşe", relationship="friend")
    brain = SimpleNamespace(owner_cfg={"enabled": True, "name": "Ayşe"})
    _wire_owner_name({"autonomy": SimpleNamespace(brain=brain), "vlm_bridge": SimpleNamespace(person_identity=people)})
    assert people.get_person("Ayşe").recognition_level == 5
    for nothing_to_say in ({}, {"autonomy": SimpleNamespace(brain=None)}, {"vlm_bridge": SimpleNamespace(person_identity=people)}):
        _wire_owner_name(nothing_to_say)
    assert people.is_owner("Ayşe")
