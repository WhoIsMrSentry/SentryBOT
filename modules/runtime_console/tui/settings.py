"""The screen Ayarlar: what is changed often, and below it every file of the settings."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import yaml
from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, VerticalScroll
from textual.widgets import Select, Static

from modules.common.yaml_values import save_values, value_at

from ..themes import get_theme_names, theme_title
from ..widgets.tab_config import TabConfig
from .draw import comma
from .robot import RobotError

_ROWS = (
    ("voice", "Konuşma sesi", "hemen değişir"), ("volume", "Ses düzeyi", "hemen değişir"),
    ("wake", "Uyandırma sözü", "robota seslenirken"), ("length", "Sesli cevap uzunluğu", "uzunsa sorup devam eder"),
    ("persona", "Persona", "konuşma tarzı ve modeli"), ("language", "Dil", "robot kapanana kadar"),
    ("detail", "Kayıt ayrıntısı", "yalnız bu ekran"), ("theme", "Tema", "T ile de değişir"),
)
_VOICE, _VOLUME = "speak.tts.piper.language_voices.tr", "speak.tts.volume"
_WAKE, _PERSONA = "speech.wakeword_required", "ollama_service.persona.default"
_LENGTH = ("agent.spoken_answer.sentences", "agent.spoken_answer.max_words", "agent.spoken_answer.long_max_words")
_VOICE_NAMES = {"ema": "EMA", "rick": "Rick", "tr": "Dfki", "tr-fahrettin": "Fahrettin", "tr-fettah": "Fettah"}
_LOADS_FOR_S = 30.0  # a voice is read from the disk before the robot answers


@dataclass(frozen=True)
class Choice:
    """A name, and the values it stands for: the place in agent.yaml and what is written there."""

    name: str
    values: Dict[str, Any] = field(default_factory=dict)


def _voices(cfg: Mapping[str, Any], root: Path) -> List[Choice]:
    """The voices whose files are there. One that speaks another language is not offered for Turkish."""
    piper = value_at(cfg, "speak.tts.piper") or {}
    others = {voice for language, voice in (piper.get("language_voices") or {}).items() if language != "tr"}
    files = {name: voice.get("model_path") or voice.get("model_dir") or "" for name, voice in (piper.get("voices") or {}).items()}
    return [Choice(_VOICE_NAMES.get(name, name), {_VOICE: name}) for name, file in files.items()
            if name not in others and file and (root / file).exists()]


def _personas(cfg: Mapping[str, Any], root: Path, known: Optional[List[Dict[str, Any]]]) -> List[Choice]:
    if known:
        return [Choice(str(one["name"]), {_PERSONA: one["id"]}) for one in known]
    folder = root / str(value_at(cfg, "ollama_service.persona.dir") or "")
    return [Choice(one.name, {_PERSONA: one.name}) for one in sorted(folder.glob("*")) if (one / "persona.txt").exists()]


def choices(cfg: Mapping[str, Any], root: Path, personas: Optional[List[Dict[str, Any]]] = None) -> Dict[str, List[Choice]]:
    return {
        "voice": _voices(cfg, root),
        "volume": [Choice(f"%{part}", {_VOLUME: part / 100}) for part in (100, 80, 60, 40, 20)],
        "wake": [Choice("önce söylenmeli", {_WAKE: True}), Choice("gerekmez, hep dinler", {_WAKE: False})],
        "length": [Choice(name, dict(zip(_LENGTH, values))) for name, values in
                   (("2-3 cümle", (3, 60, 250)), ("5-6 cümle", (6, 130, 250)), ("sınırsız", (0, 0, 0)))],
        "persona": _personas(cfg, root, personas),
        "language": [Choice("sorulan dilde", {"language": "follow_user"}), Choice("Türkçe", {"language": "tr"}), Choice("İngilizce", {"language": "en"})],
        "detail": [Choice("sade", {"detail": False}), Choice("ayrıntılı", {"detail": True})],
        "theme": [Choice(theme_title(name), {"theme": name}) for name in get_theme_names()],
    }


class Settings(VerticalScroll, can_focus=False):
    def __init__(self, root: Path) -> None:
        super().__init__(id="settings")
        self.root, self.file = root, root / "config" / "agent.yaml"
        self._choices: Dict[str, List[Choice]] = {}

    def compose(self) -> ComposeResult:
        with Grid(id="quick"):
            for name, title, hint in _ROWS:
                with Horizontal(classes="setting"):
                    yield Static(f"[b]{title}[/b]\n[dim]{hint}[/]", id=f"about-{name}")
                    yield Select([], prompt="veri yok", id=f"set-{name}", compact=True)
        yield Static("[b]Bütün ayar dosyaları[/b]  [dim]kaydedilen dosya robot yeniden başlayınca geçerli olur[/]", classes="title")
        yield TabConfig(root=self.root, id="files")

    async def refresh_choices(self) -> None:
        """Shows how things are now: as the running robot says it, else as the file says it."""
        cfg = await asyncio.to_thread(self._read)
        now, personas = await self._from_robot()
        self._choices = choices(cfg, self.root, personas)
        for name, offered in self._choices.items():
            places = {place for choice in offered for place in choice.values}
            here = {place: now.get(place, value_at(cfg, place)) for place in places}
            fits = next((index for index, choice in enumerate(offered) if choice.values == here), None)
            if fits is None and None not in here.values():
                offered.insert(0, Choice(self._own_name(here), here))
                fits = 0
            box = self.query_one(f"#set-{name}", Select)
            with box.prevent(Select.Changed):
                box.set_options([(choice.name, index) for index, choice in enumerate(offered)])
                if fits is not None:
                    box.value = fits

    @staticmethod
    def _own_name(values: Mapping[str, Any]) -> str:
        if _VOLUME in values:
            return f"%{comma(float(values[_VOLUME]) * 100)}"
        return str(next(iter(values.values()))) if len(values) == 1 else "kendi ayarınız"

    def _read(self) -> Dict[str, Any]:
        try:
            return yaml.safe_load(self.file.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return {}

    async def _from_robot(self) -> Any:
        now: Dict[str, Any] = {"detail": self.app.deep, "theme": self.app.theme}
        link = self.app.link
        if not link.open:
            return now, None
        try:
            keys = (await link.ask("/config/runtime/list")).get("keys") or []
            persona = (await link.ask("/runtime_console/page/hafiza"))["persona"]
        except RobotError:
            return now, None
        now.update({f"{key['module']}.{key['name']}": key["value"] for key in keys})
        now.update({_PERSONA: persona["active"], "language": persona["language"]})
        return now, persona["all"]

    def on_select_changed(self, message: Select.Changed) -> None:
        if not isinstance(message.value, int):
            return
        name = (message.select.id or "").removeprefix("set-")
        self.app.attempt(self._change(name, self._choices[name][message.value]))

    async def _change(self, name: str, choice: Choice) -> None:
        if name == "theme":
            self.app.use_theme(choice.values["theme"])
        elif name == "detail":
            self.app.show_detail(choice.values["detail"])
        else:
            title = next(title for row, title, _ in _ROWS if row == name)
            try:
                after = await self._apply(name, choice)
            except (OSError, KeyError, ValueError, yaml.YAMLError) as error:
                await self.refresh_choices()
                why = "config/agent.yaml okunamıyor, içinde yazım hatası var" if isinstance(error, yaml.YAMLError) else error
                raise RobotError(f"{title} kaydedilemedi: {why}") from error
            except RobotError:
                await self.refresh_choices()
                raise
            self.app.tell(f"{title}: {choice.name}.{after}")

    async def _apply(self, name: str, choice: Choice) -> str:
        """First the running robot, then the file. What the robot refuses is not written down either."""
        link = self.app.link
        if link.open:
            await self._tell_robot(name, choice.values)
        elif name == "language" or not link.is_here:
            raise RobotError("Robota ulaşılamıyor.")
        if name == "language":
            return ""
        if not link.is_here:
            return " Robot yeniden başlayınca eski değerine döner."
        await asyncio.to_thread(save_values, self.file, choice.values)
        return "" if link.open else " Robot açılınca geçerli olur."

    async def _tell_robot(self, name: str, values: Mapping[str, Any]) -> None:
        link = self.app.link
        if name == "persona":
            await link.call("/agent/persona/select", {"name": values[_PERSONA]}, timeout=_LOADS_FOR_S)
        elif name == "language":
            active = (await link.ask("/runtime_console/page/hafiza"))["persona"]["active"]
            await link.call("/agent/persona/select", {"name": active, "response_language": values["language"]}, timeout=_LOADS_FOR_S)
        else:
            for place, value in values.items():
                await link.call("/config/runtime/set", {"key": place, "value": value, "actor": "terminal"}, timeout=_LOADS_FOR_S)
