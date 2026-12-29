"""The inks of the chosen theme, for text that is drawn and not styled by `look.tcss`."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .draw import mix

STOPPED = "#ff5d5d"
ROBOT = "#38c8ff"


@dataclass(frozen=True)
class Inks:
    ink: str
    soft: str
    dim: str
    line: str
    track: str
    panel: str
    brand: str
    warn: str
    error: str
    good: str

    @classmethod
    def of(cls, theme: Any) -> "Inks":
        ink, back = theme.foreground or "#eef3f5", theme.background or "#0d1317"
        return cls(
            ink=ink, soft=mix(back, ink, 0.8), dim=mix(back, ink, 0.62), line=mix(back, ink, 0.32), track=mix(back, ink, 0.14),
            panel=theme.panel or back, brand=(theme.variables or {}).get("border-active", ink),
            warn=theme.warning or "#ffd166", error=theme.error or STOPPED, good=theme.success or "#4ad462",
        )


def color_of(modules: Mapping[str, Mapping[str, str]], name: str) -> str:
    return (modules.get(name) or {}).get("color", "#a9b4c1")


def name_of(modules: Mapping[str, Mapping[str, str]], name: str) -> str:
    return (modules.get(name) or {}).get("name", name)
