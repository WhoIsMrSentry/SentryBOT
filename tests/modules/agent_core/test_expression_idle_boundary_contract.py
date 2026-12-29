from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from modules.agent_core.services.expression_arbiter import ExpressionArbiter
from modules.agent_core.services.idle_behavior import IdleBehaviorSystem


ROOT = Path(__file__).resolve().parents[3]


class _Agent:
    def __init__(self) -> None:
        self.is_busy = False
        self.semantic_calls = []

    def step(self, *args, **kwargs):
        self.semantic_calls.append((args, kwargs))


class _Client:
    def __init__(self) -> None:
        self.neopixel_calls = []

    def set_neopixel(self, *args, **kwargs):
        self.neopixel_calls.append((args, kwargs))
        return {"ok": True}


def _probe_import(module: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-c", f"import importlib; importlib.import_module({module!r})"],
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )


def test_expression_idle_boundary_markers_present():
    import modules.agent_core.services.expression_arbiter as expression_arbiter
    import modules.agent_core.services.idle_behavior as idle_behavior

    assert expression_arbiter.EXPRESSION_IDLE_COMPATIBILITY is True
    assert idle_behavior.EXPRESSION_IDLE_COMPATIBILITY is True
    assert expression_arbiter.EXPRESSION_IDLE_BOUNDARY_ROLE == "agent_core_compat_expression_arbiter"
    assert idle_behavior.EXPRESSION_IDLE_BOUNDARY_ROLE == "agent_core_compat_idle_heartbeat"


def test_light_expression_idle_imports_have_no_runtime_console_side_effect():
    for module in [
        "modules.agent_core.services.expression_arbiter",
        "modules.agent_core.services.idle_behavior",
    ]:
        proc = _probe_import(module)
        assert proc.returncode == 0, (module, proc.stderr)
        assert proc.stdout.strip() == "", (module, proc.stdout)
        assert "Runtime console initialized" not in proc.stdout


def test_expression_arbiter_contract():
    arbiter = ExpressionArbiter()

    assert arbiter.status() == {"lights_owner": "", "oled_owner": ""}

    assert arbiter.claim_lights("owner-a") is True
    assert arbiter.claim_lights("owner-b") is False
    assert arbiter.claim_lights("owner-b", force=True) is True
    assert arbiter.status()["lights_owner"] == "owner-b"

    assert arbiter.claim_oled("oled-a") is True
    assert arbiter.claim_oled("oled-b") is False
    assert arbiter.claim_oled("oled-b", force=True) is True
    assert arbiter.status()["oled_owner"] == "oled-b"

    arbiter.release("owner-a")
    assert arbiter.status()["lights_owner"] == "owner-b"
    assert arbiter.status()["oled_owner"] == "oled-b"

    arbiter.release("owner-b")
    assert arbiter.status()["lights_owner"] == ""
    assert arbiter.status()["oled_owner"] == "oled-b"

    arbiter.release("oled-b")
    assert arbiter.status() == {"lights_owner": "", "oled_owner": ""}


def test_idle_behavior_system_contract_start_stop_without_semantic_idle_decision():
    agent = _Agent()
    client = _Client()
    idle = IdleBehaviorSystem(agent, client=client)

    assert idle.agent is agent
    assert idle.client is client
    assert idle.running is False
    assert idle.thread is None

    idle.start()
    try:
        assert idle.running is True
        assert idle.thread is not None
        assert idle.thread.daemon is True
    finally:
        idle.stop()

    assert idle.running is False
    # The heartbeat loop is time-gated at about 15s. Contract test must not force a semantic idle action.
    time.sleep(0.02)
    assert isinstance(client.neopixel_calls, list)


def test_idle_heartbeat_does_not_run_system1_or_semantic_actions(monkeypatch):
    import modules.agent_core.services.idle_behavior as idle_module

    agent = _Agent()
    agent.system1_engine = type(
        "System1",
        (),
        {"get_telemetry": lambda _self: (_ for _ in ()).throw(AssertionError("must not query System 1"))},
    )()
    client = _Client()
    idle = IdleBehaviorSystem(agent, client=client)
    idle.running = True
    ticks = iter([100.0, 120.0])
    monkeypatch.setattr(idle_module.time, "time", lambda: next(ticks))
    monkeypatch.setattr(idle_module.time, "sleep", lambda _seconds: setattr(idle, "running", False))

    idle._idle_loop()

    assert len(client.neopixel_calls) == 1
    args, kwargs = client.neopixel_calls[0]
    assert args == ("BREATHE",)
    assert kwargs["emotions"] == ["neutral"]
    assert agent.semantic_calls == []


def test_the_heartbeat_follows_its_settings():
    """The resting light breathes by itself; a second breath would paint a neutral colour over the mood."""
    from types import SimpleNamespace

    from modules.agent_core.services.agent_context import AgentContextMixin

    def built(**idle):
        agent = SimpleNamespace(
            config={"idle": idle, "sensor_loop": {"enabled": False}}, world_state=SimpleNamespace(), autonomy_client=None,
            speech_arbiter=SimpleNamespace(), _safe_float=AgentContextMixin._safe_float,
        )
        try:
            AgentContextMixin._init_background_threads(agent)
        except AttributeError:
            pass  # only the first half of the wiring is needed here
        return agent.idle_system

    off = built(enabled=False)
    off.start()
    assert off.running is False
    assert built(enabled=True, breathe_interval_s=4).breathe_interval_s == 4.0
