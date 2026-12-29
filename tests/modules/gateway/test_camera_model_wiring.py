"""The gateway connects the camera model with the brain, the chat and the ears."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("cv2")

from modules.gateway.services.bootstrap_ai import _wire_camera_model, _wire_multimodal_identity  # noqa: E402
from modules.vlm_bridge.services.model_gate import SCENE  # noqa: E402
from modules.vlm_bridge.services.processor import VisionProcessor  # noqa: E402


@pytest.fixture
def vision():
    return VisionProcessor({"vision_llm": {"enabled": False}})


def test_the_robot_looks_for_itself_only_while_nobody_needs_it(vision):
    mode = {"now": "free"}
    brain = SimpleNamespace(gaze_mode=lambda: mode["now"])
    _wire_camera_model({"vlm_bridge": vision, "autonomy": SimpleNamespace(brain=brain)})
    gate = vision.model_gate
    assert gate.may_look(SCENE)
    mode["now"] = "talk"
    assert not gate.may_look(SCENE)
    mode["now"] = "free"
    vision._follow_active = True
    assert not gate.may_look(SCENE)


def test_the_chat_sees_through_the_camera_module(vision):
    got = {}
    agent = SimpleNamespace(attach_eyes=lambda look, make_way: got.update(look=look, way=make_way))
    _wire_camera_model({"vlm_bridge": vision, "agent_core": agent})
    assert got["look"]()["available"] is False
    got["way"]()
    assert not vision.model_gate.may_look(SCENE)  # somebody asked something


def test_a_face_keeps_proving_who_speaks(vision):
    proofs = []
    resolver = SimpleNamespace(observe_face=lambda person_id, confidence: proofs.append((person_id, confidence)))
    _wire_multimodal_identity({"speaker_id": SimpleNamespace(identity_resolver=resolver), "vlm_bridge": vision})
    for told in vision.people_watch.on_recognised:
        told("Emir", 0.9)
    assert proofs == [("Emir", 0.9)]


@pytest.mark.parametrize(("second_url", "looks"), [("", False), ("http://rented:9000", True)])
def test_the_robots_own_looks_and_lines_wait_until_the_model_is_loaded(vision, second_url, looks):
    """They would hang up long before it is there, and a greeting nobody waited for still went before the first answer."""
    from modules.autonomy.services.companion_lines import CompanionLineGenerator

    warm_up, lines = SimpleNamespace(running=True), CompanionLineGenerator(object())
    vision.vlm_client = SimpleNamespace(base_url="http://pc:11434", second_url=second_url)
    agent = SimpleNamespace(warm_up=warm_up, ollama_base_url="http://pc:11434")
    brain = SimpleNamespace(gaze_mode=lambda: "free", companion_lines=lines)
    _wire_camera_model({"vlm_bridge": vision, "agent_core": agent, "autonomy": SimpleNamespace(brain=brain)})
    assert vision.model_gate.may_look(SCENE) is looks and not lines._llm_allowed()
    warm_up.running = False
    assert vision.model_gate.may_look(SCENE) and lines._llm_allowed()
