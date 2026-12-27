"""Greeting the owner: the first time in the morning differently from a return during the day."""
from __future__ import annotations

import datetime
from typing import Any, Dict, Optional


class CompanionRituals:
    """Composes the greeting. When to greet is up to the decision centre."""

    def __init__(self, cfg: Dict[str, Any], social_db: Optional[Any] = None) -> None:
        self.cfg = cfg if isinstance(cfg, dict) else {}
        self.enabled = bool(self.cfg.get("enabled", True))
        self.morning_window = tuple(self.cfg.get("morning_window_h", [6, 11]))
        if social_db is None:
            try:
                from modules.cognitive_memory import get_default as _social_default  # type: ignore

                social_db = _social_default()
            except Exception:
                social_db = None
        self._social_db = social_db
        self._morning_done_day: str = ""

    def greeting(self, line_generator: Any, *, language: Optional[str] = None, **ctx: Any) -> Dict[str, Any]:
        """{"text", "emotion", "event"}. `ctx` goes to the line generator (speaker, needs, absence_s, plain ...)."""
        now = datetime.datetime.now()
        morning = self._is_first_of_the_morning(now)
        name = "morning" if morning else "owner_return"
        lang = str(language or "tr").strip().lower()[:2]
        text = line_generator.generate(f"ritual_{name}", owner_present=True, language=lang, **ctx)
        self._mark_done(name, now)
        return {"text": text or "", "emotion": "joy", "event": f"companion.ritual.{name}"}

    def _is_first_of_the_morning(self, now: datetime.datetime) -> bool:
        day = now.strftime("%Y-%m-%d")
        start_h, end_h = self._safe_window()
        if self._morning_done_day == day or not start_h <= now.hour <= end_h:
            return False
        try:
            return self._social_db is None or not self._social_db.rituals.is_done("morning", day=day)
        except Exception:
            return True

    def _mark_done(self, name: str, now: datetime.datetime) -> None:
        day = now.strftime("%Y-%m-%d")
        if name == "morning":
            self._morning_done_day = day
        if self._social_db is None:
            return
        try:
            self._social_db.rituals.mark_done(name, day=day, payload={"hour": now.hour, "minute": now.minute})
        except Exception:
            pass

    def _safe_window(self) -> tuple[int, int]:
        try:
            start_h, end_h = (max(0, min(23, int(hour))) for hour in self.morning_window[:2])
        except Exception:
            return (6, 11)
        return (start_h, end_h) if start_h <= end_h else (6, 11)


__all__ = ["CompanionRituals"]
