"""A setting that is saved for a module takes effect, although config/agent.yaml lies over the module's own file."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.common.config_loader import resolve_agent_cfg_path
from modules.system_control.config_center.api import write
from modules.system_control.config_center.api.router import get_router
from modules.system_control.config_center.services.agent_yaml import flat, follow, replace_values

_AGENT = """# the robot
eye:
  speed: 30          # pictures a second
  name: "left"

  sees:
  - cat
  - dog   # and foxes

  # how big
  size: {width: 4, height: 3}
  empty:
ear:
  speed: 30
"""


@pytest.mark.parametrize("path,value,line", [
    ("speed", 12, "  speed: 12          # pictures a second"),
    ("name", "sağ: göz", "  name: 'sağ: göz'"),
    ("size.width", 5, "  size: {width: 5, height: 3}"),
    ("sees", ["fox"], "  sees: [fox]   # and foxes"),
    ("empty", True, "  empty: true"),
])
def test_only_the_value_is_changed(path: str, value: Any, line: str) -> None:
    text = replace_values(_AGENT, "eye", {path: value})
    assert flat(yaml.safe_load(text)["eye"])[path] == value and line in text
    assert flat(yaml.safe_load(text)) == {**flat(yaml.safe_load(_AGENT)), f"eye.{path}": value}
    assert text.count("#") == _AGENT.count("#")


def test_every_value_of_the_real_file_can_be_changed() -> None:
    text = resolve_agent_cfg_path().read_text(encoding="utf-8")
    whole = yaml.safe_load(text)
    for section in ("camera", "vlm_bridge", "speak", "speech", "wakeword"):
        now = flat(whole[section])
        changed = replace_values(text, section, {path: [7] if isinstance(value, list) else 7 for path, value in now.items()})
        assert set(map(str, flat(yaml.safe_load(changed)[section]).values())) <= {"7", "[7]"}
        assert {k: v for k, v in yaml.safe_load(changed).items() if k != section} == {k: v for k, v in whole.items() if k != section}


def test_what_nobody_touched_stays_and_is_told(tmp_path: Path) -> None:
    agent = tmp_path / "agent.yaml"
    agent.write_text(_AGENT, encoding="utf-8")
    text, changed, others = follow(agent, "eye", {"speed": 10, "name": "right"}, {"speed": 15, "name": "right"})
    assert yaml.safe_load(text)["eye"]["speed"] == 15 and yaml.safe_load(text)["eye"]["name"] == "left"
    assert (changed, others) == (["speed"], ["name"])
    assert follow(agent, "nose", {}, {"speed": 1}) == ("", [], [])
    # agent.yaml began as the file of agent_core: its settings stand there without a name around them
    assert follow(agent, "agent_core", {"ear": {"speed": 30}}, {"ear": {"speed": 5}})[1] == ["ear.speed"]


def test_a_saved_setting_reaches_the_file_that_counts(tmp_path: Path, monkeypatch: Any) -> None:
    agent, own = tmp_path / "agent.yaml", tmp_path / "eye.yml"
    agent.write_text(_AGENT, encoding="utf-8")
    own.write_text("speed: 30\nzoom: 1\n", encoding="utf-8")
    monkeypatch.setattr(write, "resolve_module_config_path", lambda *_a, **_k: (own, None))
    app = FastAPI()
    app.include_router(get_router({"modules": [{"name": "eye", "path": "eye.yml"}]}, agent_file=agent))
    client = TestClient(app)

    answer = client.put("/config/set", params={"module": "eye"}, content="speed: 12\nzoom: 2\n", headers={"content-type": "text/plain"}).json()
    assert answer["agent_yaml"] == {"changed": ["speed"], "says_otherwise": []}
    assert yaml.safe_load(agent.read_text(encoding="utf-8"))["eye"]["speed"] == 12
    assert len(list(tmp_path.glob("agent.yaml.bak-*"))) == 1

    assert client.post("/config/rollback", params={"module": "eye"}).json()["agent_yaml"]["changed"] == ["speed"]
    assert agent.read_text(encoding="utf-8") == _AGENT  # to the letter
    assert own.read_text(encoding="utf-8") == "speed: 30\nzoom: 1\n"


def test_nothing_is_saved_when_the_big_file_cannot_be_changed_safely(tmp_path: Path, monkeypatch: Any) -> None:
    agent, own = tmp_path / "agent.yaml", tmp_path / "eye.yml"
    agent.write_text("eye:\n  a.b: 1\n", encoding="utf-8")
    own.write_text("a.b: 1\n", encoding="utf-8")
    monkeypatch.setattr(write, "resolve_module_config_path", lambda *_a, **_k: (own, None))
    app = FastAPI()
    app.include_router(get_router({"modules": []}, agent_file=agent))
    answer = TestClient(app).put("/config/set", params={"module": "eye"}, content="a.b: 2\n", headers={"content-type": "text/plain"})
    assert answer.status_code == 409 and "a.b" in answer.text
    assert own.read_text(encoding="utf-8") == "a.b: 1\n" and agent.read_text(encoding="utf-8") == "eye:\n  a.b: 1\n"
