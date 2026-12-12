"""System 1 Reflex Engine — System1Engine Proxy (Backward Compatible).

This class is maintained for backward compatibility. All core intelligence
is now provided by modules.agent_core.services.system1_engine.System1Engine.

Original İki Katmanlı Zihin (Two-Layered Mind) concept is preserved:
1. Millisecond body language reactions while waiting for LLM (System 2).
2. Verbal fillers for long-running queries.

The proxy transparently delegates to System1Engine when available, falling back
to the original static behavior when it is not.
"""

from __future__ import annotations
import logging
import random
import time
from typing import Any, Dict

logger = logging.getLogger("autonomy.system1_reflex")

try:
    from modules.agent_core.services.system1_engine import (
        THINKING_FILLERS_EN as _ENGINE_FILLERS_EN,
        THINKING_FILLERS_TR as _ENGINE_FILLERS_TR,
    )
except Exception:  # pragma: no cover - defensive fallback if agent_core absent
    _ENGINE_FILLERS_EN = []
    _ENGINE_FILLERS_TR = []

# Preserve legacy static phrases alongside canonical System1Engine phrases so
# callers and tests remain consistent whether delegated or falling back.
THINKING_FILLERS_TR = list(dict.fromkeys([
    *_ENGINE_FILLERS_TR,
    "Hmm...",
    "Hemen bakıyorum...",
    "Bir düşüneyim...",
    "Hımm, anladım...",
    "Bakalım...",
]))

THINKING_FILLERS_EN = list(dict.fromkeys([
    *_ENGINE_FILLERS_EN,
    "Hmm...",
    "Let me check...",
    "Thinking...",
    "One second...",
]))


class System1ReflexEngine:
    """DEPRECATED — Transparent proxy to System1Engine.

    Preserves the original API surface so existing callers in AutonomyBrain
    continue to work. When System1Engine is available, delegates to it for
    mood-aware fillers and affective body language. Falls back to static
    behavior otherwise.
    """

    def __init__(self, language: str = "tr") -> None:
        self.language = language
        self._engine: Any = None
        self._engine_checked = False
        self._last_filler_ts = 0.0
        self._filler_cooldown_s = 15.0
        logger.info("System1ReflexEngine initialized (System1Engine proxy mode)")

    def _get_engine(self) -> Any:
        """Lazy-load the System1Engine singleton."""
        if self._engine is not None:
            return self._engine
        if self._engine_checked:
            return None
        self._engine_checked = True
        try:
            from modules.agent_core.services.system1_engine import System1Engine
            self._engine = System1Engine.get_instance()
            if self._engine and (
                getattr(self._engine, "is_available", False) or getattr(self._engine, "_is_available", False)
            ):
                logger.info("System1ReflexEngine: Successfully connected to System 1 engine")
            else:
                logger.info("System1ReflexEngine: System 1 engine found but unavailable")
        except Exception as exc:
            logger.debug("System1ReflexEngine: System1Engine not available: %s", exc)
        return self._engine

    def get_thinking_body_pose(self) -> Dict[str, Any]:
        """Return a natural thinking body pose for the robot.

        When System1Engine is available, uses affective reaction for LED color.
        Otherwise falls back to static defaults.
        """
        engine = self._get_engine()
        led_color = "#30e3ca"
        if engine and (getattr(engine, "is_available", False) or getattr(engine, "_is_available", False)):
            try:
                reaction = engine.get_affective_reaction("neutral")
                led_color = reaction.get("led_color", led_color)
            except Exception:
                pass

        return {
            "head": {"pan": random.choice([86, 94]), "tilt": 102},
            "ears": {"left": 80, "right": 70},
            "eyes": {"mode": "animation", "name": "thinking"},
            "leds": {"mode": "thinking", "color": led_color},
        }

    def should_emit_verbal_filler(self, wait_elapsed_s: float) -> bool:
        """Check if we should emit a verbal filler after waiting.

        Triggers after 1.2s of waiting, with a cooldown to prevent spam.
        """
        if wait_elapsed_s < 1.2:
            return False
        now = time.time()
        if now - self._last_filler_ts < self._filler_cooldown_s:
            return False
        self._last_filler_ts = now
        return True

    def get_verbal_filler(self, mood: str = "neutral") -> str:
        """Return a random thinking filler phrase.

        When System1Engine is available and mood_aware is enabled, uses mood-aware
        fillers. Otherwise falls back to static phrase lists.

        Args:
            mood: Current dominant emotion (optional, defaults to "neutral")
        """
        engine = self._get_engine()
        if engine and (getattr(engine, "is_available", False) or getattr(engine, "_is_available", False)):
            try:
                if hasattr(engine, 'get_filler_with_affect') and mood != "neutral":
                    filler = engine.get_filler_with_affect(self.language, mood=mood)
                    if filler:
                        return filler
                else:
                    filler = engine.get_instant_filler(self.language)
                    if filler:
                        return filler
            except Exception:
                pass

        # Static fallback
        if self.language.startswith("en"):
            return random.choice(THINKING_FILLERS_EN)
        return random.choice(THINKING_FILLERS_TR)
