from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List

if TYPE_CHECKING:
    from textual.theme import Theme

# Pure-data theme specifications (avoids importing textual at module import time)
_THEME_SPECS: Dict[str, Dict[str, Any]] = {
    "sentry-crimson": dict(
        name="sentry-crimson",
        primary="#FA1E4E",
        secondary="#88001b",
        accent="#FA1E4E",
        warning="#FFB300",
        error="#FF1744",
        success="#00E676",
        background="#0a0306",
        surface="#14060b",
        panel="#1c0810",
        foreground="#ffffff",
        variables={
            "border-color": "#88001b",
            "border-active": "#FA1E4E",
            "card-bg": "#14060b",
            "card-hover": "#220c15",
            "text-highlight": "#FA1E4E",
            "hero-bg": "#18070e",
        },
    ),
    "sade": dict(
        name="sade",
        primary="#38c8ff",
        secondary="#7fd0e8",
        accent="#38c8ff",
        warning="#ffd166",
        error="#ff5d5d",
        success="#4ad462",
        background="#0d1317",
        surface="#1f2a31",
        panel="#141c21",
        foreground="#eef3f5",
    ),
    "robot": dict(
        name="robot",
        primary="#f2b632",
        secondary="#38c8ff",
        accent="#f2b632",
        warning="#ffd166",
        error="#ff5d5d",
        success="#4ad462",
        background="#17120a",
        surface="#33281a",
        panel="#211a0f",
        foreground="#f7f1e6",
    ),
    "posting": dict(
        name="posting",
        primary="#458588",
        secondary="#b16286",
        accent="#8ec07c",
        warning="#fabd2f",
        error="#fb4934",
        success="#b8bb26",
        background="#1d2021",
        surface="#282828",
        panel="#32302f",
        foreground="#ebdbb2",
        variables={
            "border-color": "#3c3836",
            "border-active": "#83a598",
            "card-bg": "#282828",
            "card-hover": "#3c3836",
            "text-highlight": "#83a598",
            "hero-bg": "#282828",
        },
    ),
    "nord": dict(
        name="nord",
        primary="#88c0d0",
        secondary="#81a1c1",
        accent="#8fbcbb",
        warning="#ebcb8b",
        error="#bf616a",
        success="#a3be8c",
        background="#242933",
        surface="#2e3440",
        panel="#3b4252",
        foreground="#eceff4",
        variables={
            "border-color": "#434c5e",
            "border-active": "#88c0d0",
            "card-bg": "#2e3440",
            "card-hover": "#3b4252",
            "text-highlight": "#88c0d0",
            "hero-bg": "#2e3440",
        },
    ),
    "monokai": dict(
        name="monokai",
        primary="#a6e22e",
        secondary="#f92672",
        accent="#66d9ef",
        warning="#fd971f",
        error="#f92672",
        success="#a6e22e",
        background="#1e1f1c",
        surface="#272822",
        panel="#383830",
        foreground="#f8f8f2",
        variables={
            "border-color": "#49483e",
            "border-active": "#a6e22e",
            "card-bg": "#272822",
            "card-hover": "#383830",
            "text-highlight": "#a6e22e",
            "hero-bg": "#272822",
        },
    ),
    "dracula": dict(
        name="dracula",
        primary="#bd93f9",
        secondary="#ff79c6",
        accent="#50fa7b",
        warning="#f1fa8c",
        error="#ff5555",
        success="#50fa7b",
        background="#1e1f29",
        surface="#282a36",
        panel="#343746",
        foreground="#f8f8f2",
        variables={
            "border-color": "#44475a",
            "border-active": "#bd93f9",
            "card-bg": "#282a36",
            "card-hover": "#44475a",
            "text-highlight": "#ff79c6",
            "hero-bg": "#282a36",
        },
    ),
    "tokyo-night": dict(
        name="tokyo-night",
        primary="#7aa2f7",
        secondary="#bb9af7",
        accent="#7dcfff",
        warning="#e0af68",
        error="#f7768e",
        success="#9ece6a",
        background="#16161e",
        surface="#1a1b26",
        panel="#24283b",
        foreground="#c0caf5",
        variables={
            "border-color": "#292e42",
            "border-active": "#7aa2f7",
            "card-bg": "#1a1b26",
            "card-hover": "#24283b",
            "text-highlight": "#7aa2f7",
            "hero-bg": "#1a1b26",
        },
    ),
    "cyberpunk": dict(
        name="cyberpunk",
        primary="#ffe600",
        secondary="#ff003c",
        accent="#00e5ff",
        warning="#ffe600",
        error="#ff003c",
        success="#00ff66",
        background="#05070a",
        surface="#0e131d",
        panel="#161c2b",
        foreground="#e0f7fa",
        variables={
            "border-color": "#ff003c",
            "border-active": "#ffe600",
            "card-bg": "#0e131d",
            "card-hover": "#1a2234",
            "text-highlight": "#ffe600",
            "hero-bg": "#0e131d",
        },
    ),
    "catppuccin": dict(
        name="catppuccin",
        primary="#89b4fa",
        secondary="#f5c2e7",
        accent="#a6e3a1",
        warning="#f9e2af",
        error="#f38ba8",
        success="#a6e3a1",
        background="#11111b",
        surface="#1e1e2e",
        panel="#313244",
        foreground="#cdd6f4",
        variables={
            "border-color": "#45475a",
            "border-active": "#89b4fa",
            "card-bg": "#1e1e2e",
            "card-hover": "#313244",
            "text-highlight": "#f5c2e7",
            "hero-bg": "#1e1e2e",
        },
    ),
    "matrix": dict(
        name="matrix",
        primary="#00ff66",
        secondary="#008f39",
        accent="#00ff99",
        warning="#ffff00",
        error="#ff3333",
        success="#00ff66",
        background="#030804",
        surface="#061208",
        panel="#0a1c0d",
        foreground="#b8ffc8",
        variables={
            "border-color": "#005522",
            "border-active": "#00ff66",
            "card-bg": "#061208",
            "card-hover": "#0e2a14",
            "text-highlight": "#00ff66",
            "hero-bg": "#061208",
        },
    ),
    "solarized-dark": dict(
        name="solarized-dark",
        primary="#268bd2",
        secondary="#2aa198",
        accent="#859900",
        warning="#b58900",
        error="#dc322f",
        success="#859900",
        background="#00212b",
        surface="#002b36",
        panel="#073642",
        foreground="#839496",
        variables={
            "border-color": "#073642",
            "border-active": "#268bd2",
            "card-bg": "#002b36",
            "card-hover": "#073642",
            "text-highlight": "#2aa198",
            "hero-bg": "#002b36",
        },
    ),
}


