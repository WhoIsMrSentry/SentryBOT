from __future__ import annotations

import logging
import queue
from typing import Any, Callable, Mapping, Optional

logger = logging.getLogger("neopixel.runner_companion")


class RunnerCompanionMixin:
    """Companion LED modes and semantic light state integration."""

    driver: Any
    _companion: Any
    _frame_lock: Any
    _animation_lock: Any
    _animation_generation: int
    _active_animation: str
    _animate_queue: queue.Queue

    def companion_set_mode(self, mode: str) -> bool:
        if self._companion is None:
            return False
        wanted = str(mode or "").strip().lower()
        active = wanted not in {"", "off"}
        was_active = self.companion_is_active()
        shares = self._companion.lent and wanted in self._companion.RESTING_MODES  # an effect may finish
        if active and not shares and hasattr(self, "_cancel_animations"):
            self._cancel_animations()
        if active and not was_active:
            try:
                with self._frame_lock:
                    self.driver.clear()
            except Exception:
                pass
        return bool(self._companion.set_mode(mode))

    def companion_is_active(self) -> bool:
        if self._companion is None:
            return False
        return self._companion.is_active

    def companion_is_busy(self) -> bool:
        """The light belongs to a conversation; effects have to wait."""
        return self._companion is not None and self._companion.is_busy

    def _borrow_leds(self, hold_s: float = 0.0, whole: bool = False) -> bool:
        """Ask the owner of the LEDs for them: for a whole animation, or for a colour that is held."""
        if self._companion is None:
            return True
        limit = self._companion.effect_max_s
        return bool(self._companion.lend(limit if whole else min(limit, max(self._companion.effect_hold_s, hold_s))))

    def _take_order(self, name: str, color: Any, play: Callable[[], bool]) -> bool:
        """The colour becomes the resting light, still or breathing; an animation plays when the LEDs are free."""
        style = str(name or "").strip().upper()
        plain = {"OFF": (0, 0, 0), "SOLID": color or (255, 255, 255)}
        self._companion.keep(plain.get(style, color), breathing=style not in plain)
        if style in plain or style == "BREATHE":
            self._cancel_animations()
            self._companion.take_back()
        else:
            self._companion.when_free(play)
        return True

    def paint(self, pixels: Mapping[int, Any]) -> bool:
        """Single lights in a colour of their own; None gives a light back. False: there is no such light."""
        if not all(0 <= index < self.driver.num_leds for index in pixels):
            return False
        self._cancel_animations()
        if self.companion_is_active():
            self._companion.paint(pixels)
            self._companion.take_back()
            return True
        with self._frame_lock:
            for index, color in pixels.items():
                self.driver.set(index, *(color or (0, 0, 0)))
            self.driver.show()
        return True

    def _return_leds(self, at_once: bool) -> None:
        if self._companion is None or not self._companion.lent:
            return
        if at_once:
            self._companion.take_back()
        else:
            self._borrow_leds()

    def companion_set_eye_color(self, r: int, g: int, b: int) -> bool:
        if self._companion is None:
            return False
        self._companion.set_eye_color((int(r) & 255, int(g) & 255, int(b) & 255))
        return True

    def companion_apply_semantic(self, semantic: str, *, revision: str = "", duration_ms: Optional[int] = None) -> bool:
        if self._companion is None:
            return False
        if hasattr(self, "_cancel_animations"):
            self._cancel_animations()
        self._companion.take_back()
        return self._companion.apply_semantic(semantic, revision=revision, duration_ms=duration_ms)

    def companion_semantic_catalog(self) -> dict[str, Any]:
        if self._companion is None:
            return {}
        return self._companion.semantic_catalog()

    def companion_status(self) -> dict[str, Any]:
        if self._companion is None:
            return {"enabled": False, "mode": "off"}
        with self._animation_lock:
            generation = self._animation_generation
            active_animation = self._active_animation
        return {
            "enabled": True,
            **self._companion.status(),
            "animation_generation": generation,
            "active_animation": active_animation,
            "animation_queue_size": self._animate_queue.qsize(),
        }
