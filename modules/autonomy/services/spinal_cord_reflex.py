import logging
import threading
import time
from typing import Any, Dict

from modules.common.failure_log import note_failure

logger = logging.getLogger("autonomy.spinal_cord")


def _extract_voice_emergency_flag(system1_decision: Any) -> bool:
    """Resolve emergency flag across System1Decision objects, dicts, or emergency tokens."""
    if isinstance(system1_decision, dict):
        if "is_emergency" in system1_decision:
            return bool(system1_decision.get("is_emergency"))
        target = str(system1_decision.get("target_module") or "").strip().lower()
        return target == "emergency_stop"
    if hasattr(system1_decision, "is_emergency"):
        return bool(getattr(system1_decision, "is_emergency", False))
    try:
        from modules.agent_core.services.system1_engine import System1Engine

        if callable(getattr(System1Engine, "is_emergency_decision", None)):
            # Respect System 1 decision objects even if custom-wrapped
            return bool(getattr(system1_decision, "target_module", "") == "emergency_stop")
    except Exception:
        pass
    return False


class SpinalCordReflexEngine:
    """
    Spinal Cord Reflex System (Omurilik Refleks Sistemi).
    Acts as a high-priority, low-latency interceptor for hardware events,
    bypassing the slower LLM/BehaviorPlanner for emergency reactions.
    """

    def __init__(self, config: Dict[str, Any], client: Any, memory: Any):
        self.config = config
        self.client = client
        self.memory = memory  # Typically ShortTermMemory
        self.enabled = bool(self.config.get("enabled", True))
        self.reflex_cooldown_s = float(self.config.get("cooldown_s", 2.0))
        self._last_reflex_ts = 0.0
        self._lock = threading.RLock()

    def _halt_wheels(self) -> None:
        """Stop the wheels now, whatever the reflex cooldown says.

        Runs on its own thread: hardware events arrive on the ESP reader thread, which must stay
        free to read the acknowledgement of this very command.
        """
        threading.Thread(target=self._send_halt, name="reflex-halt", daemon=True).start()

    def _send_halt(self) -> None:
        try:
            if self.client.stop_motion():
                return
            note_failure("reflex stop", "not acknowledged by the ESP", logger, repeat_s=0.0)
        except Exception as exc:
            note_failure("reflex stop", exc, logger, repeat_s=0.0)

    def _claim_reaction(self) -> bool:
        """True when the visible reaction (expression, memory) is not on cooldown."""
        now = time.time()
        with self._lock:
            if now - self._last_reflex_ts < self.reflex_cooldown_s:
                return False
            self._last_reflex_ts = now
            return True

    @staticmethod
    def _halt_reason(event_type: str, payload: Dict[str, Any]) -> str:
        if event_type in {"cliff", "cliff_detected"}:
            return "emergency stop due to cliff"
        if event_type in {"impact", "bump"}:
            return "emergency stop due to impact"
        if event_type in {"obstacle_imminent", "ultra_dist"}:
            # Some firmware sends distance in 'cm', others in 'distance_cm'
            if float(payload.get("distance_cm", payload.get("cm", 999))) < 10:
                return "emergency stop due to close obstacle"
        return ""

    def _notify_higher_brain(self, event_message: str) -> None:
        """Notify higher cognitive layers (memory + expression) after a spinal reflex."""
        try:
            if self.memory is not None and hasattr(self.memory, "add_event"):
                self.memory.add_event(event_message)
            if self.client is not None:
                if hasattr(self.client, "update_emotions"):
                    self.client.update_emotions(["surprise"])
                if hasattr(self.client, "push_interaction_event"):
                    self.client.push_interaction_event("appraisal:shocked")
        except Exception as exc:
            logger.error("Failed to notify higher brain of reflex: %s", exc)

    def observe_hardware_event(self, event_type: str, payload: Dict[str, Any]) -> bool:
        """
        Receives raw hardware events (e.g., cliff_detected, impact, obstacle).
        Returns True if a reflex action was taken, False otherwise.
        """
        if not self.enabled:
            return False
        try:
            action_taken = self._halt_reason(str(event_type).strip().lower(), payload)
        except (TypeError, ValueError):
            logger.warning("Unreadable hardware event %s: %s", event_type, payload)
            return False
        if not action_taken:
            return False
        logger.warning("SPINAL CORD REFLEX: %s", action_taken)
        self._halt_wheels()
        if self._claim_reaction():
            self._notify_higher_brain(
                f"I performed a reflex action: {action_taken}. I should express surprise or explain why I stopped."
            )
        return True

    def observe_voice_emergency(self, system1_decision: Any) -> bool:
        """Trigger spinal cord reflex from a System 1 emergency voice decision."""
        if not self.enabled or not _extract_voice_emergency_flag(system1_decision):
            return False

        self._halt_wheels()
        urgency = float(
            system1_decision.get("urgency_score", 0.0)
            if isinstance(system1_decision, dict)
            else getattr(system1_decision, "urgency_score", 0.0)
        )
        target = str(
            system1_decision.get("target_module", "unknown")
            if isinstance(system1_decision, dict)
            else getattr(system1_decision, "target_module", "unknown")
        )
        logger.warning(
            "SPINAL CORD REFLEX: Voice emergency detected via System 1! target=%s urgency=%.1f",
            target, urgency,
        )

        if self._claim_reaction():
            self._notify_higher_brain(
                f"Voice emergency detected: urgency={urgency:.1f}, target={target}. "
                "Motor stopped via spinal cord reflex."
            )
        return True
