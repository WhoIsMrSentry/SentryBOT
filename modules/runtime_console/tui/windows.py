"""Windows that open over the screen: a question, the themes and the figures of this computer."""
from __future__ import annotations

import asyncio
import re
from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..themes import THEMES, theme_title


class Window(ModalScreen[Any]):
    """Esc closes it, and the robot can be stopped from here as well."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Kapat", show=False), Binding("x", "app.stop", "Durdur", show=False)]


class Question(Window):
    """Hands back True when the person says yes. The harmless answer is the one that Enter gives."""

    def __init__(self, text: str, yes: str, no: str = "Vazgeç") -> None:
        super().__init__()
        self._text, self._yes, self._no = text, yes, no

    def compose(self) -> ComposeResult:
        with Vertical(classes="window small"):
            yield Static(self._text, markup=False)
            with Horizontal(classes="row"):
                yield Button(self._no, id="no")
                yield Button(self._yes, id="yes")

    def on_button_pressed(self, message: Button.Pressed) -> None:
        self.dismiss(message.button.id == "yes")


class Themes(Window):
    """Each theme is seen at once; Esc brings the old one back, Enter keeps the new one."""

    def __init__(self) -> None:
        super().__init__()
        self._before = ""

    def compose(self) -> ComposeResult:
        with Vertical(classes="window small"):
            yield Static("[b]Tema[/b]  [dim]Enter: seç, Esc: vazgeç[/]")
            yield OptionList(*(Option(self._row(name), id=name) for name in THEMES), id="themes")

    @staticmethod
    def _row(name: str) -> Text:
        theme = THEMES[name]
        inks = (theme.background, theme.panel, theme.surface, theme.accent, theme.warning)
        return Text.assemble(f"{theme_title(name):<18}", *(("██", str(ink)) for ink in inks))

    def on_mount(self) -> None:
        self._before = self.app.theme
        box = self.query_one("#themes", OptionList)
        box.highlighted = list(THEMES).index(self._before) if self._before in THEMES else 0
        box.focus()

    def on_option_list_option_highlighted(self, message: OptionList.OptionHighlighted) -> None:
        self.app.theme = str(message.option_id)

    def on_option_list_option_selected(self, message: OptionList.OptionSelected) -> None:
        self.app.use_theme(str(message.option_id))
        self.dismiss(None)

    def action_dismiss(self, result: Any = None) -> None:  # type: ignore[override]
        self.app.theme = self._before
        self.dismiss(result)


_UNITS = {"d": "gün", "h": "saat", "m": "dk", "s": "sn"}


class Computer(Window):
    """The computer that this console runs on. The figures of the robot's own computer are on the screen Parçalar."""

    def compose(self) -> ComposeResult:
        with Vertical(classes="window low"):
            yield Static("[b]Bu bilgisayar[/b]  [dim]Esc: kapat[/]")
            with VerticalScroll():
                yield Static("Bakılıyor…", id="figures")

    async def on_mount(self) -> None:
        from ..services.system_info_collector import get_system_info

        info = await asyncio.to_thread(get_system_info)
        inks, out = self.app.inks, Text()
        for title, value in (
            ("Sistem", info.os_name), ("Çekirdek", info.kernel), ("Adı", info.hostname), ("Açık", re.sub(r"(\d+)([dhms])\b", lambda part: f"{part[1]} {_UNITS[part[2]]}", info.uptime or "")),
            ("İşlemci", f"{info.cpu}, {info.cpu_cores} çekirdek, {info.cpu_freq}, {info.cpu_usage}"),
            ("Bellek", f"{info.memory} / {info.memory_total}"), ("Disk", f"{info.disk} / {info.disk_total}"),
            ("Ekran kartı", info.gpu), ("Adresi", info.local_ip), ("Python", info.python_version),
        ):
            known = bool(value) and str(value) not in {"Unknown", "N/A"}
            out.append(f"{title:<13}", inks.dim).append(f"{value if known else 'veri yok'}\n", inks.ink if known else inks.dim)
        self.query_one("#figures", Static).update(out)
