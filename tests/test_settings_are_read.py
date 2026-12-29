"""A line in a settings file that nothing reads misleads whoever changes it. The robot had a whole file of them."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator, Tuple

import pytest
import yaml

from modules.agent_core.config_loader import load_config as load_agent_core
from modules.agent_core.services.realtime_profile import profiles, switch
from modules.ai_provider.config_loader import load_config as load_ai_provider

_ROOT = Path(__file__).resolve().parents[1]
_FILES = sorted([*_ROOT.glob("modules/**/config/config.yml"), _ROOT / "config" / "agent.yaml"])
# Names that the code puts together or that are names of things, not of settings.
_NOT_A_SETTING = re.compile(
    r"^module_levels\.|^reminders\.say\.|\.capability_gate\.|\.signals\.|\.weights\.|^provider_truth\.|^environment\."
)


def _settings(doc: Any, path: Tuple[str, ...] = ()) -> Iterator[Tuple[str, ...]]:
    for key, value in doc.items() if isinstance(doc, dict) else ():
        if isinstance(value, dict) and value:
            yield from _settings(value, (*path, str(key)))
        else:
            yield (*path, str(key))


@pytest.fixture(scope="module")
def words() -> set[str]:
    found: set[str] = set()
    places = [_ROOT.glob("*.py"), *(
        (_ROOT / part).rglob(kind)
        for part in ("modules", "services", "scripts", "tools", "deploy") for kind in ("*.py", "*.js", "*.html", "*.sh")
    )]
    for file in (file for place in places for file in place if "venv" not in file.parts):
        found.update(re.findall(r"[A-Za-z_]\w*", file.read_text(encoding="utf-8", errors="ignore")))
    return found


@pytest.mark.parametrize("file", _FILES, ids=lambda file: file.relative_to(_ROOT).as_posix())
def test_every_setting_is_read_somewhere(file: Path, words: set[str]) -> None:
    names = [path for path in _settings(yaml.safe_load(file.read_text(encoding="utf-8"))) if re.fullmatch(r"[A-Za-z_]\w*", path[-1])]
    unread = [".".join(path) for path in names if path[-1] not in words and not _NOT_A_SETTING.search(".".join(path))]
    assert not unread, f"nothing reads these: {unread}"


def test_the_own_files_of_the_brain_and_of_the_language_model_count() -> None:
    own = yaml.safe_load((_ROOT / "modules/agent_core/config/config.yml").read_text(encoding="utf-8"))
    now = load_agent_core()
    assert {name: now[name] for name in ("agent_runtime", "action_arbiter", "speech_arbiter", "expression_lease")} == {
        name: own[name] for name in ("agent_runtime", "action_arbiter", "speech_arbiter", "expression_lease")
    }
    assert load_ai_provider()["ollama"]["num_predict"] == 4096  # it was 100: long answers broke off


def test_every_value_of_a_speed_profile_is_applied() -> None:
    class Agent:
        config = load_agent_core()
        router = type("Router", (), {"set_max": staticmethod(int)})()

    for name, values in profiles(Agent.config).items():
        assert switch(Agent(), name)["applied"] == values
