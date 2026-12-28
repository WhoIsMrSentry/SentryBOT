"""The screen Parçalar: six boxes, each with the picture that belongs to it."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Grid, VerticalScroll
from textual.widgets import Static

from .draw import NO_VALUE, bar, camera_picture, chart, comma, scale, way
from .flow import first_sounds
from .look import Inks, color_of
from .robot import Pulse, RobotError

Line = Tuple[str, Any]
Page = Dict[str, Any]
_BOXES = (("bas", "Baş ve gövde", "hareket"), ("sesler", "Ses", "ses"), ("gorus", "Görme", "gorme"),
          ("zihin", "Beyin", "beyin"), ("durum", "Hâl", "yuz"), ("makine", "Bilgisayar", "sistem"))
_CAMERA = 38, 14
_WIDE = 38


class Parts(VerticalScroll):
    """`tick` draws what the live picture holds; `ask` fetches the camera and the memory while the screen is open."""

    def __init__(self, modules: Mapping[str, Mapping[str, str]]) -> None:
        super().__init__(id="parts")
        self.modules = modules
        self._seen: Page = {}
        self._mind: Page = {}
        self._jpeg = b""

    def compose(self) -> ComposeResult:
        with Grid(id="boxes"):
            for name, title, _ in _BOXES:
                box = Static(id=f"box-{name}", classes="box")
                box.border_title = title
                yield box

    @property
    def inks(self) -> Inks:
        return self.app.inks

    async def ask(self, link: Any) -> None:
        """Without an answer the boxes go back to "veri yok" instead of showing an old picture."""
        try:
            self._seen = await link.ask("/runtime_console/page/kamera")
            self._mind = await link.ask("/runtime_console/page/hafiza")
            self._jpeg = await link.ask("/camera/snap") if self._seen["camera"]["sees"] else b""
        except RobotError:
            self._seen, self._mind, self._jpeg = {}, {}, b""
        if not isinstance(self._jpeg, bytes):
            self._jpeg = b""

    def tick(self, now: Mapping[str, Any], pulse: Pulse, there: bool, events: Sequence[Dict[str, Any]]) -> None:
        now = now if there else {}
        slow = now.get("slow") or {}
        parts = slow.get("parts") or {}
        self._body(now, parts)
        self._sound(now, parts, pulse, there)
        self._sight(now, parts)
        self._brain(events, slow)
        self._mood(now, slow, parts)
        self._computer(slow.get("host") or {}, pulse, there)

    def _put(self, name: str, lines: List[Line], picture: Optional[Text] = None) -> None:
        out = Text(no_wrap=True)
        if picture is not None:
            out.append_text(picture).append("\n\n")
        for title, value in lines:
            out.append(f"{title:<12}", self.inks.dim)
            if isinstance(value, Text):
                out.append_text(value)
            else:
                out.append(value, self.inks.dim if value == NO_VALUE else self.inks.ink)
            out.append("\n")
        module = next(module for box, _, module in _BOXES if box == name)
        box = self.query_one(f"#box-{name}", Static)
        box.styles.border_title_color = color_of(self.modules, module)
        box.update(out, layout=False)

    # --- the six boxes ------------------------------------------------------------------------------------------------

    def _body(self, now: Mapping[str, Any], parts: Mapping[str, Any]) -> None:
        reach = now.get("control") or {}
        (right, left), (low, high) = reach.get("pan") or (-55, 55), reach.get("tilt") or (-35, 25)
        pan, tilt = now.get("pan"), now.get("tilt")
        ears = [way(now.get(name), "öne", "arkaya") for name in ("earL", "earR")]
        lean = [now.get("pitch"), now.get("roll")]
        self._put("bas", [
            ("Yana", self._scale(None if pan is None else -pan, -left, -right, way(pan, "sola", "sağa"))),
            ("", Text(f"{'sol':<14}sağ", self.inks.dim)),
            ("Yukarı", self._scale(tilt, low, high, way(tilt, "yukarı", "aşağı"))),
            ("", Text(f"{'aşağı':<11}yukarı", self.inks.dim)),
            ("Kulaklar", NO_VALUE if NO_VALUE in ears else ears[0] if ears[0] == ears[1] else f"sol {ears[0]}, sağ {ears[1]}"),
            ("Eğim", NO_VALUE if None in lean else "düz" if max(map(abs, lean)) < 0.5 else f"boyuna {round(lean[0])}°, yana {round(lean[1])}°"),
            ("Önü", self._value(parts, "sonar", " boş")), ("Paletler", self._value(parts, "tracks")),
            ("Lazerler", self._value(parts, "lasers")), ("Kart", self._value(parts, "board")),
            ("Güç", (parts.get("board") or {}).get("detail") or NO_VALUE), ("Fan", (parts.get("fan") or {}).get("detail") or self._value(parts, "fan")),
        ])

    def _scale(self, value: Optional[float], low: float, high: float, words: str) -> Text:
        return scale(value, low, high, 16, self.inks.line, self.inks.good).append(f" {words}", self.inks.dim if value is None else self.inks.ink)

    def _value(self, parts: Mapping[str, Any], name: str, more: str = "") -> Any:
        part = parts.get(name)
        if not part:
            return NO_VALUE
        text = str(part["value"])
        if part["ok"]:
            return text if text == NO_VALUE else text + (more if text[:1].isdigit() else "")
        return Text(text, self.inks.dim if text == NO_VALUE else self.inks.warn)

    def _sound(self, now: Mapping[str, Any], parts: Mapping[str, Any], pulse: Pulse, there: bool) -> None:
        voice = self._mind.get("voice") or {}
        heard, wake = now.get("heard"), ", ".join(voice.get("wake_words") or [])
        lines = ((now.get("slow") or {}).get("lines")) or {}
        self._put("sesler", [
            ("Mikrofon", self._line(lines, "duyma")), ("Hoparlör", self._line(lines, "ses")),
            ("Uyandırma", f"“{wake}”" if wake else "kapalı" if voice.get("wake") is False else NO_VALUE),
            ("Ses nerede", way(heard, "solda", "sağda").replace("düz", "karşıda") if heard is not None else NO_VALUE),
            ("Tanıdığı", f"{len(voice['voices'])} ses" if "voices" in voice else NO_VALUE),
        ], self._history(list(pulse.microphone), color_of(self.modules, "duyma"), "Mikrofonun duyduğu", there and now.get("mic") is not None))

    def _line(self, lines: Mapping[str, Any], name: str) -> Any:
        line = lines.get(name)
        return NO_VALUE if not line else Text(line["text"], self.inks.warn if line["trouble"] else self.inks.ink)

    def _history(self, values: Sequence[float], color: str, title: str, known: bool) -> Text:
        if not known:
            return Text("\n" * 3 + f"{title}: {NO_VALUE}", self.inks.dim)
        return chart(values, 3, color).append(f"\n{title}, son 20 saniye", self.inks.dim)

    def _sight(self, now: Mapping[str, Any], parts: Mapping[str, Any]) -> None:
        seen, camera = self._seen.get("in_view") or [], self._seen.get("camera") or {}
        people = [one for one in seen if one.get("person")]
        who = ", ".join(one.get("name") or "tanımadığı biri" for one in people)
        things = ", ".join(one["label"] for one in seen if not one.get("person"))
        if self._jpeg:
            picture = self._picture(seen)
        else:
            why = str(camera.get("why") or "").strip()
            picture = Text("\n" * 3 + ("Kamera yok" if camera else f"Kamera: {NO_VALUE}") + (f"\n{why[:_WIDE * 2]}" if why else "") + "\n" * 3, self.inks.dim)
        known = bool(self._jpeg)
        self._put("gorus", [("Karşısında", (who or "kimse yok") if known else NO_VALUE), ("Eşyalar", (things or "yok") if known else NO_VALUE),
                            ("Aradığı", now.get("looks_for") or ("yok" if now else NO_VALUE))], picture)

    def _picture(self, seen: Sequence[Dict[str, Any]]) -> Text:
        try:
            return camera_picture(self._jpeg, seen, *_CAMERA, color_of(self.modules, "gorme"))
        except (OSError, ValueError):  # half a picture
            return Text("\n" * 3 + "Görüntü okunamadı" + "\n" * 3, self.inks.dim)

    def _brain(self, events: Sequence[Dict[str, Any]], slow: Mapping[str, Any]) -> None:
        firsts, persona = first_sounds(events), self._mind.get("persona") or {}
        if firsts:
            picture = chart(firsts, 3, color_of(self.modules, "beyin"), max(5.0, *firsts), wide=3)
            picture.append("\n" + " ".join(f"{comma(value, 1):<3}" for value in firsts), self.inks.dim)
            picture.append(f"\nson {len(firsts)} cevabın ilk sesi, saniye", self.inks.dim)
        else:
            picture = Text("\n" * 3 + "Henüz ölçülen cevap yok.", self.inks.dim)
        names = {one["id"]: one["name"] for one in persona.get("all") or []}
        counts = [f"{len(self._mind[key])} {name}" for key, name in (("people", "kişi"), ("things", "eşya"), ("facts", "bilgi")) if key in self._mind]
        self._put("zihin", [
            ("Durumu", self._line(slow.get("lines") or {}, "beyin")), ("Persona", names.get(persona.get("active"), persona.get("active")) or NO_VALUE),
            ("Model", persona.get("model") or NO_VALUE), ("Bildiği", ", ".join(counts) or NO_VALUE),
        ], picture)

    def _mood(self, now: Mapping[str, Any], slow: Mapping[str, Any], parts: Mapping[str, Any]) -> None:
        color, lines = color_of(self.modules, "yuz"), []
        for need in slow.get("needs") or []:
            lines += [(need["name"], bar(need["value"], 20, color, self.inks.track).append(f" %{need['value'] * 100:.0f}", self.inks.ink)), ("", "")]
        lcd = [row.strip() for row in now.get("lcd") or [] if row.strip()]
        self._put("durum", [
            *(lines or [("İstekleri", NO_VALUE), ("", "")]), ("Şimdi", now.get("word", "").lower() or NO_VALUE),
            ("Gözleri", self._value(parts, "eyes")), ("Işıkları", self._value(parts, "brows")),
            ("Ekranı", " ".join(lcd)[:26] or self._value(parts, "lcd")),
        ])

    def _computer(self, host: Mapping[str, Any], pulse: Pulse, there: bool) -> None:
        color, used = color_of(self.modules, "sistem"), host.get("cpu_pct")
        heat, total = host.get("cpu_temp_c"), host.get("mem_total_mb")
        processor = [f"%{comma(used)}"] if used is not None else []
        processor += [f"{comma(heat)} °C"] if heat is not None else []

        def share(value: Optional[float], text: str) -> Any:
            return NO_VALUE if value is None else bar(value / 100.0, 12, color, self.inks.track).append(f" {text}", self.inks.ink)

        memory = f"{comma(host['mem_used_mb'] / 1024, 1)} / {comma(total / 1024)} GB" if total else ""
        up = host.get("uptime_s")
        self._put("makine", [
            ("İşlemci", ", ".join(processor) or NO_VALUE), ("Bellek", share(host.get("mem_pct"), memory)),
            ("Disk", share(host.get("disk_pct"), f"{comma(host.get('disk_free_gb') or 0)} GB boş")),
            ("Açık", NO_VALUE if up is None else f"{up // 3600} saat {up % 3600 // 60} dakika"),
        ], self._history(list(pulse.processor), color, "İşlemci", there and used is not None))
