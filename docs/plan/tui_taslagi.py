"""SentryBOT TUI taslağı: gerçek Textual ekranı, örnek veri. Robota bağlanmaz, hiçbir dosyaya yazmaz.

Çalıştırma: .venv/Scripts/python.exe docs/plan/tui_taslagi.py
"""

from __future__ import annotations

import math
import random
import time

from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.command import CommandPalette
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.theme import Theme
from textual.widgets import Button, ContentSwitcher, Input, ListItem, ListView, Select, Static

MOD = {"duyma": ("Duyma", "#5aa8ff"), "beyin": ("Beyin", "#b3a5ff"), "ses": ("Ses", "#2fd9b5"), "hafiza": ("Hafıza", "#ff7fb1"),
       "gorme": ("Görme", "#ff8a4a"), "yuz": ("Yüz", "#f0b13a"), "hareket": ("Hareket", "#4ad462"), "otonomi": ("Otonomi", "#7fd0e8"), "sistem": ("Sistem", "#a9b4c1")}
STATE = {"bosta": ("Boşta", "otonomi", "etrafa bakınıyor"), "dinliyor": ("Dinliyor", "duyma", "“Anahtarım nerede?”"), "dusunuyor": ("Düşünüyor", "beyin", "hafızasına bakıyor"),
         "ariyor": ("Arıyor", "gorme", "odayı soldan sağa tarıyor"), "konusuyor": ("Konuşuyor", "ses", "“Buldum. Masanın solunda, bardağın yanında.”"), "dur": ("Durduruldu", "sistem", "motorlar ve servolar kapalı")}
BUSY = {"bosta": {"otonomi": "etrafa bakınıyor"}, "dinliyor": {"duyma": "yazıya çeviriyor", "yuz": "gözler açık"}, "dusunuyor": {"beyin": "cevap hazırlıyor", "hafiza": "2 not buldu"},
        "ariyor": {"gorme": "anahtar arıyor", "hareket": "baş dönüyor"}, "konusuyor": {"ses": "EMA sesi çalıyor", "yuz": "sesle uyumlu"}, "dur": {"hareket": "durduruldu"}}
REST = {"duyma": "adını bekliyor", "beyin": "hazır", "ses": "hazır", "hafiza": "128 not", "gorme": "kimse yok", "yuz": "sakin", "hareket": "duruyor", "otonomi": "bekliyor"}
RED, WARN, DIM, SOFT, INK = "#ff5d5d", "#ffd166", "#8b9aa4", "#b7c4cc", "#eef3f5"
BLOCKS = " ▁▂▃▄▅▆▇█"

# (saat, modül, cümle, düzey, teknik ayrıntı) ya da konuşma: (saat, soru, adımlar, cevap, süreler, ayrıntı)
LOG = [
    ("16:57:02", "sistem", "Robot açıldı: 27 modül hazır", "", "bootstrap: 27 modules mounted in 3.9 s"),
    ("16:57:18", "duyma", "Adını duydu, dinliyor", "", "wakeword: hey_mycroft score=0.91"),
    ("16:57:21", "lütfen kendini tanıt", [], "Merhaba! Ben SentryBOT, senin masaüstü yoldaşınım.", [("duyma", 1.4), ("beyin", 1.5)], "speech.answering 1354 ms\nagent.context_done 1909 ms\ntts.chunk_start 2920 ms"),
    ("16:58:20", "gorme", "Tanıdık kişi göründü, izlemeye başladı", "", "vision.tracks: id=3 known=true distance=1.2 m"),
    ("16:59:23", "GitHub hesabını incele", [("beyin", "GitHub sayfasını okudu", "1,8 sn"), ("hafiza", "2 not buldu", "0,1 sn")], "Üç projen öne çıkıyor. Hangisini anlatayım?", [("duyma", 1.1), ("hafiza", 0.1), ("beyin", 3.5)], "agent.tools: fetch_page(…) 1804 ms\nmemory.search: 2 hits\ntts.chunk_start 4725 ms"),
    ("16:59:58", "hareket", "Kart 3 sn cevap vermedi, yeniden bağlandı", "warn", "esp_http: request timed out; retry in 2s\nesp_http: link up"),
    ("17:00:29", "persona değiştir", [("beyin", "Persona listesine baktı", "0,1 sn")], "Şu an glados açık. sentry'ye geçeyim mi?", [("duyma", 0.7), ("beyin", 1.9)], "agent.tools: list_personas({})"),
    ("17:01:31", "ses", "Hoparlör 0,2 sn kesildi", "err", "ALSA lib pcm.c: underrun occurred"),
]
PLAY = [(0, "bosta"), (5, "dinliyor"), (8, "dusunuyor"), (10, "ariyor"), (16, "konusuyor"), (22, "bosta"), (30, None)]
ANSWER = ("17:02:10", "Anahtarım nerede?", [("hafiza", "Son görülen yer: masa", "0,1 sn"), ("gorme", "Anahtarı gördü", "6,2 sn")], "Buldum. Masanın solunda, bardağın yanında.", [("duyma", 0.6), ("hafiza", 0.1), ("beyin", 1.2), ("gorme", 6.2)], "vision.find: object=key state=found after 6.2 s")