class _LazyThemeMapping(Mapping[str, "Theme"]):
    """Mapping proxy that constructs textual Theme objects lazily on access."""

    def __init__(self, specs: Dict[str, Dict[str, Any]]) -> None:
        self._specs = specs
        self._cache: Dict[str, "Theme"] = {}

    def _build(self, name: str) -> "Theme":
        if name not in self._cache:
            from textual.theme import Theme

            self._cache[name] = Theme(**self._specs[name])
        return self._cache[name]

    def __getitem__(self, name: str) -> "Theme":
        return self._build(name)

    def __iter__(self) -> Iterator[str]:
        return iter(self._specs)

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, name: object) -> bool:
        return name in self._specs


THEMES: Mapping[str, "Theme"] = _LazyThemeMapping(_THEME_SPECS)

DEFAULT_THEME_NAME = "sentry-crimson"
_TITLES = {"sade": "Sade", "robot": "Robot", "sentry-crimson": "Sentry"}
_REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = _REPO_ROOT / "config" / "tui_theme.txt"


def get_saved_theme_name(config_path: Path | None = None) -> str:
    target = config_path or CONFIG_PATH
    try:
        if target.exists():
            name = target.read_text(encoding="utf-8").strip()
            if name in _THEME_SPECS:
                return name
    except Exception:
        pass
    return DEFAULT_THEME_NAME


def save_theme_name(name: str, config_path: Path | None = None) -> None:
    if name in _THEME_SPECS:
        target = config_path or CONFIG_PATH
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(name, encoding="utf-8")
        except Exception:
            pass


def theme_title(name: str) -> str:
    return _TITLES.get(name, name.replace("-", " ").title())


def get_theme_names() -> List[str]:
    return list(_THEME_SPECS.keys())


def get_theme_spec(name: str) -> Dict[str, Any]:
    return dict(_THEME_SPECS.get(name, _THEME_SPECS[DEFAULT_THEME_NAME]))


def get_theme(name: str) -> "Theme":
    resolved = name if name in _THEME_SPECS else DEFAULT_THEME_NAME
    return THEMES[resolved]
