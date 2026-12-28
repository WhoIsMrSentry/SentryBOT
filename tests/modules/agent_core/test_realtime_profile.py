"""Hızlı, Dengeli, Derin: the buttons of the console really change how the robot answers."""
from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.agent_core.api.profile import get_profile_router
from modules.agent_core.services.realtime_profile import profiles

ROOT = Path(__file__).resolve().parents[3]
SETTINGS = yaml.safe_load((ROOT / "config/agent.yaml").read_text(encoding="utf-8"))["realtime_profile"]
FLAT = {"active": "fast", "fast": {"max_steps": 2}, "normal": {"max_steps": 5}}  # the module's own file writes them like this


@pytest.fixture
def agent():
    router = SimpleNamespace(set_max=lambda number: number)
    return SimpleNamespace(config={"realtime_profile": copy.deepcopy(SETTINGS)}, max_steps=4, chat_num_predict=1, router=router)


def _client(agent):
    app = FastAPI()
    app.include_router(get_profile_router(agent))
    return TestClient(app)


def test_every_button_of_the_page_is_a_profile(agent):
    page = (ROOT / "modules/runtime_console/web/classic.html").read_text(encoding="utf-8")
    buttons = [part.split('"')[0] for part in page.split('data-prof="')[1:]]
    client, steps = _client(agent), []
    for name in buttons:
        said = client.post("/profile/switch", json={"mode": name}).json()
        assert said["ok"] is True and client.get("/profile").json()["active"] == name
        steps.append(agent.max_steps)
    assert len(buttons) == 3 and steps == sorted(set(steps)), "each one thinks longer than the one before"


def test_an_unknown_profile_changes_nothing(agent):
    said = _client(agent).post("/profile/switch", json={"mode": "deep"}).json()
    assert said["ok"] is False and "thorough" in said["error"]
    assert agent.max_steps == 4 and agent.config["realtime_profile"]["active"] == "fast"


def test_both_ways_to_write_them_are_read():
    assert list(profiles({"realtime_profile": FLAT})) == ["fast", "normal"]
    assert list(profiles({"realtime_profile": SETTINGS})) == ["ultra_fast", "fast", "normal", "thorough"]
    assert profiles(None) == profiles({}) == {}