def color(state: str) -> str:
    return RED if state == "dur" else MOD[STATE[state][1]][1]


def mix(a: str, b: str, k: float) -> str:
    pa, pb = (tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in (a, b))
    k = max(0.0, min(1.0, k))
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(pa, pb))


def spark(values, c: str, top: float = 1.0) -> Text:
    return Text("".join(BLOCKS[max(1, min(8, round(v / top * 8)))] for v in values), style=c)


def bar(value: float, width: int, c: str) -> Text:
    full = value * width
    whole = int(full)
    part = "" if whole >= width else " ▏▎▍▌▋▊▉"[int((full - whole) * 8)]
    return Text.assemble(("█" * whole + part, f"{c} on #26323a"), (" " * (width - whole - len(part)), "on #26323a"))


def chart(values, rows: int, wide: int, c: str, top: float = 1.0) -> Text:
    """Birkaç satır yüksekliğinde sütun grafiği."""
    out = Text(no_wrap=True)
    for row in range(rows - 1, -1, -1):
        for v in values:
            k = max(0, min(8, round((v / top * rows - row) * 8)))
            out.append((BLOCKS[k] if k or row else "▁") * wide + (" " if wide > 1 else ""), c)
        out.append("\n" if row else "")
    return out


def pixels(px) -> Text:
    """İki noktayı bir harfe sığdırır: üst yarı ve alt yarı ayrı renk."""
    out = Text(no_wrap=True)
    for y in range(0, len(px), 2):
        for up, down in zip(px[y], px[y + 1]):
            out.append("▀", f"{up} on {down}")
        out.append("\n" if y < len(px) - 2 else "")
    return out


class Robot:
    """Örnek robot: web taslağıyla aynı kısa hikâyeyi oynar."""

    def __init__(self) -> None:
        self.state, self.t0, self.hand = "bosta", time.monotonic(), {}
        self.act = {m: [random.random() * .12 for _ in range(12)] for m in REST}
        self.cpu, self.firsts = [.2 + random.random() * .15 for _ in range(60)], [2.9, 1.8, 4.7, 2.6, 2.2, 3.1, 1.9, 2.4]
        self.mic = [.05] * 60
        self.need = {"Merak": .62, "Enerji": .81, "İlgi isteği": .48}

    def pose(self) -> tuple[float, float]:
        t = time.monotonic()
        base = {"bosta": (18 * math.sin(t * .5), 3), "dinliyor": (26, 5), "dusunuyor": (-13, 13), "ariyor": (46 * math.cos(t * .9), -6), "konusuyor": (9, 3 + 3 * math.sin(t * 6)), "dur": (0, 0)}[self.state]
        return self.hand.get("pan", base[0]), self.hand.get("tilt", base[1])

    def leds(self) -> list[float]:
        """23 ışığın parlaklığı: 0-6 yuvarlak, 7-14 sağ kaş, 15-22 sol kaş."""
        t, s, out = time.monotonic(), self.state, []
        voice = max(0, math.sin(t * 9)) * (.6 + .4 * math.sin(t * 2.3))
        for i in range(7):
            out.append({"dusunuyor": ((i / 6 - t * .9) % 1) ** 3 if i else .3, "konusuyor": .2 + .8 * voice, "dur": .9}.get(s, .5 + .2 * math.sin(t * 1.4)))
        for i in range(16):
            x = (i + 8) / 15 if i < 8 else (i - 8) / 15
            out.append({"ariyor": math.exp(-((x - .5 - .5 * math.sin(t * 2.2)) * 7) ** 2) + .05, "konusuyor": .95 if abs(x - .5) < voice * .55 else .1, "dinliyor": .25 + .75 * max(0, math.sin(t * 4 + abs(x - .5) * 9)), "dur": .9}.get(s, .35 + .15 * math.sin(t * 1.4 + x * 4)))
        return out


