from __future__ import annotations

import socket
import time
from pathlib import Path
from typing import Any, Callable, List

import pytest
import yaml

from modules.voice.speech.api import router as speech_api
from modules.voice.speech.services.local_stt import LocalStt
from tests.realtime.sim_gateway import SimGateway

ROOT = Path(__file__).resolve().parents[2]
_LOOPBACK = {"127.0.0.1", "::1", "localhost", None}


def _rewrite(value: Any, base_url: str, data_dir: Path) -> Any:
    """Point the LLM at the simulator and every runtime data file at a temp folder."""
    if isinstance(value, dict):
        return {k: _rewrite(v, base_url, data_dir) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite(v, base_url, data_dir) for v in value]
    if not isinstance(value, str):
        return value
    if ":11434" in value:
        return base_url
    if value.startswith(("data/", "modules/autonomy/data/", "logs/")) and "piper_models" not in value:
        return str(data_dir / Path(value).name)
    return value


@pytest.fixture(autouse=True)
def _no_speech_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real model takes seconds to load; these tests bring their own words."""
    monkeypatch.setattr(LocalStt, "prepare", lambda _self: None)


@pytest.fixture(autouse=True)
def _no_robot_from_another_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gateway mounted by an earlier test stays known to the ears of the process; its body would react, not the simulated one."""
    for told in ("_INTERACTIONS_ENGINE", "_SPEECH_LISTENER", "_VOICE_LISTENER"):
        monkeypatch.setattr(speech_api, told, None)


@pytest.fixture
def loopback_only(monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """Refuse every connection and lookup that would leave this computer."""
    blocked: List[str] = []
    real_connect, real_lookup = socket.socket.connect, socket.getaddrinfo

    def connect(self: socket.socket, address: Any) -> Any:
        if isinstance(address, tuple) and address[0] not in _LOOPBACK:
            blocked.append(str(address[0]))
            raise OSError("blocked by test")
        return real_connect(self, address)

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in _LOOPBACK:
            blocked.append(str(host))
            raise socket.gaierror("blocked by test")
        return real_lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return blocked


@pytest.fixture
def sim() -> Any:
    with SimGateway() as gateway:
        yield gateway


@pytest.fixture
def make_brain(
    sim: SimGateway, loopback_only: List[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Any:
    """Build the real AutonomyBrain with the shipped configuration, wired to the simulator.

    The robot is silent and asleep at night by the real clock; here it is always day unless a test says otherwise.
    """
    from modules.common.config_loader import clear_agent_config_cache
    from modules.common.url_utils import rewrite_loopback_urls

    raw = yaml.safe_load((ROOT / "config" / "agent.yaml").read_text(encoding="utf-8"))
    agent_cfg = tmp_path / "agent.yaml"
    agent_cfg.write_text(yaml.safe_dump(_rewrite(raw, sim.base_url, tmp_path), allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("AGENT_CFG", str(agent_cfg))
    monkeypatch.setenv("SENTRY_GATEWAY_URL", sim.base_url)
    monkeypatch.chdir(tmp_path)
    clear_agent_config_cache()
    brains: List[Any] = []

    def build(**overrides: Any) -> Any:
        from modules.autonomy.config_loader import load_config
        from modules.autonomy.services.brain import AutonomyBrain

        overrides.setdefault("speech_quiet_hours", {"enabled": False})
        overrides.setdefault("behaviors", {"sleep": {"start_hour": 0, "end_hour": 0}})
        cfg = _rewrite(rewrite_loopback_urls(load_config(None, overrides), sim.base_url), sim.base_url, tmp_path)
        brain = AutonomyBrain(cfg)
        brains.append(brain)
        return brain

    yield build
    for brain in brains:
        brain.stop()
    clear_agent_config_cache()


class LoopProbe:
    """Records when each brain pass ends and how long it took."""

    def __init__(self, brain: Any) -> None:
        self.ends: List[float] = []
        self.durations_ms: List[float] = []
        self.thoughts: List[float] = []
        beat, think = brain._beat, brain._think

        def timed_beat() -> None:
            started = time.perf_counter()
            beat()
            self.ends.append(time.perf_counter())
            self.durations_ms.append((self.ends[-1] - started) * 1000.0)

        def timed_think() -> None:
            think()
            self.thoughts.append(time.perf_counter())

        brain._beat, brain._think = timed_beat, timed_think

    def restart(self) -> None:
        """Forget the passes so far; the next numbers describe only what comes now."""
        self.ends, self.durations_ms, self.thoughts = self.ends[-1:], [], []

    def rate_hz(self) -> float:
        span = self.ends[-1] - self.ends[0] if len(self.ends) > 1 else 0.0
        return (len(self.ends) - 1) / span if span else 0.0

    def longest_gap_s(self) -> float:
        """Longest silence of the loop so far, counting one that is still going on."""
        marks = self.ends + [time.perf_counter()]
        return max((b - a for a, b in zip(marks, marks[1:])), default=0.0)


@pytest.fixture
def loop_probe() -> Callable[[Any], LoopProbe]:
    return LoopProbe
