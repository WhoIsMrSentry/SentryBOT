from __future__ import annotations

import copy
from dataclasses import asdict, is_dataclass
import logging
import threading
import time
from typing import Any

from modules.common.failure_log import note_failure

from .brain_init import BrainInitMixin
from .brain_lanes import SenseLoop, offload
from .brain_pulse import turn_stages_ms
from .brain_parts import (
    AnimationSupportMixin,
    BatteryMixin,
    CapabilityHealthMixin,
    CompanionScenarioMixin,
    DecisionMixin,
    EmotionSyncMixin,
    InitiativeMixin,
    NavigationTopomapMixin,
    OwnerGuardMixin,
    PerceptionContextMixin,
    ResponseTagMixin,
    SceneMixin,
    ShutdownMixin,
    SpeechReactMixin,
    TimelineMixin,
    VisionMixin,
    VocalMixin,
    WorldMemoryMixin,
)

logger = logging.getLogger("autonomy")

_LOOP_THREAD = "autonomy_brain"
_PERSON_EVENTS = frozenset({"person_seen", "owner_seen", "new_person"})
_SCENE_EVENTS = frozenset({"scene_changed", "hazard_detected"})
_PAUSED_OPERATIONAL = frozenset({"sleep", "maintenance", "paused", "off", "shutdown", "resting"})


