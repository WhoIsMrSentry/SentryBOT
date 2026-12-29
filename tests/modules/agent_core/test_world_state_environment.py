"""WorldState continuous environment perception fields."""

from __future__ import annotations

from modules.agent_core.services.world_state import WorldState


def test_update_scene_accepts_cache_envelope():
    ws = WorldState()
    ws.update_scene(
        {
            "available": True,
            "context": {
                "summary": "a person sits at a desk with a laptop",
                "objects": [{"label": "laptop"}, {"label": "cup"}],
                "hazards": [],
                "people": [{"name": "Emir", "recognition_level": 6}, {"name": "Unknown"}],
                "importance_score": 0.55,
                "timestamp": "2026-05-31T10:00:00",
            },
        }
    )
    env = ws.environment
    assert "laptop" in env["objects"]
    assert env["people_present"] == ["Emir"]  # Unknown filtered out
    assert env["importance"] == 0.55
    assert "desk" in env["text"]


def test_update_scene_accepts_raw_context():
    ws = WorldState()
    ws.update_scene({"summary": "empty hallway", "objects": [], "people": [], "hazards": []})
    assert ws.environment["text"] == "empty hallway"


def test_the_prompt_carries_one_text_about_the_camera():
    ws = WorldState()
    ws.update_scene({
        "available": True, "text": "Kamerada 1 kişi var. Emir, solda.",
        "context": {"summary": "kitchen", "objects": [{"label": "kettle"}], "people": [{"name": "Emir"}]},
    })
    injected = ws.inject_world_state("hello")
    assert injected.count("Emir") == 1 and "Your camera, 0 s ago" in injected
    assert "kettle" not in injected and "person_detected" not in injected  # the text tells everything already


def test_a_camera_that_is_off_is_told_to_the_model():
    ws = WorldState()
    ws.update_scene({"available": True, "context": {"summary": "Emir at the desk", "people": [{"name": "Emir"}]}})
    ws.update_scene({"available": False, "context": None, "text": "Kamera kapalı; robot hiçbir şey görmüyor."})
    assert "Kamera kapalı" in ws.inject_world_state("") and "Emir" not in ws.inject_world_state("")


def test_the_camera_module_in_the_same_process_is_asked_when_the_scene_is_needed():
    ws, looks = WorldState(), []
    ws.look = lambda: looks.append(1) or {"available": True, "text": f"Bakış {len(looks)}", "context": {}}
    assert "Bakış 1" in ws.inject_world_state("") and "Bakış 2" in ws.inject_world_state("")

    def broken():
        raise RuntimeError("camera")

    ws.look = broken
    assert "Bakış 2" in ws.inject_world_state("")  # the last one, with its age


def test_inject_world_state_omits_environment_when_idle():
    ws = WorldState()
    injected = ws.inject_world_state("hello")
    assert "camera" not in injected


def test_only_what_is_known_is_told_to_the_model():
    ws = WorldState()
    told = ws.inject_world_state("")
    assert not any(word in told for word in ("cm in front", "moving", "here:", "card", "movement", "speaking", "None", "{"))
    ws.update_state({"distance_front_cm": 40, "is_moving": True, "location": "mutfak", "last_rfid": "A1", "speaker": "Ayşe",
                     "battery_percent": 63.4, "last_action_feedback": "stalled", "system1_last_ms": 0.3})
    told = ws.inject_world_state("")
    assert all(word in told for word in ("40 cm in front", "moving", "mutfak", "A1", "Ayşe is speaking", "63%", "stalled"))
    assert "system1" not in told


def test_update_system1_state_publishes_compact_decision():
    from types import SimpleNamespace

    ws = WorldState()
    ws.update_system1_state(SimpleNamespace(
        target_module="neopixel",
        urgency_score=1.25,
        affective_event="user_praise",
        is_direct_command=True,
        inference_ms=24.5,
    ))

    state = ws.get_state()
    assert state["system1_last_target"] == "neopixel"
    assert state["system1_last_urgency"] == 1.25
    assert state["system1_last_affect"] == "user_praise"
    assert state["system1_last_direct"] is True
    assert state["system1_last_ms"] == 24.5
