"""The terminal console: it starts the robot, shows what it does and takes orders. The screens are in `tui/`."""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Dict, Iterable, List, Optional

from rich.text import Text
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.command import CommandPalette
from textual.containers import Horizontal
from textual.events import Click, Resize
from textual.widgets import ContentSwitcher, Input, Static

from modules.common.runtime_target import detect_runtime_target

from .config_loader import load_config
from .services.async_robot_manager import AsyncRobotManager
from .story import modules as known_modules
from .themes import THEMES, get_saved_theme_name, save_theme_name
from .tui.draw import bar, comma
from .tui.flow import Flow
from .tui.hands import Hands
from .tui.look import ROBOT, STOPPED, Inks, color_of
from .tui.parts import Parts
from .tui.robot import OwnLog, Pulse, RobotError, RobotLink
from .tui.settings import Settings
from .tui.windows import Computer, Question, Themes

logger = logging.getLogger("runtime_console.tui_app")
_TABS = (("flow", "Akış"), ("parts", "Parçalar"), ("hands", "Kumanda"), ("settings", "Ayarlar"))
_BEAT_S = 0.55
_LEAVES_FIRST = ("T", "M", "S", "Enter", "D", "/")  # the keys that a narrow window does not name; they work all the same
_LAST_LINES = 40
_ANSWER_WAIT_S = 60.0
_SAY, _FIND = "Robota yazın, Enter ile gönderin", "Kayıtlarda ara, Esc ile vazgeçin"


def _detect_profile() -> str:
    named = os.environ.get("SENTRYBOT_PROFILE", "").strip().lower()
    if named in {"pc", "pc-test", "robot"}:
        return "robot" if named == "robot" else "pc-test"
    return "robot" if detect_runtime_target().is_raspberry_pi else "pc-test"


class Ask(Input):
    """The keys that close the robot or the console do so here too; the box would cut the text or copy it."""

    BINDINGS = [Binding("ctrl+k", "app.off", show=False), Binding("ctrl+c", "copy_or_leave", show=False)]

    async def action_copy_or_leave(self) -> None:
        if self.selected_text:
            self.action_copy()
        else:
            await self.app.run_action("quit")


