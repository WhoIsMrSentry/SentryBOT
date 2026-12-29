"""Ending the robot's program by voice: "sistemi kapat", its question, "evet". The computer stays on."""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict

from modules.gateway.readiness import end_this_program

from ..short_commands import ShortCommands

logger = logging.getLogger("autonomy")

_BEGINS_WITHIN_S = 3.0  # a sentence that has not begun by then is not coming any more


class ShutdownMixin:
    config: Dict[str, Any]
    client: Any
    _robot_is_speaking: Callable[[], bool]
    _speak_with_mood: Callable[..., None]

    def _init_shutdown(self) -> None:
        cfg = self.config.get("shutdown")
        self._shutdown_cfg: Dict[str, Any] = cfg if isinstance(cfg, dict) and cfg.get("enabled", True) else {}
        self._shutdown_words = ShortCommands(
            self._shutdown_cfg.get("filler"), **{name: self._shutdown_cfg.get(name) for name in ("ask", "agree", "refuse")}
        )
        self._shutdown_asked_at = 0.0
        self.end_program: Callable[[], None] = end_this_program

    def _handle_shutdown_request(self, text: str, lang: str) -> bool:
        """Asks before it obeys: a word that was heard wrongly must not switch the robot off."""
        meaning = self._shutdown_words.meaning(text)
        was_asked = time.time() - self._shutdown_asked_at < float(self._shutdown_cfg.get("answer_within_s", 45.0))
        self._shutdown_asked_at = 0.0
        if was_asked and meaning in {"agree", "ask"}:
            self._turn_off(lang)
        elif was_asked and meaning == "refuse":
            self._say_about_shutdown("stay", lang)
        elif meaning == "ask":
            self._shutdown_asked_at = time.time()
            self._say_about_shutdown("question", lang)
            self.client.stop_motion()  # "sistemi durdur" may mean the wheels
        else:
            return False
        return True

    def _say_about_shutdown(self, what: str, lang: str) -> None:
        lines = self._shutdown_cfg.get(what) or {}
        language = "en" if str(lang).startswith("en") else "tr"
        self._speak_with_mood(str(lines.get(language) or ""), emotion="neutral", language=language)

    def _turn_off(self, lang: str) -> None:
        logger.info("Turning off, as somebody asked for it and confirmed it")
        self._say_about_shutdown("goodbye", lang)
        self._wait_until(self._robot_is_speaking, _BEGINS_WITHIN_S)
        self._wait_until(lambda: not self._robot_is_speaking(), float(self._shutdown_cfg.get("goodbye_max_s", 8.0)))
        self.end_program()

    @staticmethod
    def _wait_until(true: Callable[[], bool], at_most_s: float) -> None:
        end = time.monotonic() + at_most_s
        while time.monotonic() < end and not true():
            time.sleep(0.05)
