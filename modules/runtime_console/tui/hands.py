"""The screen Kumanda: what a person can take in hand from the terminal."""
from __future__ import annotations

import time
from typing import Any, Dict, Mapping, Optional, Tuple

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Static

from .draw import aim, comma, looks
from .flow import Plate
from .look import ROBOT, STOPPED

_PLACES = ("", "up", "", "left", "mid", "right", "", "down", "")
_WAYS = {"up": (0, 1), "left": (1, 0), "mid": (0, 0), "right": (-1, 0), "down": (0, -1)}  # to the left, up or ahead
_MOODS = (("neutral", "Sakin"), ("joy", "Mutlu"), ("curiosity", "Meraklı"), ("sleepy", "Uykulu"))
_LIGHTS = (("", "Duruma göre"), ("ec4899", "Pembe"), ("38c8ff", "Camgöbeği"), ("34d399", "Yeşil"), ("fbbf24", "Kehribar"), ("ffffff", "Beyaz"))
_EARS = (("30", "Öne"), ("0", "Dik"), ("-30", "Arkaya"))
_TESTED = {
    "camera": "kamera", "arduino": "ana kart", "neopixel": "ışıklar", "speech": "mikrofon", "speak": "hoparlör",
    "wakeword": "adını duyma", "oled_faces": "göz ekranı", "agent_core": "beyin", "autonomy": "otonomi",
}
_BETWEEN_ORDERS_S = 0.12  # at most eight orders a second for the head
_REMEMBERS_S = 1.5  # presses that follow each other count from where the last one wanted to go


