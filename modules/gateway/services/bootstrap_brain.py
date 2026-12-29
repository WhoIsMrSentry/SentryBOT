"""Direct calls between the brain and its neighbours in the gateway process.

Over loopback HTTP every look, word and command costs a server thread and 10-20 ms. Each route here
returns exactly what its HTTP twin returns, because both call the same function.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Callable, Dict, Tuple

logger = logging.getLogger("gateway.bootstrap.brain")

Routes = Dict[Tuple[str, str], Callable[[dict, dict], Any]]


def _state_routes(started: Dict[str, object], brain: Any) -> Routes:
    store: Any = started.get("state_manager")
    if not callable(getattr(store, "get", None)) or not callable(getattr(store, "subscribe", None)):
        return {}
    store.subscribe(lambda key, _value: brain.wake() if key == "operational" else None)
    return {("state_manager", "/get"): lambda _body, _params: store.get()}


def _speech_routes(started: Dict[str, object], brain: Any) -> Routes:
    speech = started.get("speech")
    if speech is None or not hasattr(speech, "last_angle"):
        return {}
    from modules.voice.speech.api.router import set_speech_listener, sound_direction

    set_speech_listener(brain.hear, on_voice=getattr(brain, "someone_talks", None))
    brain.speech_is_pushed = True
    return {("speech", "/direction"): lambda _body, _params: sound_direction(speech)}


def _interaction_routes(started: Dict[str, object], _brain: Any) -> Routes:
    engine: Any = started.get("interactions")
    if not callable(getattr(engine, "push_event", None)):
        return {}

    def push(body: dict, _params: dict) -> dict:
        engine.push_event(str(body.get("type") or "").strip(), body.get("data"))
        return {"ok": True}

    return {("interactions", "/event"): push}


def _agent_routes(started: Dict[str, object], _brain: Any) -> Routes:
    agent = started.get("agent_core")
    if getattr(agent, "action_arbiter", None) is None:
        return {}
    from modules.agent_core.api.actions import push_event, queue_action

    return {
        ("agent_core", "/actions/queue"): lambda body, _params: queue_action(agent, body),
        ("agent_core", "/events"): lambda body, _params: push_event(agent, body),
    }


def _vision_routes(started: Dict[str, object], _brain: Any) -> Routes:
    processor: Any = started.get("vlm_bridge")
    if not hasattr(processor, "latest_results") or not hasattr(processor, "has_vision_context"):
        return {}
    from modules.vlm_bridge.api.config_routes import latest_context, latest_results

    def person(_body: dict, params: dict) -> dict:
        name = str(params.get("person") or "")
        return {"person": name, "record": copy.deepcopy(processor.memory.get_person(name))}

    return {
        ("vlm", "/results/latest"): lambda _b, params: copy.deepcopy(latest_results(processor, **params)),
        ("vlm", "/context/latest"): lambda _b, _p: copy.deepcopy(latest_context(processor)),
        ("vlm", "/memory/person"): person,
    }


def _arduino_routes(started: Dict[str, object], _brain: Any) -> Routes:
    arduino: Any = started.get("arduino")
    if not callable(getattr(arduino, "request", None)):
        return {}
    from modules.arduino_serial.contract import validate_arduino_payload

    def request(body: dict, params: dict) -> dict:
        problem = validate_arduino_payload(body)
        if problem:
            raise ValueError(problem)
        return {"ok": True, "resp": arduino.request(body, timeout=params.get("timeout"))}

    return {("arduino", "/request"): request}


def _wire_brain_neighbours(started: Dict[str, object]) -> None:
    """Connect the brain to every neighbour that runs in this process; the rest stays on HTTP."""
    brain: Any = getattr(started.get("autonomy"), "brain", None)
    attach = getattr(getattr(brain, "client", None), "attach_local", None)
    if not callable(attach):
        return
    routes: Routes = {}
    for connect in (
        _state_routes,
        _speech_routes,
        _interaction_routes,
        _agent_routes,
        _vision_routes,
        _arduino_routes,
    ):
        try:
            routes.update(connect(started, brain))
        except Exception as exc:
            logger.warning("brain stays on HTTP for %s: %s", connect.__name__.strip("_"), exc)
    attach(routes)
    logger.info("brain calls %d neighbour routes directly", len(routes))
