"""The robot feels its battery: it gets tired, shows it on the face and says it once.

The board measures and protects (``power_policy``: warn, motor_cut, shutdown); this file only gives it words.
"""
from __future__ import annotations

from functools import partial
from typing import Any, Dict, List

from ..decision_center import Wish
from .vocal_prosody import resolve_autonomy_language

_STAGES = ("", "low", "motor_cut", "shutdown")  # each one worse than the one before
_OF_POLICY = {"warn": "low", "motor_cut": "motor_cut", "shutdown": "shutdown", "pi_off": "shutdown"}


class BatteryMixin:
    config: Dict[str, Any]
    state: Dict[str, Any]

    _battery_stage = ""
    _battery_said = ""

    def power_changed(self, power: Dict[str, Any]) -> None:
        """The board said something new about its battery (`modules/arduino_serial/services/power_state.py`)."""
        self.state.update(power)
        before, self._battery_stage = self._battery_stage, self._stage_of(power)
        if _STAGES.index(self._battery_stage) < _STAGES.index(self._battery_said):
            self._battery_said = self._battery_stage
        if self._battery_stage != before:
            self.client.push_interaction_event("power.low" if self._battery_stage else "power.fine", dict(power))
            self.wake()

    def _battery_cfg(self) -> Dict[str, Any]:
        cfg = self.config.get("battery")
        return cfg if isinstance(cfg, dict) else {}

    def _stage_of(self, power: Dict[str, Any]) -> str:
        if power.get("power_source") == "adapter":
            return ""
        stage, level = _OF_POLICY.get(str(power.get("power_policy")), ""), power.get("battery_percent")
        if stage or level is None:
            return stage
        cfg = self._battery_cfg()
        limit = float(cfg.get("low_percent", 20))
        if self._battery_stage:
            limit = float(cfg.get("fine_again_percent", 30))  # the level jumps a little when the wheels stop
        return "low" if level <= limit else ""

    def _battery_wish(self) -> List[Wish]:
        if _STAGES.index(self._battery_stage) <= _STAGES.index(self._battery_said):
            return []
        act = partial(self._say_battery, self._battery_stage)
        return [Wish("battery", act, topic=self._battery_stage, need=1.0, novelty=1.0, lane="words")]

    def _say_battery(self, stage: str) -> bool:
        lang = "en" if resolve_autonomy_language(self).startswith("en") else "tr"
        cfg, level = self._battery_cfg(), self.state.get("battery_percent")
        text = str(((cfg.get("say") or {}).get(stage) or {}).get(lang) or "")
        left = "" if level is None else str((cfg.get("left") or {}).get(lang) or "").format(percent=level)
        self._battery_said = stage
        if not text:
            return False
        self._say(text.format(left=left), "tired")
        return True


__all__ = ["BatteryMixin"]