class AutonomyBrain(
    BrainInitMixin,
    AnimationSupportMixin,
    BatteryMixin,
    CapabilityHealthMixin,
    CompanionScenarioMixin,
    DecisionMixin,
    EmotionSyncMixin,
    InitiativeMixin,
    NavigationTopomapMixin,
    OwnerGuardMixin,
    PerceptionContextMixin,
    ResponseTagMixin,
    SceneMixin,
    ShutdownMixin,
    SpeechReactMixin,
    TimelineMixin,
    VisionMixin,
    VocalMixin,
    WorldMemoryMixin,
):
    """Proactive life-loop planner. Agent_core orchestrates one LLM turn; this class owns whether to act."""

    def __init__(self, config: dict[str, Any]):
        self._init_components(config)

    def start(self) -> None:
        if self.running:
            return
        self._stopped_once = False
        self.running = True

        auto_select_persona = bool(self.config.get("llm", {}).get("auto_select_persona", False))
        if auto_select_persona:
            try:
                self.client.select_persona("sentry")
            except Exception:
                logger.warning("Failed to select persona 'sentry'")

        if getattr(self, "agent", None):
            try:
                self.agent.start()
            except Exception as exc:
                logger.warning("Failed to start AgentOrchestrator loop: %s", exc)

        self.lanes.start()
        self.thread = threading.Thread(target=self._loop, name=_LOOP_THREAD, daemon=True)
        self.client.loop_thread = self.thread
        self.thread.start()
        logger.info("AutonomyBrain started.")

    def stop(self) -> None:
        if getattr(self, "_stopped_once", False) and not getattr(self, "running", False):
            return
        self.running = False
        self._stop_senses()
        if getattr(self, "_woken", None) is not None:
            self.wake()
        if getattr(self, "agent", None) and hasattr(self.agent, "stop"):
            try:
                self.agent.stop()
            except Exception:
                pass
        thread = getattr(self, "thread", None)
        if thread is not None and hasattr(thread, "join"):
            try:
                if hasattr(thread, "is_alive") and not thread.is_alive():
                    pass
                else:
                    try:
                        thread.join(timeout=2.0)
                    except TypeError:
                        thread.join()
            except Exception:
                pass
        if getattr(self, "lanes", None) is not None:
            self.lanes.stop()
        if getattr(self, "_worker_executor", None) is not None:
            try:
                self._worker_executor.shutdown(wait=False)
            except Exception:
                pass
        self._stopped_once = True
        logger.info("AutonomyBrain stopped.")

    def get_state_snapshot(self) -> dict[str, Any]:
        """Return a thread-safe deep snapshot of brain.state enriched with latency & worker health."""
        lock = getattr(self, "_state_lock", None)
        raw_state = getattr(self, "state", {})
        if lock is not None:
            with lock:
                items = list(raw_state.items()) if isinstance(raw_state, dict) else []
        else:
            items = list(raw_state.items()) if isinstance(raw_state, dict) else []

        snap: dict[str, Any] = {}
        for key, value in items:
            try:
                if is_dataclass(value) and not isinstance(value, type):
                    snap[key] = asdict(value)
                else:
                    snap[key] = copy.deepcopy(value)
            except Exception:
                snap[key] = str(value)

        s1_ms = snap.get("system1_last_inference_ms")
        s1_engine = getattr(self, "system1_engine", None)
        if s1_ms is None and s1_engine is not None and hasattr(s1_engine, "get_telemetry"):
            try:
                telem = s1_engine.get_telemetry() or {}
                last_list = telem.get("last_decisions") or []
                if last_list:
                    s1_ms = last_list[-1].get("ms")
                elif "avg_inference_ms" in telem:
                    s1_ms = telem.get("avg_inference_ms")
            except Exception:
                pass

        agent_ms = snap.get("agent_last_latency_ms")
        started_at = float(getattr(self, "_agentic_decision_started_at", 0.0) or 0.0)
        in_progress = bool(getattr(self, "_agentic_decision_in_progress", False))
        cfg = getattr(self, "config", {}) if isinstance(getattr(self, "config", {}), dict) else {}
        agentic_cfg = cfg.get("agentic", {}) if isinstance(cfg.get("agentic"), dict) else {}
        stall_threshold = max(1.0, float(agentic_cfg.get("worker_stall_threshold_s", 45.0) or 45.0))
        elapsed_worker_s = round(max(0.0, time.time() - started_at), 2) if (in_progress and started_at > 0.0) else 0.0
        executor = getattr(self, "_worker_executor", None)
        pulse, lanes = getattr(self, "pulse", None), getattr(self, "lanes", None)
        snap["telemetry"] = {
            "loop": pulse.snapshot() if pulse is not None else {},
            "last_turn_ms": turn_stages_ms(str(self.state.get("last_turn_id") or "")),
            "decisions": self.decisions.status() if hasattr(self, "decisions") else {},
            "reactions": self.reactions.status() if hasattr(self, "reactions") else {},
            "lanes": lanes.status() if lanes is not None else {},
            "system1_latency_ms": float(s1_ms) if s1_ms is not None else None,
            "agent_latency_ms": float(agent_ms) if agent_ms is not None else None,
            "worker": {
                "agentic_in_progress": in_progress,
                "agentic_elapsed_s": elapsed_worker_s,
                "stalled": bool(in_progress and elapsed_worker_s >= stall_threshold),
                "stall_threshold_s": stall_threshold,
                "executor_active": bool(executor is not None and not getattr(executor, "_shutdown", False)),
            },
        }
        return snap

    def _loop(self) -> None:
        logger.info("Brain main loop running.")
        try:
            from modules.gateway.readiness import is_gateway_stopping, wait_if_booting

            if not wait_if_booting(stop_check=lambda: not self.running, timeout_s=6.0):
                return
        except Exception:
            is_gateway_stopping = lambda: False  # noqa: E731
        defaults = self.config.get("defaults", {})
        tick_s = max(0.01, float(defaults.get("tick_interval_s", 0.05)))
        self._think_interval_s = max(tick_s, float(defaults.get("poll_interval_s", 0.5)))
        self._refresh_operational_mode()
        self._start_senses()
        while self.running and not is_gateway_stopping():
            started = time.monotonic()
            try:
                self._beat()
            except Exception as e:
                logger.error(f"Error in brain loop: {e}", exc_info=True)
            self.pulse.beat(started, time.monotonic())
            self._woken.wait(tick_s)

    def _beat(self) -> None:
        """One pass of the loop: react now, and think when it is time or when something happened."""
        now = time.monotonic()
        if self._woken.is_set():
            self._woken.clear()
            self._next_think_at = min(self._next_think_at, self._last_think_at + 0.1)
        if now < self._next_think_at:
            return
        self._last_think_at, self._next_think_at = now, now + self._think_interval_s
        self._think()

    def wake(self) -> None:
        """Something happened: think now instead of at the next regular pass."""
        self._woken.set()

    # -- senses: each looks and listens on its own thread ---------------------
    def _start_senses(self) -> None:
        cfg = self.config.get("senses", {}) if isinstance(self.config.get("senses"), dict) else {}
        ears_s, eyes_s = float(cfg.get("ears_interval_s", 0.1)), float(cfg.get("eyes_interval_s", 0.2))

        def ears_interval() -> float:
            # Reading a neighbour in the same process is free; over HTTP every look costs a request.
            return ears_s if self._runs_in_process("speech", "/direction") else self._think_interval_s

        self._senses = {
            "ears": SenseLoop("ears", self._listen, ears_interval),
            "eyes": SenseLoop("eyes", self._sense_vision, lambda: eyes_s),
        }
        for sense in self._senses.values():
            sense.start()

    def _runs_in_process(self, service: str, endpoint: str) -> bool:
        has_local = getattr(self.client, "has_local", None)
        return bool(has_local(service, endpoint)) if callable(has_local) else False

    def _stop_senses(self) -> None:
        for sense in getattr(self, "_senses", {}).values():
            sense.stop()

    def _listen(self) -> None:
        self._sense_sound_direction()
        if not self.speech_is_pushed:
            self._sense_speech_text()

    def perceive(self, event_type: str, data: dict | None = None) -> None:
        """A camera event: look at once instead of at the next poll."""
        event, payload = str(event_type or "").strip().lower(), dict(data or {})
        offload(self, "chores", self.handle_system1_vision_event, event, payload)
        self.client.emit_agent_event(event, payload)
        if event in _PERSON_EVENTS:  # sent before the frame's results are stored, so keep looking
            self.state["look_closely_until"] = time.time() + 1.0
        elif event in _SCENE_EVENTS:
            if payload.get("hazards"):
                self._notice_hazards(payload["hazards"], time.time())
            self.state["last_vision_poll"] = 0.0
            self._visual_ctx_cache = None
        else:
            return
        eyes = getattr(self, "_senses", {}).get("eyes")
        if eyes is not None:
            eyes.wake()
        self.wake()

    def handle_hardware_event(self, event_name: str, payload: dict | None = None) -> dict:
        if not self.spinal_cord:
            return {"handled": False, "reason": "no_spinal_cord"}
        handled = self.spinal_cord.observe_hardware_event(event_name, payload or {})
        if handled:
            self._drop_planned_motion()
            self.wake()
        return handled

    def _drop_planned_motion(self) -> None:
        """After an emergency nothing that was waiting may move the robot again."""
        self.lanes.clear("deeds", "body")

    def observe_manual_action(self, action_type: str, payload: dict | None = None) -> None:
        if self.shadow_learner:
            self.shadow_learner.observe_action(action_type, payload or {})

    def interaction_occurred(self, source: str = "unknown") -> None:
        self.state["last_interaction"] = time.time()
        self.state["is_bored"] = False
        if source != "sound":
            self.mood.modify("happiness", 2)
        if self.feedback_learner and hasattr(self.feedback_learner, "record_activity"):
            self.feedback_learner.record_activity()
        if source != "sound":
            if hasattr(self.liveliness, "record_interaction"):
                self.liveliness.record_interaction()
            if self._companion_paused() and not self.state.get("is_sleeping"):
                try:
                    mode = self.client.get_operational_mode()
                    if str(mode).strip().lower() in {"paused", "resting"}:
                        self.client.set_operational_mode("active")
                except Exception:
                    pass

    def _sense(self) -> None:
        self._sense_sound_direction()
        self._sense_speech_text()
        self._sense_visual_tracking()

    def _sense_sound_direction(self) -> None:
        try:
            raw_angle = None
            angle_ts = 0.0
            fresh = None
            if hasattr(self.client, "get_sound_direction"):
                raw_angle = self.client.get_sound_direction()
            elif hasattr(self.client, "get_speech_direction"):
                dir_obj = self.client.get_speech_direction()
                if isinstance(dir_obj, dict):
                    raw_angle = dir_obj.get("angle")
                    try:
                        angle_ts = float(dir_obj.get("ts", 0.0) or 0.0)
                    except (TypeError, ValueError):
                        angle_ts = 0.0
                    fresh = dir_obj.get("fresh")
                elif isinstance(dir_obj, (int, float)):
                    raw_angle = dir_obj
            if raw_angle is not None:
                if fresh is False:
                    return
                now = time.time()
                last_time = float(self.state.get("last_sound_time", 0.0) or 0.0)
                last_ts = float(self.state.get("last_sound_ts", 0.0) or 0.0)
                last_angle = self.state.get("last_sound_angle", None)
                if angle_ts > 0.0 and angle_ts == last_ts:
                    return
                angle_changed = last_angle is None or abs(float(raw_angle) - float(last_angle)) >= 15.0
                fresh_retrigger = (angle_ts > last_ts) and (now - last_time) >= 15.0
                if angle_changed or fresh_retrigger:
                    self.state["last_sound_time"] = now
                    self.state["last_sound_angle"] = raw_angle
                    if angle_ts > 0.0:
                        self.state["last_sound_ts"] = angle_ts
                    self.interaction_occurred("sound")
                    logger.info("Processing sound direction: %s", raw_angle)
                    self._react_to_sound(raw_angle)
        except Exception as e:
            logger.debug(f"Failed to fetch sound direction: {e}")

    def _refresh_operational_mode(self) -> None:
        try:
            self._known_mode = str(self.client.get_operational_mode()).strip().lower()
        except Exception as exc:
            note_failure("operational mode", exc, logger)
            self._known_mode = ""

    def _paused_mode(self) -> str:
        """The operational mode when it suspends companion behaviour, else an empty string."""
        if threading.current_thread() is self.thread and not self._runs_in_process("state_manager", "/get"):
            offload(self, "chores", self._refresh_operational_mode, key="mode")  # used by the next pass
        else:
            self._refresh_operational_mode()
        return self._known_mode if self._known_mode in _PAUSED_OPERATIONAL else ""

    def gaze_mode(self) -> str:
        """For whoever moves the eyes and the head: "off", "still" (in a talk) or "free"."""
        composer = self.behavior_composer
        resting = self.state.get("is_sleeping") or self._known_mode in _PAUSED_OPERATIONAL
        if resting or (composer is not None and composer.is_pose_locked()):
            return "off"
        return "still" if self._conversation_active() else "free"

    def _companion_paused(self) -> bool:
        return bool(self._paused_mode())

    def _sense_speech_text(self) -> None:
        try:
            text = None
            source_lang = None
            ts = 0.0
            if hasattr(self.client, "get_speech_text"):
                text = self.client.get_speech_text()
            elif hasattr(self.client, "get_last_speech"):
                speech_obj = self.client.get_last_speech()
                if isinstance(speech_obj, dict) and speech_obj.get("final"):
                    text = speech_obj.get("text")
                    source_lang = speech_obj.get("language")
                    ts = float(speech_obj.get("ts", 0.0) or 0.0)
            if ts > 0.0 and ts <= float(self.state.get("last_speech_ts", 0.0) or 0.0):
                return
            if text and text.strip():
                self.hear(text, source_lang, ts=ts)
        except Exception as e:
            logger.debug(f"Failed to fetch speech text: {e}")