class Face(Static):
    """Robotun yüzü: 44x20 renkli nokta, yarım blok harflerle."""

    W, H = 44, 20

    def draw(self, r: Robot) -> Text:
        px = [["#e4eaf2"] * self.W for _ in range(self.H)]
        c, leds, t = r.hand.get("led") or ("#38c8ff" if r.state == "bosta" else color(r.state)), r.leds(), time.monotonic()

        def disc(cx, cy, rad, col):
            for y in range(self.H):
                for x in range(self.W):
                    if (x + .5 - cx) ** 2 + (y + .5 - cy) ** 2 < rad * rad:
                        px[y][x] = col

        for i in range(8):
            for x0, k in ((3, 15), (31, 7)):
                for y in (3, 4):
                    px[y][x0 + i] = mix("#26343d", c, leds[k + i])
        for y in range(2, 8):
            for x in range(16, 28):
                px[y][x] = "#03080f"
        pan, tilt = r.pose()
        dx, dy = round(max(-1, min(1, pan / 24))), -1 if tilt > 10 else 0
        mood = r.hand.get("mood")
        shut = r.state != "dur" and (t % 4.6 < .16 or mood == "Uykulu")
        for ex in (18, 23):
            for y in ([5] if shut else range(3 + dy, 6 + dy + (1 if r.state in ("dinliyor", "ariyor") else 0))):
                for x in range(3):
                    smile = mood == "Mutlu" and not shut and (y > 4 + dy or (y == 4 + dy and x == 1)) and not (y == 5 + dy and x != 1)
                    px[y][ex + x + dx] = "#03080f" if smile or (r.state == "dur" and (x + y) % 2) else "#38c8ff"
        disc(8.5, 13.5, 4.4, "#c3ced9"), disc(8.5, 13.5, 3.2, "#1e293b"), disc(8.5, 13.5, 1.6, "#0a1018")
        for y in range(11, 17):
            for x in range(20, 24):
                px[y][x] = "#0b1120"
        px[13][21] = px[13][22] = px[14][21] = px[14][22] = "#475569"
        disc(35.5, 13.5, 4.4, "#182234")
        for i in range(7):
            a = math.radians(-90 + (i - 1) * 60)
            x, y = (35.5 + math.cos(a) * 2.7, 13.5 + math.sin(a) * 2.7) if i else (35.5, 13.5)
            px[int(y)][int(x)] = mix("#26343d", c, leds[i])
        bg = self.app.theme_variables.get("panel", "#141c21")
        for x, y in ((0, 0), (1, 0), (0, 1), (self.W - 1, 0), (self.W - 2, 0), (self.W - 1, 1), (0, self.H - 1), (1, self.H - 1), (0, self.H - 2), (self.W - 1, self.H - 1), (self.W - 2, self.H - 1), (self.W - 1, self.H - 2)):
            px[y][x] = bg
        return pixels(px)


