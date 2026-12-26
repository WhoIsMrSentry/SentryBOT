"""Learning a face: several angles, exactly one face, and nobody can take over the name of the owner."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.vlm_bridge.services.face_manager import FaceManager  # noqa: E402
from modules.vlm_bridge.services.processor import VisionProcessor  # noqa: E402


def _looks(person: int, turn: float) -> np.ndarray:
    """What SFace makes of a face: one direction for each person, a little to the side when they turn the head."""
    vector = np.zeros(128, np.float32)
    vector[person], vector[100 + person] = np.cos(turn), np.sin(turn)
    return vector.reshape(1, -1)


class _Models:
    """YuNet and SFace; a picture is a list of (person, turn, width of the face)."""

    is_available = True

    def detect(self, picture, score_threshold=None, max_width=0):
        return [
            {"bbox": [0, 0, wide, wide], "confidence": 0.9, "raw_face": (person, turn)} for person, turn, wide in picture.faces
        ]

    def extract_feature(self, _picture, raw_face):
        return _looks(*raw_face)


def picture(*faces):
    return SimpleNamespace(faces=[(*face, 100)[:3] for face in faces], size=1)


ADA, EMIR = 1, 2


@pytest.fixture
def faces(tmp_path):
    manager = FaceManager(data_dir=str(tmp_path), social_db=False)
    manager._yunet = manager._sface = _Models()
    return manager


def test_a_glance_from_the_side_fits_after_several_pictures(faces):
    assert faces.learn("Ada", [picture((ADA, turn)) for turn in (0.0, 0.5, 1.0)]) == {"ok": True, "samples": 3}
    name, sure = faces.identify_face_with_score(picture((ADA, 1.4)))
    assert name == "Ada" and sure > 0.9
    assert faces.identify_face_with_score(picture((EMIR, 0.0))) == ("Unknown", 0.0)


def test_only_one_face_may_be_there(faces):
    assert faces.learn("Ada", [picture((ADA, 0.0), (EMIR, 0.0))]) == {"ok": False, "reason": "several_faces"}
    assert faces.learn("Ada", [picture()]) == {"ok": False, "reason": "no_face"}
    assert faces.learn(" ", [picture((ADA, 0.0))]) == {"ok": False, "reason": "no_name"}
    assert faces.known_face_names == []
    assert faces.learn("Ada", [picture((ADA, 0.0), (EMIR, 0.0, 20))])["ok"]  # somebody far behind does not matter


def test_the_faces_survive_a_restart(faces, tmp_path):
    faces.learn("Ada", [picture((ADA, 0.0)), picture((ADA, 0.6))])
    again = FaceManager(data_dir=str(tmp_path), social_db=False)
    again._yunet = again._sface = _Models()
    assert again.identify_face_with_score(picture((ADA, 0.8)))[0] == "Ada"


def test_nobody_takes_over_the_name_of_the_owner(faces):
    vision = VisionProcessor({"vision": {"people": {"enroll_pictures": 2, "enroll_every_s": 0}}, "vision_llm": {"enabled": False}})
    levels = {"Emir": 5, "Ada": 3}
    vision.face_manager = faces
    vision.person_identity = SimpleNamespace(is_owner=lambda name: levels.get(name) == 5)
    shown = {"now": picture((EMIR, 0.0))}
    vision._grab_frame = lambda: shown["now"]
    assert vision.learn_face("Emir")["ok"]
    assert vision.learn_face("Ada") == {"ok": False, "reason": "face_of_owner"}
    shown["now"] = picture((ADA, 0.0))
    assert vision.learn_face("Emir") == {"ok": False, "reason": "other_face"}
    assert vision.learn_face("Ada")["ok"]
    assert faces.identify_face_with_score(shown["now"])[0] == "Ada"
    assert faces.identify_face_with_score(picture((EMIR, 0.0)))[0] == "Emir"
    vision._grab_frame = lambda: None
    assert vision.learn_face("Can")["reason"] == "no_face"


def test_a_misheard_name_can_be_corrected(faces, tmp_path):
    assert faces.learn("Aişe", [picture((ADA, 0.0))])["ok"]
    assert faces.learn("Ayşe", [picture((ADA, 0.1))])["ok"]
    assert faces.known_face_names == ["Ayşe"]
    again = FaceManager(data_dir=str(tmp_path), social_db=False)
    assert again.known_face_names == ["Ayşe"]
    assert faces.learn("ayşe", [picture((ADA, 0.2))])["ok"] and faces.known_face_names == ["Ayşe"]


def test_next_to_somebody_known_the_other_one_is_meant(faces):
    faces.learn("Emir", [picture((EMIR, 0.0))])
    is_owner = "Emir".__eq__
    assert faces.learn("Ada", [picture((EMIR, 0.0), (ADA, 0.0))], is_owner)["ok"]
    assert faces.identify_face_with_score(picture((ADA, 0.0)))[0] == "Ada"
    assert faces.identify_face_with_score(picture((EMIR, 0.0)))[0] == "Emir"
    assert faces.learn("Can", [picture((EMIR, 0.0), (ADA, 0.0))], is_owner)["reason"] == "several_faces"


def test_the_face_leaves_the_database_with_its_wrong_name(tmp_path):
    from modules.cognitive_memory.services.repositories import SocialDb

    db = SocialDb(path=str(tmp_path / "social.sqlite3"))
    try:
        for name in ("Aişe", "Ayşe"):
            manager = FaceManager(data_dir=str(tmp_path), social_db=db)
            manager._yunet = manager._sface = _Models()
            assert manager.learn(name, [picture((ADA, 0.0))])["ok"]
        assert FaceManager(data_dir=str(tmp_path), social_db=db).known_face_names == ["Ayşe"]
    finally:
        db.close()
