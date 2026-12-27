"""Greeting, sleeping and goal choice, with the shipped configuration."""
from __future__ import annotations

import copy
import time

import pytest

from modules.agent_core.services.runtime.companion_execution_loop import CompanionExecutionLoop
from modules.agent_core.services.runtime.goal_formation import GoalFormationService, need_strengths
from modules.autonomy.services.companion_goal_selector import CompanionGoalSelector
from modules.autonomy.services.needs_engine import CompanionNeedsEngine


@pytest.fixture
def brain(make_brain):
    return make_brain()


@pytest.fixture
def scenes(brain, monkeypatch):
    ran = []
    monkeypatch.setattr(brain, "_run_scene", lambda name, context=None, **_k: ran.append(name) or True)
    monkeypatch.setattr(brain, "_speak_with_mood", lambda text, **_k: ran.append(text))
    return ran


def _watch(brain, monkeypatch, name, start, seconds, every=5):
    """The camera sees `name` every few seconds, and the robot decides what to do about it."""
    for t in range(int(start), int(start + seconds), every):
        monkeypatch.setattr(time, "time", lambda t=t: float(t))
        brain._handle_vision_result({"name": name})
        brain._decide_what_to_do(float(t))


def test_owner_is_welcomed_once_per_return(brain, scenes, monkeypatch):
    owner = brain.owner_cfg["name"]
    t0 = time.time()
    _watch(brain, monkeypatch, owner, t0, 1800)
    assert scenes.count("owner_return") == 1
    assert brain.state["owner_last_seen"] >= t0 + 1790
    _watch(brain, monkeypatch, owner, t0 + 1800 + 60, 60)  # out of view for a minute
    assert scenes.count("owner_return") == 1
    _watch(brain, monkeypatch, owner, t0 + 1920 + 900, 60)  # away for a quarter of an hour
    assert scenes.count("owner_return") == 2


def test_guest_is_greeted_once_while_staying(brain, scenes, monkeypatch):
    monkeypatch.setattr(brain, "_compose_greeting_for_person", lambda name, _r: f"Merhaba {name}")
    _watch(brain, monkeypatch, "Ada", time.time(), 600)
    assert sum(name.startswith("vision_greeting") for name in scenes) == 1


def test_sleep_mode_by_day_sleeps_once_and_wakes_with_the_mode(brain, scenes, monkeypatch, sim):
    monkeypatch.setitem(brain.config["behaviors"], "sleep", {"enabled": True, "start_hour": 0, "end_hour": 0})
    monkeypatch.setattr(brain, "_check_dream_cycle", lambda _now: None)
    mode = {"operational": "sleep"}
    sim.responses["/state/get"] = mode
    for _ in range(20):
        brain._think()
    assert brain.state["is_sleeping"]
    assert scenes == ["sleepy_entry"]
    mode["operational"] = "active"
    brain._check_sleep_cycle(forced=brain._paused_mode() == "sleep")
    assert not brain.state["is_sleeping"]
    assert scenes == ["sleepy_entry", "wake_entry"]


def test_paused_robot_does_nothing_on_its_own(brain, scenes, monkeypatch, sim):
    monkeypatch.setitem(brain.config["behaviors"], "sleep", {"enabled": False})
    sim.responses["/state/get"] = {"operational": "maintenance"}
    monkeypatch.setattr(brain, "_liveliness_tick", lambda _now: pytest.fail("moved while paused"))
    brain._think()
    assert not brain.state["is_sleeping"]


@pytest.mark.parametrize("scores,scale,risk", [
    ({"safety": 100.0, "social": 40.0}, "0..100", 0.0),
    ({"safety": 20.0, "social": 40.0}, "0..100", 0.8),
    ({"safety": 0.9, "social": 0.4}, "0..1_hazard_as_safety", 0.9),
])
def test_safety_is_read_as_risk_whatever_the_scale(scores, scale, risk):
    assert need_strengths({"scores": scores, "scale": scale})["safety"] == pytest.approx(risk)


@pytest.mark.parametrize("fear,frozen", [(0, False), (90, True)])
def test_only_a_frightened_robot_freezes(fear, frozen):
    mood = {"energy": 80, "curiosity": 80, "fear": fear}
    snapshot = CompanionNeedsEngine().tick(now=100.0, last_interaction_ts=60.0, mood_state=mood, needs_state={})
    decision = GoalFormationService().form(snapshot, now=100.0)
    assert (decision.selected_intent == "pause_and_observe") is frozen


def test_forbidden_action_is_not_executed():
    cfg = {"goal_formation": {"enabled": True}}
    snapshot = {
        "scores": {"safety": 100.0, "curiosity": 90.0, "boredom": 80.0, "exploration": 90.0, "energy": 90.0},
        "scale": "0..100", "dominant_need": "curiosity", "recommended_goal": "inspect_environment", "confidence": 0.9,
    }
    free = CompanionGoalSelector(copy.deepcopy(cfg)).select(dict(snapshot), owner_present=True)
    steps = {s["metadata"]["action"]["type"]: s["required_capabilities"][0] for s in free["typed_plan"]["steps"]}
    banned = next(kind for kind in steps if kind != "expression")
    policy = {"privacy": {"enabled": True, "guest_paths": ["guest"], "suppress_action_types": [banned]}}
    plan = CompanionGoalSelector({**cfg, "autonomy_policy": policy}).select(
        {**snapshot, "guest": True}, owner_present=True)

    def executed(goal_plan):
        done = []
        CompanionExecutionLoop().run(
            goal_plan, [], execute_capability=lambda capability, _params=None: done.append(capability) or {"ok": True})
        return done

    assert steps[banned] in executed(free)
    assert steps[banned] not in executed(plan)


@pytest.mark.parametrize("distance", ["2 m", "yakın", "nan", 1.5, "1.5", None])
def test_a_danger_is_noticed_however_the_distance_is_written(brain, monkeypatch, distance):
    scene = {
        "summary": "Bir adam mutfakta duruyor", "hazards": [{"type": "bıçak"}],
        "people": [{"name": "Unknown", "appearance": "mavi gömlek", "distance_m": distance}],
    }
    monkeypatch.setattr(brain, "_get_cached_visual_context", lambda *_a: {"available": True, "context": scene})
    noticed, felt = [], []
    monkeypatch.setattr(brain, "_notice_hazards", lambda hazards, _now: noticed.append(hazards))
    monkeypatch.setattr(brain, "_feed_needs_with_sight", lambda *_a: felt.append(True))
    brain._take_in_scene()
    assert noticed == [scene["hazards"]] and felt == [True]
    (person,) = brain.scene_register.get_scene_state()["people"]
    assert person["distance_m"] == (1.5 if distance in (1.5, "1.5") else None)


def test_a_cup_from_another_computer_is_not_a_visitor(brain, monkeypatch):
    felt, greeted = [], []
    monkeypatch.setattr(brain, "appraise_event", lambda event, **_k: felt.append(event))
    monkeypatch.setattr(brain, "_notice_arrival", lambda name, *_a: greeted.append(name))
    brain._handle_vision_result({"label": "cup", "name": "Unknown", "confidence": 0.9})
    assert felt == [] and greeted == [] and brain._people_in_view_at == {}
    assert "cup" in brain._people_last_seen and "Unknown" not in brain._people_last_seen
    brain._handle_vision_result({"label": "person", "name": "Unknown", "confidence": 0.9})
    assert felt == ["new_person"] and greeted == ["Unknown"]