class Hands(Horizontal, can_focus=True):
    BINDINGS = [
        *(Binding(name, f"look({side}, {up})", show=False, priority=True) for name, (side, up) in _WAYS.items() if name != "mid"),
        *(Binding(f"shift+{name}", f"roll({up}, {side})", show=False, priority=True) for name, (side, up) in _WAYS.items() if name != "mid"),
    ]

    def __init__(self, cfg: Mapping[str, Any], roll_s: float) -> None:
        super().__init__(id="hands")
        self._pan_step, self._tilt_step = float(cfg["pan_step"]), float(cfg["tilt_step"])
        self._roll_s = roll_s
        self._now: Mapping[str, Any] = {}
        self._target: Tuple[float, float, float] = (0.0, 0.0, 0.0)  # pan, tilt and when it was asked for
        self._waits, self._rolls_until = False, 0.0

    def compose(self) -> ComposeResult:
        with Vertical(classes="side"):
            yield Plate()
            yield Static(id="aim")
        with VerticalScroll(id="grips", can_focus=False):
            yield Static(id="missing")
            with Horizontal(classes="row"):
                yield from self._pad("look", "Baş", "yön tuşları", ("▲ Yukarı", "◀ Sola", "Ortala", "Sağa ▶", "▼ Aşağı"))
                yield from self._pad("roll", "Paletler", f"Shift + yön, her basış {comma(self._roll_s, 1)} sn", ("▲ İleri", "◀ Dön", "Dur", "Dön ▶", "▼ Geri"))
            yield from self._row("Yüz ifadesi", ((name, f"mood-{mood}") for mood, name in _MOODS))
            yield from self._row("Işık rengi", ((Text.assemble(("● ", f"#{ink}" if ink else "dim"), name), f"light-{ink}") for ink, name in _LIGHTS))
            with Horizontal(classes="row"):
                with Vertical():
                    yield from self._row("Kulaklar", ((name, f"ears-{angle}") for angle, name in _EARS))
                with Vertical():
                    yield from self._row("Lazerler", (("Yak", "laser-on"), ("Söndür", "laser-off")))
            yield from self._row("Robot", (("Kendini sına", "do-test"), ("Sustur", "do-hush"), ("Yeniden başlat", "do-restart"), ("Kapat", "do-off"), ("Durdur", "do-stop")))

    @staticmethod
    def _pad(what: str, title: str, hint: str, names: Tuple[str, ...]) -> ComposeResult:
        left = iter(names)
        with Vertical():
            yield Static(f"[b]{title}[/b]  [dim]{hint}[/]", classes="title")
            with Grid(classes="pad"):
                for place in _PLACES:
                    yield Button(next(left), id=f"{what}-{place}") if place else Static()

    @staticmethod
    def _row(title: str, buttons: Any) -> ComposeResult:
        yield Static(f"[b]{title}[/b]", classes="title")
        with Horizontal(classes="row"):
            for name, what in buttons:
                yield Button(name, id=what)

    # --- the live part ------------------------------------------------------------------------------------------------

    def tick(self, now: Mapping[str, Any], there: bool) -> None:
        self._now = now if there else {}
        inks, pan, tilt = self.app.inks, self._now.get("pan"), self._now.get("tilt")
        self.query_one(Plate).show(now, there, inks)
        out = Text.assemble(("Baktığı yer  ", f"bold {inks.ink}"), (looks(pan, tilt), inks.soft), "\n")
        self.query_one("#aim", Static).update(out.append_text(aim(pan, tilt, self._now.get("control") or {}, inks.line, ROBOT)), layout=False)
        missing = self.query_one("#missing", Static)
        text = ("Robota ulaşılamıyor; buradaki düğmeler şu an iş görmez." if not there else
                "Kart bağlı değil; baş, paletler ve lazerler oynamaz." if (now.get("slow") or {}).get("board") is False else "")
        missing.display = bool(text)
        missing.update(Text(f"⚠ {text}", inks.warn))
        stopped = self._now.get("state") == "dur"
        button = self.query_one("#do-stop", Button)
        button.label = "Devam et" if stopped else "Durdur"
        button.styles.color = inks.good if stopped else STOPPED

    # --- orders -------------------------------------------------------------------------------------------------------

    def on_button_pressed(self, message: Button.Pressed) -> None:
        what, _, value = (message.button.id or "").partition("-")
        message.stop()
        if what == "look":
            self.action_look(*_WAYS[value])
        elif what == "roll":
            self.action_roll(*reversed(_WAYS[value]))
        elif what == "mood":
            self._call("/expression/express", {"emotion": value, "modalities": ["leds", "oled", "ears"], "duration_s": 6, "force": True})
        elif what == "light":
            self._light(value)
        elif what == "ears":
            angle = 90 - int(value)  # the robot counts servo degrees, and less is forward
            self._call(f"/piservo/set?left={angle}&right={angle}")
        elif what == "laser":
            self._order("laser", on=value == "on", both=True, wait=False)
        elif value == "test":
            self.app.attempt(self._test())
        else:
            self.app.run_worker(self.app.run_action(f"app.{value}"))

    def _call(self, path: str, body: Optional[Dict[str, Any]] = None) -> None:
        self.app.attempt(self.app.link.call(path, body))

    def _order(self, action: str, **values: Any) -> None:
        self.app.attempt(self.app.link.order(action, **values))

    def _light(self, ink: str) -> None:
        """The colour stays until another one is chosen, or the lights follow the robot again."""
        if ink:
            red, green, blue = (int(ink[i : i + 2], 16) for i in (0, 2, 4))
            self._call(f"/neopixel/fill?r_={red}&g={green}&b={blue}&order=true")
        else:
            self._call("/neopixel/animate", {"name": "BREATHE", "order": True})

    def action_look(self, side: int, up: int) -> None:
        now = time.monotonic()
        pan, tilt, asked = self._target
        if now - asked > _REMEMBERS_S:
            pan, tilt = self._now.get("pan") or 0.0, self._now.get("tilt") or 0.0
        reach = self._now.get("control") or {}
        (right, left), (low, high) = reach.get("pan") or (-55, 55), reach.get("tilt") or (-35, 25)
        if side or up:
            pan = max(right, min(left, pan + side * self._pan_step))
            tilt = max(low, min(high, tilt + up * self._tilt_step))
        else:
            pan = tilt = 0.0
        self._target = (pan, tilt, now)
        if not self._waits:  # else the order that waits takes the newest place with it
            self._waits = True
            self.set_timer(_BETWEEN_ORDERS_S, self._turn_head)

    def _turn_head(self) -> None:
        self._waits = False
        self._order("track", head_pan=90 - self._target[0], head_tilt=90 - self._target[1], wait=False)

    def action_roll(self, ahead: int, left: int) -> None:
        """One short step for each press: a terminal does not tell when a key is let go. The board stops by itself."""
        if not (ahead or left):
            self._rolls_until = 0.0
            self._order("drive", value=0, wait=False)
            return
        now, drive = time.monotonic(), (self._now.get("control") or {}).get("drive")
        if drive is None:
            self.app.tell("Robota ulaşılamıyor.", "error")
        elif now >= self._rolls_until:
            self._rolls_until = now + drive["ttl_ms"] / 1000
            there = bool((self._now.get("slow") or {}).get("board"))
            self._order("drive", value=ahead * drive["speed"], turn=-left * drive["turn"], ttl_ms=drive["ttl_ms"], sit=True, wait=there)

    async def _test(self) -> None:
        self.app.tell("Robot kendini sınıyor.")
        answer = await self.app.link.ask("/diagnostics/run", {}, timeout=60)
        failed, slow = (", ".join(_TESTED.get(name, name) for name in answer.get(key) or []) for key in ("failed", "degraded"))
        if failed:
            self.app.tell(f"Cevap vermeyen: {failed}", "warning")
        else:
            self.app.tell(f"Yavaş cevap veren: {slow}" if slow else "Sınama bitti, hepsi cevap veriyor.")