class SentryBotApp(App[int]):
    CSS_PATH = "tui/look.tcss"
    TITLE = "SentryBOT"
    ENABLE_COMMAND_PALETTE = True
    BINDINGS = [Binding(keys, action, name, show=False) for keys, action, name in (
        *((f"{number},f{number}", f"tab('{page}')", title) for number, (page, title) in enumerate(_TABS, 1)),
        ("e", "only", "Yalnız sorunlar"), ("d", "deep", "Ayrıntı"), ("slash", "find", "Ara"), ("escape", "back", "Hepsini göster"),
        ("t,f6", "themes", "Tema"), ("i,f7", "computer", "Bu bilgisayar"), ("m,f8", "memory", "Hafıza"),
        ("x", "stop", "Durdur"), ("s", "hush", "Sustur"), ("ctrl+r", "restart", "Yeniden başlat"), ("ctrl+k", "off", "Kapat"),
        ("ctrl+l", "clear", "Listeyi temizle"), ("ctrl+s", "export", "Kayıtları dosyaya yaz"), ("q,ctrl+c", "quit", "Çık"),
    )]

    def __init__(
        self, root: Optional[Path] = None, run_robot: bool = True, profile: Optional[str] = None,
        colors: bool = True, ascii_mode: bool = False, no_alt: bool = False, **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.root = (root or Path.cwd()).resolve()
        self.run_robot, self.profile = run_robot, profile or _detect_profile()
        self.use_colors, self.ascii_mode, self.no_alt = bool(colors), bool(ascii_mode), bool(no_alt)
        cfg = load_config()
        self.cfg, self._roll_s = cfg["tui"], cfg["stage"]["drive"]["ttl_ms"] / 1000
        self.modules = known_modules()
        self.robot_manager = AsyncRobotManager(self.root, profile=self.profile, closes_within_s=float(self.cfg["closes_within_s"]))
        self.link, self.pulse, self.own = RobotLink(), Pulse(self.modules), OwnLog(self.root)
        self.flow = Flow(self.modules, int(self.cfg["rows"]))
        self.inks = Inks.of(THEMES[get_saved_theme_name()])
        self._notes: List[Dict[str, Any]] = []  # what this console itself has to say in the list
        self._asked_quit = self._leaves_since = self._stop_key_at = self._parts_due = 0.0
        self._searching = self._fell = False

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        with Horizontal(id="tabs"):
            for number, (page, title) in enumerate(_TABS, 1):
                yield Static(f"{number} {title}", id=f"tab-{page}", classes="tab on" if number == 1 else "tab")
        with ContentSwitcher(initial="flow", id="screens"):
            yield self.flow
            yield Parts(self.modules)
            yield Hands(self.cfg, self._roll_s)
            yield Settings(self.root)
        yield Ask(placeholder=_SAY, id="ask")
        yield Static(id="keys")

    def get_css_variables(self) -> Dict[str, str]:
        """With the two frame colours also for a theme that does not name them."""
        found = super().get_css_variables()
        return {"border-active": found["foreground"], "border-color": found["surface"], **found}

    async def on_mount(self) -> None:
        for theme in THEMES.values():
            self.register_theme(theme)
        self.theme_changed_signal.subscribe(self, self._take_inks)
        self.theme = get_saved_theme_name()
        self.own.begin(0.0 if not self.run_robot else time.time())
        if self.run_robot:
            await self.robot_manager.start()
        self._news()
        self.flow.list.focus()
        self.run_worker(self.link.follow(self._hear), group="link")
        self.set_interval(1.0 / float(self.cfg["hz"]), self._draw)
        self.set_interval(_BEAT_S, self._beat)
        self._show_keys()

    async def on_unmount(self) -> None:
        self.workers.cancel_all()
        await self.link.close()
        if self.robot_manager.is_running:
            await self.robot_manager.stop()

    def on_resize(self, event: Resize) -> None:
        for name, small in (("narrow", event.size.width < 142), ("slim", event.size.width < 96), ("short", event.size.height < 38)):
            self.screen_stack[0].set_class(small, name)
        self._show_keys()

    @property
    def page(self) -> str:
        return self.query_one("#screens", ContentSwitcher).current or "flow"

    @property
    def deep(self) -> bool:
        return self.flow.deep

    # --- what comes from the robot ------------------------------------------------------------------------------------

    def _hear(self, picture: Dict[str, Any]) -> None:
        if not picture or "story" in picture or "modules" in picture:
            self._news()

    def _events(self) -> List[Dict[str, Any]]:
        """The log of the robot; while it cannot be asked, what its log file says after that."""
        known = [self.link.events[number] for number in sorted(self.link.events)]
        last = known[-1]["at"] if known else 0.0
        own = [] if self.link.open else [event for event in self.own.events() if event["at"] > last]
        return sorted([*known, *own, *self._notes], key=lambda event: event["at"]) if own or self._notes else known

    def _news(self) -> None:
        self.flow.take(self._events())

    def _note(self, text: str, level: str = "", detail: str = "") -> None:
        self._notes.append({
            "id": -1_000_000 - len(self._notes), "at": time.time(), "module": "sistem", "text": text, "level": level, "count": 1,
            "detail": detail, "you": "", "steps": [], "answer": "", "saying": "", "open": False, "first_s": None, "heard_s": None,
        })
        self._news()

    async def _beat(self) -> None:
        if not self.is_running:
            return  # it is being closed, and the screens are taken away one by one
        self.pulse.beat(self.link.now if self.link.open else {})
        if not self.link.open:
            self.own.read_on()
            self._news()
        self._watch_program()
        if self.page == "parts" and time.monotonic() >= self._parts_due:
            self._parts_due = time.monotonic() + float(self.cfg["camera_every_s"])
            self.run_worker(self.query_one(Parts).ask(self.link), group="parts", exclusive=True)

    def _watch_program(self) -> None:
        if self.robot_manager.turned_itself_off:  # somebody told the robot to turn off: the console goes with it
            self.exit(0)
            return
        state = self.robot_manager.check_liveness()
        if state.startswith("CRASHED") and not self._fell:
            self._note(f"Robot programı kendiliğinden kapandı ({self._code()})", "error", self._last_words())
        self._fell = state.startswith("CRASHED")

    def _code(self) -> str:
        process = self.robot_manager.process
        return f"hata kodu {process.returncode}" if process is not None else self.robot_manager.last_error

    def _last_words(self) -> str:
        path = getattr(self.robot_manager, "stdout_log_path", None)
        if path is None or not path.exists():
            return ""
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-_LAST_LINES:])

    # --- the live part ------------------------------------------------------------------------------------------------

    async def _draw(self) -> None:
        if not self.is_running or len(self.screen_stack) > 1 and not isinstance(self.screen, (Themes, Question)):
            return  # closed, or a window covers everything
        there, now = self.link.open, self.link.now
        self._draw_top(there, now)
        if self.page == "flow":
            self.flow.tick(now, self.pulse, there)
            await self.flow.sync()
        elif self.page == "parts":
            self.query_one(Parts).tick(now, self.pulse, there, self._events())
        elif self.page == "hands":
            self.query_one(Hands).tick(now, there)

    def _state(self, there: bool, now: Dict[str, Any]) -> Any:
        """The word at the top, its colour and a sentence; without the robot why it is not there."""
        if self.robot_manager.closing:
            return "Kapanıyor", self.inks.soft, "Robot programı hafızasını kaydedip kapanıyor."
        if there:
            return now["word"], STOPPED if now["state"] == "dur" else color_of(self.modules, now["module"]), now["line"]
        if self.link.state == "key":
            return "Anahtar istiyor", self.inks.warn, "Robot bu bilgisayarı tanımıyor; .env dosyasındaki SENTRY_API_KEY değerine bakın."
        if self.robot_manager.is_running:
            return "Açılıyor", ROBOT, f"Modüller yükleniyor, {self.robot_manager.uptime_seconds:.0f} sn oldu."
        if self._fell or self.robot_manager.last_error:
            return "Çöktü", STOPPED, f"Robot programı durdu ({self._code()}). Ctrl+R yeniden başlatır."
        if self.link.is_here:
            return "Kapalı", self.inks.soft, "Robot çalışmıyor. Ctrl+R başlatır."
        return "Bağlantı yok", self.inks.warn, f"{self.link.base_url} cevap vermiyor, yeniden deneniyor."

    def _draw_top(self, there: bool, now: Dict[str, Any]) -> None:
        inks, wide = self.inks, self.size.width - 4
        word, color, line = self._state(there, now)
        slow = (now.get("slow") or {}) if there else {}
        host, right = slow.get("host") or {}, Text()
        if slow.get("board") is False:
            right.append("kart yok   ", inks.warn)
        if host.get("cpu_pct") is not None:
            right.append("İşlemci ", inks.dim).append_text(bar(host["cpu_pct"] / 100, 8, inks.soft, inks.track)).append(f" %{comma(host['cpu_pct'])}", inks.ink)
        if host.get("cpu_temp_c") is not None:
            right.append(f"   {comma(host['cpu_temp_c'])} °C", inks.ink)
        if host.get("mem_total_mb"):
            right.append("   Bellek ", inks.dim).append(f"{comma(host['mem_used_mb'] / 1024, 1)} / {comma(host['mem_total_mb'] / 1024)} GB", inks.ink)
        left = Text.assemble(("SentryBOT  ", f"bold {inks.brand}"), (f" {word} ", f"bold #10171c on {color}"), "  ")
        room = wide - left.cell_len - (right.cell_len + 3 if left.cell_len + right.cell_len + 24 < wide else 0)
        note = Text(line, inks.ink, no_wrap=True)
        note.truncate(max(0, room), overflow="ellipsis")
        left.append_text(note)
        if left.cell_len + right.cell_len + 3 <= wide:
            left.append(" " * (wide - left.cell_len - right.cell_len)).append_text(right)
        self.query_one("#top", Static).update(left, layout=False)

    def _show_keys(self) -> None:
        stopped = self.link.open and self.link.now.get("state") == "dur"
        own = {
            "flow": (("Enter", "", "aç, kapat"), ("E", "only", "hepsi" if self.flow.only else "sorunlar"), ("D", "deep", "sade" if self.deep else "ayrıntı"), ("/", "find", "ara")),
            "parts": (), "hands": (("Yönler", "", "baş"), ("Shift + yönler", "", "paletler")), "settings": (("Ctrl+S", "", "dosyayı kaydet"),),
        }[self.page]
        shared = (("X", "stop", "devam et" if stopped else "durdur"), ("S", "hush", "sustur"), ("M", "memory", "hafıza"), ("T", "themes", "tema"),
                  ("Ctrl+P", "command_palette", "komutlar"), ("Q", "quit", "çık"))
        keys = [("1-4", "", "ekran"), *own, *shared]
        for less in _LEAVES_FIRST:
            if sum(len(key) + len(name) + 4 for key, _, name in keys) - 3 > self.size.width - 4:
                keys = [one for one in keys if one[0] != less]
        parts = [f"[@click=app.{action}][b $foreground]{key}[/] {name}[/]" if action else f"[b $foreground]{key}[/] {name}" for key, action, name in keys]
        self.query_one("#keys", Static).update("   ".join(parts))

    # --- small things for the screens ---------------------------------------------------------------------------------

    def tell(self, text: str, severity: str = "information") -> None:
        self.notify(text, severity=severity, markup=False, timeout=6 if severity != "information" else 3)  # type: ignore[arg-type]

    def attempt(self, work: Awaitable[Any]) -> None:
        """Does it in the background and says what went wrong."""

        async def run() -> None:
            try:
                await work
            except RobotError as error:
                self.tell(str(error), "error")

        self.run_worker(run(), group="orders")

    def use_theme(self, name: str) -> None:
        self.theme = name
        save_theme_name(name)

    def _take_inks(self, theme: Any) -> None:
        self.inks = Inks.of(theme)
        self.flow.redraw()

    def show_detail(self, deep: bool) -> None:
        self.flow.deep = deep
        self.flow.redraw()
        self._show_keys()

    def on_flow_sifted(self) -> None:
        self._show_keys()

    # --- keys ---------------------------------------------------------------------------------------------------------

    def action_tab(self, page: str) -> None:
        self.query_one("#screens", ContentSwitcher).current = page
        for name, _ in _TABS:
            self.query_one(f"#tab-{name}").set_class(name == page, "on")
        self._parts_due = 0.0
        self._show_keys()
        if page == "flow":
            self.flow.dirty = True
            self.flow.list.focus()
        elif page == "hands":
            self.query_one(Hands).focus()
        else:
            self.screen.set_focus(None)
        if page == "settings":
            self.run_worker(self.query_one(Settings).refresh_choices(), group="settings", exclusive=True)

    def on_click(self, click: Click) -> None:
        name = (click.widget.id or "") if click.widget is not None else ""
        if name.startswith("tab-"):
            self.action_tab(name[4:])

    def action_only(self) -> None:
        self.flow.sift(only=not self.flow.only)

    def action_deep(self) -> None:
        self.show_detail(not self.deep)

    def action_find(self) -> None:
        if self.page != "flow":
            self.action_tab("flow")
        box = self.query_one("#ask", Input)
        self._searching = True
        box.placeholder, box.value = _FIND, self.flow.find
        box.focus()

    def action_back(self) -> None:
        """Out of the search and every other choice, back to the whole list."""
        box = self.query_one("#ask", Input)
        self._searching = False
        box.placeholder, box.value = _SAY, ""
        if self.page == "flow":
            self.flow.show_all()
            self.flow.list.focus()
        else:
            self.screen.set_focus(self.query_one(Hands) if self.page == "hands" else None)

    def on_input_changed(self, message: Input.Changed) -> None:
        if message.input.id == "ask" and self._searching:
            self.flow.sift(find=message.value.replace("I", "ı").replace("İ", "i").lower())

    def on_input_submitted(self, message: Input.Submitted) -> None:
        if message.input.id != "ask":
            return
        text = message.value.strip()
        if self._searching:
            self.flow.list.focus()
        elif text and not self.link.open:
            self.tell("Robota ulaşılamıyor; yazdığınız gönderilmedi.", "error")
        elif text:
            message.input.value = ""  # the same way as a spoken sentence
            self.attempt(self.link.call("/autonomy/speech", {"text": text, "final": True}, timeout=_ANSWER_WAIT_S))

    def action_themes(self) -> None:
        self.push_screen(Themes())

    def action_computer(self) -> None:
        self.push_screen(Computer())

    def action_memory(self) -> None:
        from .widgets.modal_memory import MemoryExplorerModal

        self.push_screen(MemoryExplorerModal(self.root))

    def action_hush(self) -> None:
        self.attempt(self.link.call("/agent/speech/interrupt"))

    def action_stop(self) -> None:
        """Stops at once. The same key lets it go on, but only when it was left alone since: whoever hammers on it wants a stop."""
        now, before = time.monotonic(), self._stop_key_at
        self._stop_key_at = now
        stopped = self.link.open and self.link.now.get("state") == "dur"
        if stopped and now - before > float(self.cfg["rearm_after_s"]):
            self.attempt(self.link.order("estop_clear"))
        elif not stopped:
            self.run_worker(self._stop(), group="stop")

    async def _stop(self) -> None:
        try:
            await self.link.order("estop", wait=False)
        except RobotError as error:
            self.tell(f"Durdurma gönderilemedi: {error} Robot hâlâ hareket edebilir; üstündeki düğmeyi ya da kumandayı kullanın.", "error")
            return
        self.set_timer(float(self.cfg["stop_seen_after_s"]), self._was_it_stopped)

    def _was_it_stopped(self) -> None:
        if not self.is_running:
            return
        if self.link.open and self.link.now.get("state") == "dur":
            self.tell("Robot durdu.")
        else:
            self.tell("Durdurma onaylanmadı. Robot hâlâ hareket edebilir; üstündeki düğmeyi ya da kumandayı kullanın.", "error")
        self._show_keys()

    def _ours(self) -> bool:
        """The program of the robot is stopped only by the console that started it."""
        if self.link.open and not self.robot_manager.is_running:
            self.tell("Robotu bu ekran başlatmadı. Kapatmak için robota “sistemi kapat” deyin.", "warning")
            return False
        return True

    def action_restart(self) -> None:
        if self.robot_manager.is_running:
            self.push_screen(Question("Robot programı kapanıp yeniden açılsın mı? Robot bu sırada konuşamaz ve hareket etmez.", "Yeniden başlat"), self._restart)
        elif self._ours():
            self._restart(True)

    def _restart(self, yes: Optional[bool]) -> None:
        if yes:
            self.run_worker(self._start_again(), group="program", exclusive=True)

    async def _start_again(self) -> None:
        self.link.events.clear()
        self._notes.clear()
        self._fell, self.run_robot = False, True
        await self.robot_manager.stop()
        self.own.begin(time.time())
        if not await self.robot_manager.restart():
            self._note("Robot programı başlatılamadı", "error", self.robot_manager.last_error)
        self._news()

    def action_off(self) -> None:
        if not self._ours():
            return
        if not self.robot_manager.is_running:
            self.tell("Robot zaten kapalı.")
            return
        self.push_screen(Question("Robot programı kapansın mı? Bu ekran açık kalır, Ctrl+R robotu yeniden başlatır.", "Kapat"), self._turn_off)

    def _turn_off(self, yes: Optional[bool]) -> None:
        async def stop() -> None:
            await self.robot_manager.stop()
            if self.robot_manager.had_to_kill:
                self._note("Robot programı kapanmadı, zorla kapatıldı", "warn", self._last_words())
            else:
                self._note("Robot kapatıldı")

        if yes:
            self.run_worker(stop(), group="program", exclusive=True)

    def action_clear(self) -> None:
        self.flow.clear()

    def action_export(self) -> None:
        """What the list shows now, as text."""
        events, rows = self.flow.visible(), []
        for event in events:
            clock = time.strftime("%H:%M:%S", time.localtime(event["at"]))
            name = "Siz" if event["you"] else self.modules.get(event["module"], {}).get("name", event["module"])
            rows.append(f"{clock}  {name:<8} {event['you'] or event['text']}" + (f"  ({event['count']} kez)" if event["count"] > 1 else ""))
            rows += [f"{'':<19}{step['text']}" for step in event["steps"]]
            rows += [f"{'':<10}Robot    {event['answer']}"] if event["answer"] else []
            rows += [f"{'':<19}{line}" for line in event["detail"].splitlines()] if event["detail"] and event["level"] else []
        path = self.root / "logs" / "exports" / time.strftime("kayitlar_%Y%m%d_%H%M%S.txt")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        self.tell(f"{len(events)} kayıt yazıldı: {path.relative_to(self.root).as_posix()}")

    async def action_quit(self) -> None:
        """With the console the robot goes off too, so a single slip of the finger is not enough."""
        now, patience = time.monotonic(), float(self.cfg["quit_again_s"])
        if not self.robot_manager.is_running:
            self.exit(0)
        elif self._leaves_since:
            if now - self._leaves_since > patience:  # it hangs, and somebody does not want to wait any longer
                self.robot_manager.process.kill()
        elif now - self._asked_quit > patience and not self.robot_manager.closing:
            self._asked_quit = now
            self.tell("Çıkınca robot da kapanır. Çıkmak için bir kez daha basın.", "warning")
        else:
            self._leaves_since = now
            self.tell("Robot kapanıyor, sonra bu ekran da kapanır. Takılırsa bir kez daha basın; zorla kapatılır.")
            self.run_worker(self._leave(), group="leave")

    async def _leave(self) -> None:
        await self.robot_manager.stop()
        self.exit(0)

    # --- the search for commands --------------------------------------------------------------------------------------

    def action_command_palette(self) -> None:
        self.push_screen(CommandPalette(placeholder="Komut arayın"))

    def get_system_commands(self, screen: Any) -> Iterable[SystemCommand]:
        for page, title in _TABS:
            yield SystemCommand(f"{title} ekranını aç", "Ekran", lambda page=page: self.action_tab(page))
        for title, about, action in (
            ("Robotu durdur ya da devam ettir", "X", self.action_stop), ("Robotu sustur", "S", self.action_hush),
            ("Yalnız sorunları göster", "E", self.action_only), ("Ayrıntıları aç ya da kapat", "D", self.action_deep),
            ("Kayıtlarda ara", "/", self.action_find), ("Bütün kayıtları göster", "Esc", self.action_back),
            ("Listeyi temizle", "Ctrl+L, kayıtlar silinmez", self.action_clear), ("Listeyi dosyaya yaz", "Ctrl+S", self.action_export),
            ("Tema seç", "T", self.action_themes), ("Hafızayı aç", "M", self.action_memory), ("Bu bilgisayarın bilgileri", "I", self.action_computer),
            ("Robotu yeniden başlat", "Ctrl+R", self.action_restart), ("Robotu kapat", "Ctrl+K", self.action_off), ("Çık", "Q", self.action_quit),
        ):
            yield SystemCommand(title, about, action)
        for name, module in self.modules.items():
            yield SystemCommand(f"Yalnız {module['name']} kayıtları", "Kayıtları süz", lambda name=name: self._show_only(name))

    def _show_only(self, module: str) -> None:
        self.action_tab("flow")
        self.flow.show_only(module)


def run_textual_tui(
    root: Optional[Path] = None, run_robot: bool = True, profile: Optional[str] = None,
    colors: bool = True, ascii_mode: bool = False, no_alt: bool = False,
) -> int:
    if not colors:
        os.environ["NO_COLOR"] = "1"  # Textual draws in shades of grey then
    app = SentryBotApp(root=root, run_robot=run_robot, profile=profile, colors=colors, ascii_mode=ascii_mode, no_alt=no_alt)
    try:
        result = app.run(inline=no_alt)
        return result if isinstance(result, int) else 0
    except (KeyboardInterrupt, SystemExit):
        return 0
    except Exception:
        logger.exception("the terminal console ended with an error")
        return 1