class Tui(App):
    TITLE = "SentryBOT"
    CSS = """
    Screen { background: $background; color: $foreground; }
    #top { height: 3; padding: 1 2 0 2; background: $panel; }
    #tabs { height: 2; background: $panel; padding: 0 1; }
    #tabs Static { width: auto; padding: 0 2; margin-right: 1; color: $text-muted; }
    #tabs Static.on { background: $foreground; color: $background; text-style: bold; }
    #tabs Static:hover { color: $foreground; } #tabs Static.on:hover { color: $background; }
    ContentSwitcher { height: 1fr; }
    .side { width: 48; background: $panel; padding: 1 2; }
    #right { width: 42; background: $panel; padding: 1 2; }
    Face { height: 10; width: 44; }
    #hal { height: 5; margin-top: 1; } #mods { height: auto; margin-top: 1; }
    ListView { background: $background; padding: 1 1; height: 100%; scrollbar-size-vertical: 1; } ListItem { background: $background; padding: 0 2; height: auto; }
    ListView:focus { background-tint: transparent 0%; } VerticalScroll { scrollbar-size-vertical: 1; } ListItem.talk { background: $panel; margin: 1 0; } #flow { background: $background; }
    ListView > ListItem.-highlight { background: $surface; } ListView:focus > ListItem.-highlight { background: $surface; border-left: thick $accent; padding: 0 1; }
    #turn { height: auto; } #speeds { height: auto; margin-top: 1; } #detail { height: auto; margin-top: 1; }
    #partsview { padding: 1 2; } #parts { grid-size: 3; grid-gutter: 1 2; grid-rows: 16; height: auto; } .part { background: $panel; padding: 1 2; height: 16; }
    #drive { padding: 1 2; } #drive .side { height: 100%; } #hands { padding: 0 3; } #hands Static { height: auto; margin-bottom: 1; } #hands .row Vertical { width: 46; height: auto; }
    Button { margin: 0 1 1 0; min-width: 12; background: $surface; border: none; height: 3; } Button:hover, Button:focus { background: $foreground; color: $background; }
    .row { height: auto; } .pad { grid-size: 3 3; width: 42; height: 11; grid-gutter: 0 1; margin-bottom: 1; } .pad Button { width: 100%; margin: 0; }
    #conf { padding: 1 3; } #confs { grid-size: 2; grid-gutter: 0 4; grid-rows: 4; height: auto; } #conf Horizontal { height: 4; } #conf Horizontal > Static { width: 30; padding: 0; } #conf Select { width: 1fr; height: 1; }
    Input { border: none; height: 3; padding: 1 2; background: $surface; } #keys { height: 1; padding: 0 2; background: $panel; color: $text-muted; }
    .narrow #right { display: none; } .short #hal { display: none; } .narrow .side { width: 48; } .slim .side { display: none; } .narrow #parts { grid-size: 2; } .slim #parts { grid-size: 1; } .narrow #confs { grid-size: 1; }
    """
    BINDINGS = [Binding(k, a, d, show=False) for k, a, d in [("1", "tab('flow')", "Akış"), ("2", "tab('partsview')", "Parçalar"), ("3", "tab('drive')", "Kumanda"), ("4", "tab('conf')", "Ayarlar"),
                ("e", "only", "Yalnız sorunlar"), ("d", "deep", "Ayrıntı"), ("slash", "find", "Ara"), ("t", "look", "Tema"), ("x", "stop", "Durdur"), ("escape", "back", "Listeye dön"), ("q", "quit", "Çık")]]

    def __init__(self) -> None:
        super().__init__()
        self.r, self.step, self.only, self.deep, self.find, self.off, self.items, self.opened = Robot(), 0, False, False, "", set(), list(LOG), []

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        with Horizontal(id="tabs"):
            for i, (k, n) in enumerate([("flow", "Akış"), ("partsview", "Parçalar"), ("drive", "Kumanda"), ("conf", "Ayarlar")], 1):
                yield Static(f"{i} {n}", id=f"t-{k}", classes="on" if i == 1 else "")
        with ContentSwitcher(initial="flow", id="pages"):
            with Horizontal(id="flow"):
                with Vertical(classes="side"):
                    yield Face()
                    yield Static(id="hal")
                    yield Static(id="mods")
                yield ListView(id="list")
                with VerticalScroll(id="right"):
                    yield Static(id="turn")
                    yield Static(id="speeds")
                    yield Static(id="detail")
            with VerticalScroll(id="partsview"):
                with Grid(id="parts"):
                    for k in ("bas", "sesler", "gorus", "zihin", "duygu", "makine"):
                        yield Static(id=f"p-{k}", classes="part")
            with Horizontal(id="drive"):
                with Vertical(classes="side"):
                    yield Face()
                    yield Static(id="aim")
                with VerticalScroll(id="hands"):
                    with Horizontal(classes="row"):
                        for title, prefix, names in (("[b]Baş[/b]  [dim]yön tuşları da çalışır[/dim]", "h", ("▲ Yukarı", "◀ Sola", "Ortala", "Sağa ▶", "▼ Aşağı")), ("[b]Paletler[/b]  [dim]her basışta yarım saniye[/dim]", "w", ("▲ İleri", "◀ Dön", "Dur", "Dön ▶", "▼ Geri"))):
                            with Vertical():
                                yield Static(title)
                                with Grid(classes="pad"):
                                    for n, i in zip(("", names[0], "", names[1], names[2], names[3], "", names[4], ""), ("", "up", "", "left", "mid", "right-b", "", "down", "")):
                                        yield Button(n, id=f"{prefix}-{i}") if i else Static()
                    yield Static("[b]Yüz ifadesi[/b]")
                    with Horizontal(classes="row"):
                        for i, n in enumerate(("Otomatik", "Sakin", "Mutlu", "Uykulu")):
                            yield Button(n, id=f"m-{i}")
                    yield Static("[b]Işık rengi[/b]")
                    with Horizontal(classes="row"):
                        for n, c in (("Duruma göre", ""), ("Pembe", "ec4899"), ("Camgöbeği", "38c8ff"), ("Yeşil", "34d399"), ("Kehribar", "fbbf24")):
                            yield Button(Text.assemble(("● ", f"#{c}" if c else SOFT), n), id=f"l-{c or 'auto'}")
                    yield Static("[b]Robot[/b]")
                    with Horizontal(classes="row"):
                        for n, i in (("Kendini sına", "test"), ("Yeniden başlat", "again"), ("Kapat", "off"), ("Durdur", "stop")):
                            yield Button(n, id=f"r-{i}")
            with VerticalScroll(id="conf"):
                with Grid(id="confs"):
                    for n, d, opts in (("Konuşma sesi", "hemen değişir", ["EMA", "Rick", "Piper"]), ("Ses düzeyi", "hemen değişir", ["%70", "%40", "%100"]), ("Uyandırma sözü", "konuşma için gerekli mi", ["zorunlu", "serbest"]), ("Sesli cevap uzunluğu", "uzunsa sorup devam eder", ["2-3 cümle", "sınırsız"]),
                                       ("Persona", "konuşma tarzı", ["glados", "sentry"]), ("Dil", "robotun dili", ["Türkçe", "İngilizce"]), ("Kayıt ayrıntısı", "yalnız bu ekran", ["sade", "ayrıntılı"]), ("Tema", "T ile de değişir", ["Sade", "Robot", "Kırmızı"])):
                        with Horizontal():
                            yield Static(Text.assemble((n, "bold"), "\n", (d, DIM)))
                            yield Select([(o, o) for o in opts], value=opts[0], allow_blank=False, compact=True)
                yield Static(Text("Öbür bütün ayarlar için bugünkü dosya düzenleyici burada kalır.", DIM))
        yield Input(placeholder="Robota yazın, Enter ile gönderin", id="ask")
        yield Static(id="keys")

    def on_mount(self) -> None:
        base = dict(foreground=INK, warning=WARN, error=RED, success="#4ad462", dark=True)
        for name, bg, panel, surface, accent in (("sade", "#0d1317", "#141c21", "#1f2a31", "#38c8ff"), ("robot", "#17120a", "#211a0f", "#33281a", "#f2b632"), ("kirmizi", "#0a0306", "#1c0810", "#220c15", "#fa1e4e")):
            self.register_theme(Theme(name=name, primary=accent, accent=accent, background=bg, panel=panel, surface=surface, **base))
        self.theme = "sade"
        self.fill()
        self.query_one("#list").focus()
        self.set_interval(.1, self.tick)
        self.set_interval(.6, self.pulse)
        self.on_resize()

    def on_resize(self, _=None) -> None:
        self.screen.set_class(self.size.width < 142, "narrow")
        self.screen.set_class(self.size.width < 96, "slim")
        self.screen.set_class(self.size.height < 38, "short")

    # ---- akış ----
    def line(self, e):
        """Bir olay tek satır; bir konuşma tek blok. Uzun cümle kendi sütununda kırılır."""
        g = Table.grid(padding=(0, 2, 0, 0), expand=True)
        g.add_column(width=8), g.add_column(width=7), g.add_column(ratio=1), g.add_column(justify="right", no_wrap=True)
        when = Text(e[0], DIM)
        if len(e) == 5:
            _, m, x, lvl, _raw = e
            sign = {"warn": ("⚠ ", WARN), "err": ("✖ ", RED)}.get(lvl, "")
            g.add_row(when, Text(MOD[m][0], f"bold {MOD[m][1]}"), Text.assemble(sign, (x, sign[1] if sign else INK)))
        else:
            _, q, steps, a, spans, _raw = e
            g.add_row(when, Text("Siz", "bold"), Text(q, "bold"))
            for m, x, d in steps:
                if m not in self.off:
                    g.add_row("", Text(MOD[m][0], MOD[m][1]), Text(x, SOFT), Text(d, DIM))
            g.add_row("", Text("Robot", "bold #38c8ff"), Text(a, INK), Text(f"{sum(s for _, s in spans):.1f} sn".replace(".", ","), DIM))
        if self.deep or e in self.opened:
            g.add_row("", "", Text(e[-1], DIM))
        return g

    def fill(self) -> None:
        self.run_worker(self.refill(), exclusive=True, group="fill")

    async def refill(self) -> None:
        box, keep = self.query_one("#list", ListView), self.query_one("#list", ListView).index
        was = getattr(self, "shown", [])
        self.shown = [e for e in self.items if not (self.only and not (len(e) == 5 and e[3])) and not (len(e) == 5 and e[1] in self.off) and self.find in str(e).lower()]
        await box.clear()
        await box.extend([ListItem(Static(self.line(e)), classes="talk" if len(e) == 6 else "") for e in self.shown])
        if self.shown:
            box.index = keep if self.shown == was and keep is not None else len(self.shown) - 1
            box.scroll_end(animate=False) if self.shown != was else None

    def on_list_view_selected(self, ev: ListView.Selected) -> None:
        e = self.shown[ev.list_view.index]
        self.opened = [x for x in self.opened if x != e] if e in self.opened else [*self.opened, e]
        ev.item.query_one(Static).update(self.line(e))

    def on_list_view_highlighted(self, ev: ListView.Highlighted) -> None:
        i = ev.list_view.index
        if i is None or i >= len(self.shown):
            return
        e = self.shown[i]
        turn = e if len(e) == 6 else next((x for x in reversed(self.items) if len(x) == 6), None)
        out = Text.assemble(("Konuşmanın süresi\n", "bold"), (f"“{turn[1]}”\n\n", SOFT))
        top = max(s for _, s in turn[4])
        for m, s in turn[4]:
            out.append_text(Text.assemble((f"{MOD[m][0]:<8}", MOD[m][1]), bar(max(.03, s / top), 22, MOD[m][1]), (f" {s:.1f} sn\n".replace(".", ","), INK)))
        self.query_one("#turn", Static).update(out)
        self.query_one("#detail", Static).update(Text.assemble(("Seçili kaydın ayrıntısı\n", "bold"), (e[-1], SOFT)))

    # ---- canlı kısım ----
    def tick(self) -> None:
        r, t = self.r, time.monotonic() - self.r.t0
        if r.state != "dur" and self.step < len(PLAY) and t >= PLAY[self.step][0]:
            state = PLAY[self.step][1]
            self.step += 1
            if state is None:
                r.t0, self.step = time.monotonic(), 0
                return
            r.state = state
            if state == "konusuyor" and ANSWER not in self.items:
                self.items.append(ANSWER)
                self.fill()
        word, _, note = STATE[r.state]
        c, wide = color(r.state), self.size.width
        left = Text.assemble(("SentryBOT  ", "bold"), (f" {word} ", f"bold #10171c on {c}"), "  ", (note, INK))
        right = Text.assemble(("İşlemci ", DIM), spark(r.cpu[-10:], SOFT, .8), (f" %{r.cpu[-1] * 100:.0f}", INK), ("   54 °C   ", INK), ("Bellek ", DIM), ("1,9 / 4 GB", INK))
        if left.cell_len + right.cell_len + 6 > wide:
            right = Text(f"%{r.cpu[-1] * 100:.0f}   54 °C", INK)
        if left.cell_len + right.cell_len + 6 <= wide:
            left.append(" " * max(2, wide - 4 - left.cell_len - right.cell_len)).append_text(right)
        self.query_one("#top", Static).update(left)
        page = self.query_one("#pages", ContentSwitcher).current
        for face in self.query(Face):
            if face.parent.parent.id == page:
                face.update(face.draw(r))
        if page == "flow":
            self.side(c)
        elif page == "partsview":
            self.parts()
        elif page == "drive":
            self.aim(c)

    def pulse(self) -> None:
        for m, v in self.r.act.items():
            v.append(.35 + random.random() * .65 if m in BUSY[self.r.state] else random.random() * .1)
            del v[0]
        self.r.cpu.append(min(.95, max(.08, self.r.cpu[-1] + (random.random() - .5) * .12)))
        del self.r.cpu[0]
        self.r.mic.append(.25 + random.random() * .7 if self.r.state == "dinliyor" else .04 + random.random() * .08)
        del self.r.mic[0]
        keys = [("1-4", "sekme"), ("Enter", "aç, kapat"), ("E", "sorunlar" if not self.only else "hepsi"), ("D", "ayrıntı"), ("/", "ara"), ("T", "tema"), ("X", "durdur" if self.r.state != "dur" else "devam et"), ("Ctrl+P", "komutlar"), ("Q", "çık")]
        out = Text(no_wrap=True)
        for k, n in keys:
            out.append(k, "bold " + INK).append(f" {n}   ", DIM)
        self.query_one("#keys", Static).update(out)

    def side(self, c: str) -> None:
        r = self.r
        pan, tilt = r.pose()
        out = Text()
        for n, v in r.need.items():
            out.append_text(Text.assemble((f"{n:<13}", SOFT), bar(v, 24, SOFT), (f"  %{v * 100:.0f}\n", INK)))
        out.append_text(Text.assemble((f"{'Baş':<13}", SOFT), (f"{pan:+.0f}° yana, {tilt:+.0f}° yukarı\n", INK), (f"{'Önü':<13}", SOFT), ("84 cm boş", INK)))
        self.query_one("#hal", Static).update(out)
        rows = Text()
        for m in REST:
            on = m in BUSY[r.state]
            hidden = m in self.off
            rows.append_text(Text.assemble(("▌", MOD[m][1] if on else "#33424b"), (f"{MOD[m][0]:<9}", f"{'strike ' if hidden else ''}bold {MOD[m][1]}"), (f"{BUSY[r.state].get(m, REST[m]):<20}"[:20], INK if on else DIM), " ", spark(r.act[m], MOD[m][1]), "\n"))
        self.query_one("#mods", Static).update(rows)
        self.query_one("#speeds", Static).update(Text.assemble(("Son 8 cevabın ilk sesi\n", "bold"), chart(r.firsts, 4, 3, "#2fd9b5", 5), (f"\nen hızlı {min(r.firsts):.1f} sn, en yavaş {max(r.firsts):.1f} sn".replace(".", ","), SOFT)))

    def parts(self) -> None:
        r = self.r
        pan, tilt = r.pose()

        def scale(v, top):
            i = round((v + top) / (2 * top) * 24)
            return Text.assemble(("─" * i, "#4a5a64"), ("●", "#4ad462"), ("─" * (24 - i), "#4a5a64"))

        def put(k, title, c, rows):
            out = Text(title + "\n\n", f"bold {c}")
            for n, v in rows:
                out.append_text(Text.assemble((f"{n:<12}", DIM), v if isinstance(v, Text) else (v, INK), "\n"))
            self.query_one(f"#p-{k}", Static).update(out)

        def put_picture(k, title, c, picture, rows):
            out = Text.assemble((title + "\n\n", f"bold {c}"), picture, "\n\n")
            for n, v in rows:
                out.append_text(Text.assemble((f"{n:<12}", DIM), v if isinstance(v, Text) else (v, INK), "\n"))
            self.query_one(f"#p-{k}", Static).update(out)

        num = Text("  ".join(f"{v:.1f}" for v in r.firsts).replace(".", ","), DIM)
        put("bas", "Baş ve gövde", MOD["hareket"][1], [("Yana", Text.assemble(scale(pan, 60), (f" {pan:+.0f}°", INK))), ("", Text("sağ 60°" + " " * 11 + "sol 60°", DIM)), ("Yukarı", Text.assemble(scale(tilt, 30), (f" {tilt:+.0f}°", INK))), ("", Text("aşağı 30°" + " " * 6 + "yukarı 30°", DIM)), ("Kulaklar", "sol +12°, sağ +12°"), ("Eğim", "düz"), ("Önü", "84 cm boş"), ("Paletler", "duruyor"), ("Kart", "bağlı, Wi-Fi ile")])
        put_picture("sesler", "Ses", MOD["ses"][1], chart(r.mic[-38:], 4, 1, MOD["duyma"][1]), [("Mikrofon", "açık, 48 kHz"), ("Uyandırma", "zorunlu"), ("Ses", "EMA"), ("Yankı", "süzülüyor")])
        put_picture("gorus", "Görme", MOD["gorme"][1], self.camera(pan), [("Karşısında", "1 kişi, tanıdık, 1,2 m"), ("Aradığı", "anahtar" if r.state == "ariyor" else "yok")])
        put_picture("zihin", "Beyin", MOD["beyin"][1], Text.assemble(chart(r.firsts, 3, 4, MOD["beyin"][1], 5), "\n", num), [("", Text("son 8 cevabın ilk sesi, saniye", DIM)), ("Model", "sentry:latest"), ("Araçlar", "46 kayıtlı, 6 gönderildi"), ("Hafıza", "128 not")])
        put("duygu", "Hâl", MOD["yuz"][1], [x for n, v in r.need.items() for x in ((n, Text.assemble(bar(v, 22, MOD["yuz"][1]), f" %{v * 100:.0f}")), ("", ""))] + [("Duygu", "sakin"), ("Konuştuğu", "tanıdık kişi"), ("Uyanık", "4 dakika")])
        put_picture("makine", "Bilgisayar", MOD["sistem"][1], chart(r.cpu[-38:], 4, 1, MOD["sistem"][1], .8), [("İşlemci", f"%{r.cpu[-1] * 100:.0f}, 54 °C"), ("Bellek", Text.assemble(bar(.48, 16, MOD["sistem"][1]), " 1,9 / 4 GB")), ("Disk", Text.assemble(bar(.37, 16, MOD["sistem"][1]), " %37"))])

    def camera(self, pan: float) -> Text:
        """Kamera görüntüsünün kaba, küçük hâli; gerçekte son kareden küçültülür."""
        w, h, shift = 38, 14, round(pan / 6)
        px = [["#3d4c55" if y < 10 else "#5b4a3c" for _ in range(w)] for y in range(h)]

        def box(x0, y0, x1, y1, c):
            for y in range(max(0, y0), min(h, y1)):
                for x in range(max(0, x0 + shift), min(w, x1 + shift)):
                    px[y][x] = c

        box(26, 1, 34, 7, "#9fc4d6"), box(30, 1, 31, 7, "#e8eef0"), box(-4, 9, 14, 10, "#a97b4f"), box(9, 7, 11, 9, "#dfe9ee")
        box(15, 3, 22, 14, "#ff8a4a"), box(16, 4, 21, 14, "#3d4c55"), box(17, 4, 20, 8, "#d9a884"), box(17, 4, 20, 5, "#3a2a22"), box(16, 9, 21, 14, "#4a6f8a")
        return pixels(px)

    def aim(self, c: str) -> None:
        pan, tilt = self.r.pose()
        x, y = round((pan + 60) / 120 * 42), round((30 - tilt) / 60 * 10)
        out = Text(f"\nBaşın baktığı yer   {pan:+.0f}° yana, {tilt:+.0f}° yukarı\n", INK)
        for j in range(11):
            for i in range(43):
                out.append("●" if (i, j) == (x, y) else "┼" if (i, j) == (21, 5) else "─" if j == 5 else "│" if i == 21 else "·" if i % 7 == 0 and j % 5 == 0 else " ", c if (i, j) == (x, y) else "#4a5a64")
            out.append("\n")
        self.query_one("#aim", Static).update(out)

    # ---- komutlar ----
    def action_tab(self, name: str) -> None:
        self.set_focus(None)
        self.query_one("#pages", ContentSwitcher).current = name
        for s in self.query("#tabs Static"):
            s.set_class(s.id == f"t-{name}", "on")
        if name == "flow":
            self.query_one("#list").focus()

    def on_click(self, ev) -> None:
        w = getattr(ev, "widget", None)
        if w is not None and (w.id or "").startswith("t-"):
            self.action_tab(w.id[2:])
        elif w is not None and w.id == "mods" and 0 <= ev.y < len(REST):
            self.off ^= {list(REST)[ev.y]}
            self.fill()

    def action_only(self) -> None:
        self.only = not self.only
        self.fill()

    def action_deep(self) -> None:
        self.deep = not self.deep
        self.fill()

    def action_find(self) -> None:
        box = self.query_one("#ask", Input)
        box.placeholder, box.value = "Kayıtlarda ara, Esc ile vazgeç", ""
        box.add_class("find")
        box.focus()

    def action_back(self) -> None:
        box = self.query_one("#ask", Input)
        box.remove_class("find")
        box.placeholder, box.value, self.find = "Robota yazın, Enter ile gönderin", "", ""
        self.fill()
        self.query_one("#list").focus()

    def on_input_changed(self, ev: Input.Changed) -> None:
        if ev.input.has_class("find"):
            self.find = ev.value.lower()
            self.fill()

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        if ev.value and not ev.input.has_class("find"):
            self.items.append((time.strftime("%H:%M:%S"), ev.value, [], "Bu bir taslak, gerçek cevap robottan gelecek.", [("beyin", 1.3)], "taslak"))
            ev.input.value = ""
            self.fill()

    def action_look(self) -> None:
        names = ["sade", "robot", "kirmizi"]
        self.theme = names[(names.index(self.theme) + 1) % 3]

    def action_stop(self) -> None:
        r = self.r
        r.state, r.t0, self.step = ("bosta", time.monotonic(), 0) if r.state == "dur" else ("dur", r.t0, self.step)

    def on_key(self, ev) -> None:
        name = {"left": "left", "right": "right-b", "up": "up", "down": "down"}.get(ev.key)
        if name and self.query_one("#pages", ContentSwitcher).current == "drive" and not isinstance(self.focused, (Input, Select)):
            ev.prevent_default()
            self.query_one(f"#h-{name}", Button).press()

    def on_button_pressed(self, ev: Button.Pressed) -> None:
        k, r = ev.button.id or "", self.r
        pan, tilt = r.pose()
        if k.startswith("h-"):
            dx, dy = {"left": (-15, 0), "right-b": (15, 0), "up": (0, 10), "down": (0, -10)}.get(k[2:], (0, 0))
            r.hand.update(pan=max(-60, min(60, pan + dx)) if k != "h-mid" else 0, tilt=max(-30, min(30, tilt + dy)) if k != "h-mid" else 0)
        elif k.startswith("m-"):
            r.hand["mood"] = [None, "Sakin", "Mutlu", "Uykulu"][int(k[2:])]
        elif k.startswith("l-"):
            r.hand["led"] = None if k == "l-auto" else "#" + k[2:]
        elif k == "r-stop":
            self.action_stop()
        else:
            self.notify("Taslak: robota bir şey gönderilmedi.")

    def action_command_palette(self) -> None:
        self.push_screen(CommandPalette(placeholder="Komut arayın"))

    def get_system_commands(self, screen):
        yield SystemCommand("Akışı aç", "Konuşmalar ve kayıtlar", lambda: self.action_tab("flow"))
        yield SystemCommand("Kumandayı aç", "Baş, ışık, kapatma", lambda: self.action_tab("drive"))
        yield SystemCommand("Yalnız sorunları göster", "Uyarı ve hatalar", self.action_only)
        yield SystemCommand("Robotu durdur", "Motorları ve servoları keser", self.action_stop)
        yield SystemCommand("Temayı değiştir", "Sade, robot, kırmızı", self.action_look)


if __name__ == "__main__":
    Tui().run()
