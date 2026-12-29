# --- SentryBOT memory/world boundary contract ---
MEMORY_WORLD_COMPATIBILITY = True
MEMORY_WORLD_BOUNDARY_ROLE = 'agent_core_compat_world_state'
MEMORY_WORLD_RUNTIME_OWNER = 'modules.cognitive_memory.services.world_memory'
MEMORY_WORLD_BOUNDARY_REASON = 'WorldState is still used by AgentOrchestrator, ToolRegistry, SensorFeedbackLoop, and /world_state endpoint; keep as compatibility state surface.'
# --- End SentryBOT memory/world boundary contract ---

import logging
import time
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from modules.common.failure_log import note_failure

logger = logging.getLogger("agent.world")


def _epoch(timestamp: Any) -> float:
    """Capture time of a scene; an unreadable timestamp counts as captured now."""
    try:
        return datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return time.time()


def _labels(items: Any, limit: int) -> list[str]:
    return [
        str(i.get("label") or i.get("type") or i) if isinstance(i, dict) else str(i) for i in (items or [])
    ][:limit]


def _clock(now: datetime) -> str:
    """A sentence and not a field among many: the model asked its sensors for the time instead of reading it."""
    part = next(name for until, name in ((6, "night"), (12, "morning"), (18, "afternoon"), (22, "evening"), (24, "night")) if now.hour < until)
    return f"It is {now:%H:%M} now, {now:%A} {now:%Y-%m-%d}, {part}."


def _body_now(state: Dict[str, Any]) -> list[str]:
    distance, battery, place = state.get("distance_front_cm"), state.get("battery_percent"), state.get("location")
    feedback, card = str(state.get("last_action_feedback") or ""), state.get("last_rfid")
    return [line for known, line in (
        (state.get("speaker"), f"{state.get('speaker')} is speaking to you."),
        (True, "Your battery level is unknown." if battery is None else f"Your battery is at {float(battery):.0f}%."),
        (isinstance(distance, (int, float)) and distance > 0, f"Something is {distance} cm in front of you."),
        (state.get("is_moving"), "You are moving."),
        (place and place != "unknown", f"You are here: {place}."),
        (card, f"The last card you read: {card}."),
        (feedback not in ("", "None"), f"Your last movement: {feedback}"),
    ) if known]


class WorldState:
    """
    Maintains the real-time context of the robot.
    Added Chrono-awareness, Location mapping, and Action Outcome handling.
    """
    scene_max_age_s = 45.0  # set from sensor_loop.scene_max_age_s
    look: Optional[Callable[[], Dict[str, Any]]] = None  # asks the camera module directly when the scene is needed
    waits_for: Optional[Callable[[], list[str]]] = None  # the standing tasks and what has come of them, in words

    def __init__(self):
        import threading as _threading

        self._state_lock = _threading.RLock()
        self.state: Dict[str, Any] = {
            "distance_front_cm": -1,
            "battery_percent": None,  # unknown until the power board reports a level
            "last_rfid": None,
            "is_moving": False,
            "location": "unknown",
            "last_action_feedback": "None" # Success or motor stall errors
        }
        # What the camera module last told.
        self.environment: Dict[str, Any] = {
            "text": "",
            "objects": [],
            "hazards": [],
            "people_present": [],
            "importance": 0.0,
            "updated_at": "",
        }
        
    def update_state(self, updates: Dict[str, Any]):
        with self._state_lock:
            self.state.update(updates)

    def update_scene(self, context: Dict[str, Any]) -> None:
        """Take over what the camera module tells: ``{"available", "context", "text"}``, or a context alone."""
        if not isinstance(context, dict):
            return
        inside = context.get("context") if "available" in context or "context" in context else context
        ctx = inside if isinstance(inside, dict) else {}
        text = str(context.get("text") or ctx.get("text") or ctx.get("summary") or "")
        if not text and not ctx:
            return
        names = [str(p.get("name") or "").strip() for p in ctx.get("people") or [] if isinstance(p, dict)]
        environment = {
            "text": text,
            "objects": _labels(ctx.get("objects"), 8),
            "hazards": _labels(ctx.get("hazards"), 5),
            "strangers": sum(1 for name in names if name.lower() in ("", "unknown")),
            "people_present": [name for name in names if name and name.lower() != "unknown"][:6],
            "importance": float(ctx.get("importance_score", 0.0) or 0.0),
            "updated_at": str(ctx.get("timestamp", "") or datetime.now().isoformat()),
        }
        with self._state_lock:
            self.environment = environment

    def current_environment(self) -> Dict[str, Any]:
        """The scene now, or the last one with its age; {} when there is none or it is too old to call "now"."""
        if self.look is not None:
            try:
                self.update_scene(self.look())
            except Exception as exc:
                note_failure("looking through the camera", exc, logger)
        with self._state_lock:
            env = dict(self.environment)
        if not env["text"]:
            return {}
        age_s = max(0.0, time.time() - _epoch(env["updated_at"]))
        return {**env, "age_s": round(age_s)} if age_s <= self.scene_max_age_s else {}

    def update_system1_state(self, decision: Any) -> None:
        """Publish a compact snapshot of the latest System 1 decision."""
        if decision is None:
            return
        try:
            snapshot = {
                "system1_last_target": str(getattr(decision, "target_module", "") or ""),
                "system1_last_urgency": float(getattr(decision, "urgency_score", 0.0) or 0.0),
                "system1_last_affect": str(getattr(decision, "affective_event", "neutral") or "neutral"),
                "system1_last_direct": bool(getattr(decision, "is_direct_command", False)),
                "system1_last_ms": float(getattr(decision, "inference_ms", 0.0) or 0.0),
            }
        except (TypeError, ValueError):
            return
        self.update_state(snapshot)
        
    def set_action_feedback(self, feedback: str):
        with self._state_lock:
            self.state["last_action_feedback"] = feedback

    def get_state(self) -> Dict[str, Any]:
        # Copy under lock: readers never see partial updates (R8).
        with self._state_lock:
            return dict(self.state)
        
    def inject_world_state(self, base_prompt: str) -> str:
        """What is true right now, as sentences; what nobody measures is left out."""
        state, scene = self.get_state(), self.current_environment()
        # One text says what the camera shows; an old picture is never sold as the present.
        told = [_clock(datetime.now()), *_body_now(state)]
        told += self.waits_for() if self.waits_for is not None else []
        if scene:
            told.append(f"Your camera, {scene['age_s']} s ago: {scene['text']}")
        return f"{base_prompt}\n\n[SYSTEM WORLD STATE]\n" + "\n".join(told) + "\n"

