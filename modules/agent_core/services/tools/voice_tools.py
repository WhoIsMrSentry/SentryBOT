"""How loud the robot speaks, changed by asking it."""
from __future__ import annotations

from typing import Any, Dict, Optional

_KEY = "speak.tts.volume"
_DEFAULTS = {"step": 0.65, "least": 0.1, "most": 1.4}


def next_volume(now: float, change: str, percent: Optional[float], cfg: Dict[str, Any]) -> float:
    """Loudness is heard in ratios: a step is a factor, not a number of points. Raises ``ValueError`` when nothing is asked."""
    least, most, step = (float(cfg[name]) for name in ("least", "most", "step"))
    steps = {"louder": now / step, "quieter": now * step, "loudest": most, "quietest": least, "normal": 1.0}
    if percent is not None:
        wanted = float(percent) / 100
    elif change in steps:
        wanted = steps[change]
    else:
        raise ValueError("say louder, quieter, loudest, quietest, normal, or a percent")
    return max(least, min(most, round(wanted * 20) / 20))


class VoiceToolsMixin:
    """The robot's own voice for ToolRegistry."""

    _http: Any
    settings: Dict[str, Any]

    def set_volume(self, change: str = "", percent: Optional[float] = None) -> str:
        cfg = {**_DEFAULTS, **(self.settings.get("volume") or {})}
        try:
            now = float(self._http.get(f"config/runtime/get?key={_KEY}").json()["value"])
            wanted = next_volume(now, str(change or "").strip().lower(), percent, cfg)
            if wanted == now:
                limit = "as loud as it can be" if now >= float(cfg["most"]) else "as quiet as it can be" if now <= float(cfg["least"]) else "like that"
                return f"The voice is {limit} already ({now:.0%}); nothing was changed."
            order = {"key": _KEY, "value": wanted, "keep": True, "actor": "agent"}
            done = self._http.post("config/runtime/set", json_data=order).json()
        except Exception as exc:
            return f"The volume was not changed: failed, {exc}"
        if not done.get("ok"):
            return f"The volume was not changed: failed, {done.get('error')}"
        until = "" if done.get("kept") else " It goes back when the robot is switched off."
        return f"The voice is now at {wanted:.0%} of its normal loudness; it was at {now:.0%}.{until}"


__all__ = ["VoiceToolsMixin", "next_volume"]
