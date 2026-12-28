"""The terminal console with a pretended robot: every key, every screen, and what it says when something is missing."""
from __future__ import annotations

import asyncio
import logging
import time
from types import SimpleNamespace

import httpx
import pytest
from textual.widgets import Button, Input, Static

from modules.runtime_console.themes import get_saved_theme_name, get_theme_names
from modules.runtime_console.tui.hands import Hands
from modules.runtime_console.tui.robot import RobotLink
from modules.runtime_console.tui.windows import Computer, Question, Themes
from modules.runtime_console.tui_app import SentryBotApp
from modules.runtime_console.widgets.modal_memory import MemoryExplorerModal

from .conftest import until

WIDE = (170, 48)


def say(robot, name, text, level=logging.INFO, turn=""):
    robot.story.feed(name, level, text, time.time(), turn)


def shown(app, name):
    return str(app.query_one(name, Static).render())


def texts(app):
    return [event["you"] or event["text"] for event in app.flow.visible()]


def notices(app):
    return " | ".join(notice.message for notice in app._notifications)


def run(work):
    asyncio.run(work)


class Program(SimpleNamespace):
    """The program of the robot, as the console starts and stops it."""

    def __init__(self, **how):
        super().__init__(**{
            "is_running": True, "turned_itself_off": False, "last_error": "", "uptime_seconds": 12.0, "process": None,
            "did": [], "stdout_log_path": None, "live": "RUNNING", "closing": False, "had_to_kill": False, **how,
        })

    def check_liveness(self):
        return self.live

    async def start(self):
        self.did.append("start")
        self.is_running = True
        return True

    async def stop(self):
        self.did.append("stop")
        self.is_running = False
        return True

    async def restart(self):
        self.did.append("restart")
        self.is_running = True
        return True


def test_every_key_does_its_work(console, console_robot, tmp_path):
    robot, sent, calls = console_robot.robot, console_robot.sent, console_robot.calls
    say(robot, "camera", "Camera hardware unavailable: no sensor", logging.WARNING)
    say(robot, "gateway", "Gateway ready: 27 modules")
    app, pressed = console(), set()

    async def work():
        async with app.run_test(size=WIDE) as pilot:

            async def press(key, came_true):
                pressed.add(key)
                await pilot.press(key)
                await until(pilot, came_true)

            await until(pilot, lambda: len(app.flow.list.children) == 2)
            for number, page in enumerate(("flow", "parts", "hands", "settings"), 1):
                for key in (f"f{number}", str(number)):
                    app.action_tab("flow" if page != "flow" else "parts")
                    await press(key, lambda page=page: app.page == page)

            await press("1", lambda: app.page == "flow")
            await press("e", lambda: len(app.flow.list.children) == 1)
            await press("escape", lambda: len(app.flow.list.children) == 2)
            await press("d", lambda: app.deep)
            await press("d", lambda: not app.deep)
            await press("slash", lambda: app.focused is app.query_one("#ask", Input))
            await pilot.press(*"kamera")
            await until(pilot, lambda: len(app.flow.list.children) == 1 and app.flow.find == "kamera")
            await press("escape", lambda: len(app.flow.list.children) == 2 and app.focused is app.flow.list)

            for keys, window in ((("t", "f6"), Themes), (("i", "f7"), Computer), (("m", "f8"), MemoryExplorerModal)):
                for key in keys:
                    await press(key, lambda window=window: isinstance(app.screen, window))
                    await press("escape", lambda: len(app.screen_stack) == 1)
            await pilot.press("ctrl+p")
            await until(pilot, lambda: type(app.screen).__name__ == "CommandPalette")
            await press("escape", lambda: len(app.screen_stack) == 1)

            await press("s", lambda: ("/agent/speech/interrupt", {}) in calls)
            await press("x", lambda: {"cmd": "estop"} in sent and app.link.now["state"] == "dur")
            app._stop_key_at = 0.0  # time went by
            await press("x", lambda: sent[-1]["cmd"] == "estop_clear" and app.link.now["state"] != "dur")

            await press("ctrl+s", lambda: list((tmp_path / "logs" / "exports").glob("*.txt")))
            assert "Kamera" in next((tmp_path / "logs" / "exports").glob("*.txt")).read_text(encoding="utf-8")
            await press("ctrl+l", lambda: not app.flow.list.children and app.query_one("#none").display)
            await press("escape", lambda: len(app.flow.list.children) == 2)

            app.robot_manager = Program()
            for key, did in (("ctrl+k", ["stop"]), ("ctrl+r", ["stop", "restart"])):
                app.robot_manager.did.clear()
                app.robot_manager.is_running = True
                await press(key, lambda: isinstance(app.screen, Question))
                await pilot.click("#yes")
                await until(pilot, lambda did=did: app.robot_manager.did == did)
            for key in ("q", "ctrl+c"):
                app._asked_quit = 0.0
                await press(key, lambda: "Çıkınca robot da kapanır" in notices(app))
                app.clear_notifications()
            assert app.is_running and app.robot_manager.is_running
            await pilot.press("ctrl+c")
            await until(pilot, lambda: app._exit)
        assert app.return_value == 0 and app.robot_manager.did[-1] == "stop"

    run(work())
    keys = {key for binding in SentryBotApp.BINDINGS for key in binding.key.split(",")}
    assert keys == pressed, "a key was added or taken away without a test"


def test_the_closing_keys_work_while_writing(console, console_robot):
    """The text box had them for itself: Ctrl+K cut the text and Ctrl+C copied nothing."""
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open)
            app.robot_manager = Program()
            box = app.query_one("#ask", Input)
            box.focus()
            await pilot.press(*"selam")
            for key, window in (("ctrl+k", Question), ("ctrl+r", Question), ("f6", Themes), ("f7", Computer), ("f8", MemoryExplorerModal)):
                await pilot.press(key)
                await until(pilot, lambda window=window: isinstance(app.screen, window))
                await pilot.press("escape")
                await until(pilot, lambda: len(app.screen_stack) == 1)
            assert box.value == "selam" and app.focused is box
            box.action_select_all()
            await pilot.press("ctrl+c")  # something is chosen: copy it, as everywhere
            assert app.clipboard == "selam" and "Çıkınca" not in notices(app)
            box.action_end()
            await pilot.press("ctrl+c")
            await until(pilot, lambda: "Çıkınca robot da kapanır" in notices(app))

    run(work())


def test_arrows_turn_the_head_and_with_shift_the_tracks(console, console_robot):
    robot, sent = console_robot.robot, console_robot.sent
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open and "slow" in app.link.now)
            await pilot.press("3")
            hands = app.query_one(Hands)
            await until(pilot, lambda: hands._now.get("pan") == -18.0)
            for key, pan, tilt in (("left", 93, 86), ("up", 93, 76), ("right", 108, 76), ("down", 108, 86)):
                await pilot.press(key)
                await until(pilot, lambda pan=pan, tilt=tilt: sent and (sent[-1]["head_pan"], sent[-1]["head_tilt"]) == (pan, tilt))
            sent.clear()
            await pilot.press(*["left"] * 12)
            await until(pilot, lambda: sent and sent[-1]["head_pan"] == 35)  # as far as the head turns, and no further
            assert len(sent) < 12

            rolls = {"shift+up": (600, 0), "shift+left": (0, -400), "shift+right": (0, 400), "shift+down": (-600, 0)}
            for key, (value, turn) in rolls.items():
                sent.clear()
                hands._rolls_until = 0.0
                await pilot.press(key, key)  # the second one comes while the robot still rolls
                await until(pilot, lambda: any(one["cmd"] == "drive" for one in sent))
                await pilot.pause(0.1)
                assert [(one["value"], one["turn"], one["ttl_ms"]) for one in sent if one["cmd"] == "drive"] == [(value, turn, 500)], key

    run(work())
    assert robot.stop.value is False


def test_every_button_of_the_controls(console, console_robot):
    sent, calls = console_robot.sent, console_robot.calls
    console_robot.answers["/diagnostics/run"] = {"failed": ["arduino"], "degraded": []}
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open and "slow" in app.link.now)
            await pilot.press("3")
            await pilot.pause(0.2)
            told = {
                "mood-joy": ("/expression/express", "emotion", "joy"), "light-": ("/neopixel/animate", "name", "BREATHE"),
                "do-hush": ("/agent/speech/interrupt", None, None), "do-test": ("/diagnostics/run", None, None),
            }
            not_ours = 0
            for button in app.query_one(Hands).query(Button):
                calls.clear(), sent.clear()
                app.query_one(Hands)._rolls_until, app._stop_key_at = 0.0, 0.0
                button.press()
                if button.id in ("do-restart", "do-off"):  # another program started this robot
                    not_ours += 1
                    await until(pilot, lambda many=not_ours: notices(app).count("sistemi kapat") == many)
                    continue
                await until(pilot, lambda: bool(calls or sent))
                if button.id in told:
                    path, key, value = told[button.id]
                    assert calls[-1][0] == path and (key is None or calls[-1][1][key] == value)
            assert sent[-1] == {"cmd": "estop"}  # the last button
            await until(pilot, lambda: "Cevap vermeyen: ana kart" in notices(app))
            await until(pilot, lambda: str(app.query_one("#do-stop", Button).label) == "Devam et")

    run(work())


@pytest.mark.parametrize("ears, path", [("30", "/piservo/set?left=60&right=60"), ("0", "/piservo/set?left=90&right=90")])
def test_ears_and_colours_are_sent_as_the_robot_counts_them(console, console_robot, ears, path):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await pilot.press("3")
            app.query_one(f"#ears-{ears}", Button).press()
            app.query_one("#light-fbbf24", Button).press()
            await until(pilot, lambda: len(console_robot.calls) == 2)

    run(work())
    assert {call[0] for call in console_robot.calls} == {path, "/neopixel/fill?r_=251&g=191&b=36&order=true"}


# --- the emergency stop never promises too much ------------------------------------------------------------------------


def test_who_hammers_on_the_stop_key_gets_a_stop(console, console_robot):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open)
            await pilot.press("x")
            await until(pilot, lambda: app.link.now["state"] == "dur")
            await pilot.press(*"xxxxx")
            await pilot.pause(0.2)

    run(work())
    assert {one["cmd"] for one in console_robot.sent} == {"estop"} and console_robot.robot.stop.value is True


def test_a_stop_that_was_not_seen_is_not_called_done(console, console_robot):
    console_robot.obeys = False
    app = console()
    app.cfg = {**app.cfg, "stop_seen_after_s": 0.1}

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open)
            await pilot.press("x")
            await until(pilot, lambda: "Durdurma onaylanmadı" in notices(app))
            console_robot.up = False
            await until(pilot, lambda: not app.link.open)
            app.clear_notifications()
            await pilot.press("x")
            await until(pilot, lambda: "Durdurma gönderilemedi" in notices(app) and "hâlâ hareket edebilir" in notices(app))
            assert "Robot durdu" not in notices(app)

    run(work())


def test_a_refused_release_says_why(console, console_robot):
    console_robot.robot.stop.value = True
    console_robot.started["arduino"].request = lambda payload, **_how: {"ok": False, "err": "estop_button_pressed"}
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open and app.link.now["state"] == "dur")
            await pilot.press("x")
            await until(pilot, lambda: "acil durdurma düğmesi basılı" in notices(app))

    run(work())


# --- without the robot -------------------------------------------------------------------------------------------------


def test_the_top_says_why_the_robot_is_not_there(console, console_robot, tmp_path):
    console_robot.up = False
    output = tmp_path / "runtime_stdout.log"
    output.write_text("first line\nModuleNotFoundError: No module named 'x'\n", encoding="utf-8")
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: "Kapalı" in shown(app, "#top"))
            app.robot_manager = Program()
            await until(pilot, lambda: "Açılıyor" in shown(app, "#top") and "12 sn" in shown(app, "#top"))
            app.robot_manager = Program(is_running=False, live="CRASHED (code 3)", process=SimpleNamespace(returncode=3), stdout_log_path=output)
            await until(pilot, lambda: "Çöktü" in shown(app, "#top"))
            await until(pilot, lambda: texts(app) == ["Robot programı kendiliğinden kapandı (hata kodu 3)"])
            assert "ModuleNotFoundError" in app.flow.visible()[0]["detail"]
            await pilot.pause(0.8)
            assert len(texts(app)) == 1  # said once, not with every look at the program
            app.robot_manager = Program(is_running=False, live="STOPPED")
            app.link.base_url = "http://robot.lan:8080"
            await until(pilot, lambda: "Bağlantı yok" in shown(app, "#top") and "robot.lan" in shown(app, "#top"))

    run(work())


def test_a_robot_that_does_not_know_this_computer_asks_for_a_key(console):
    app = console()
    app.link = RobotLink("http://robot.lan:8080", transport=httpx.MockTransport(lambda _request: httpx.Response(401, json={"detail": "x"})))

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: "SENTRY_API_KEY" in shown(app, "#top"))

    run(work())


def test_while_it_starts_the_log_file_speaks_and_later_the_robot(console, console_robot, tmp_path):
    console_robot.up = False
    log = tmp_path / "logs" / "sentry.log"
    log.parent.mkdir()
    clock = time.strftime("%H:%M:%S")
    log.write_text(f"{clock} | WARNING  | camera | Camera hardware unavailable: no sensor\n", encoding="utf-8")
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: texts(app) == ["Kamera yok"])
            with log.open("a", encoding="utf-8") as more:
                more.write(f"{clock} | ERROR    | agent.core | Tool web_search failed: timeout\nTraceback: the reason\n")
            await until(pilot, lambda: len(texts(app)) == 2)
            assert "Traceback: the reason" in app.flow.visible()[1]["detail"]
            say(console_robot.robot, "gateway", "Gateway ready: 27 modules")
            console_robot.up = True
            await until(pilot, lambda: texts(app) == ["Robot açıldı: 27 modül hazır"])

    run(work())


def test_nothing_is_invented_when_nobody_measured_it(console, console_robot):
    console_robot.up = False
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await pilot.pause(0.4)
            assert shown(app, "#needs").count("veri yok") == 3 and shown(app, "#mods").count("veri yok") == 8
            await pilot.press("2")
            await pilot.pause(0.4)
            for box in ("bas", "sesler", "gorus", "zihin", "durum", "makine"):
                text = shown(app, f"#box-{box}")
                assert "veri yok" in text and not any(letter.isdigit() for letter in text.replace("son 20 saniye", "")), text
            await pilot.press("3")
            await until(pilot, lambda: "Robota ulaşılamıyor" in shown(app, "#missing"))
            await pilot.press("shift+up")
            await until(pilot, lambda: "Robota ulaşılamıyor" in notices(app))

    run(work())


def test_what_is_written_is_said_to_the_robot_or_kept(console, console_robot):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open)
            box = app.query_one("#ask", Input)
            await pilot.click("#ask")
            await pilot.press(*"selam x", "enter")  # the letters are text here and no keys
            await until(pilot, lambda: console_robot.calls == [("/autonomy/speech", {"text": "selam x", "final": True})])
            assert box.value == "" and not console_robot.sent
            console_robot.up = False
            await until(pilot, lambda: not app.link.open)
            await pilot.press(*"orda", "enter")
            await until(pilot, lambda: "gönderilmedi" in notices(app))
            assert box.value == "orda"

    run(work())


# --- the list ----------------------------------------------------------------------------------------------------------


def test_a_conversation_is_one_block_and_a_repeated_line_stands_once(console, console_robot):
    robot = console_robot.robot
    for _ in range(5):
        say(robot, "arduino_serial.bridge", "ESP bridge unreachable (3 so far)", logging.WARNING)
    say(robot, "autonomy.vocal", "Heard: Anahtarım nerede?", turn="t1")
    say(robot, "agent.tools", "LLM called tool: find_object({'name': 'anahtar'})", turn="t1")
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: len(app.flow.list.children) == 2 and app.flow.list.index == 1)
            line, talk = app.flow.list.children
            assert line.event["count"] == 5 and talk.has_class("talk") and len(talk.event["steps"]) == 1
            place = app.flow.list.index
            say(robot, "agent.tools", "Tool find_object took 6200 ms", turn="t1")
            await until(pilot, lambda: talk.event["steps"][0]["s"] == 6.2)
            assert talk in app.flow.list.children and app.flow.list.index == place  # the same row, only with more in it
            assert "Görme" in shown(app, "#turn") and "6,2 sn" in shown(app, "#turn")
            await pilot.press("enter")
            assert app.flow._opened == {talk.event["id"]}

    run(work())


def test_who_reads_further_up_is_not_thrown_to_the_end(console, console_robot):
    robot = console_robot.robot
    for number in range(80):
        say(robot, "gateway", "Something " + "abcdefgh"[number % 8] * (1 + number // 8), logging.WARNING)  # a number alone would make it the same line
    app = console()

    async def work():
        async with app.run_test(size=(120, 30)) as pilot:
            box = app.flow.list
            await until(pilot, lambda: len(box.children) == 80 and box.scroll_y == box.max_scroll_y > 0)
            await pilot.press(*["up"] * 40)
            await pilot.pause(0.4)
            chosen, place = box.highlighted_child.event["id"], box.scroll_y
            assert place < box.max_scroll_y
            say(robot, "camera", "Camera hardware unavailable: no sensor", logging.WARNING)
            await until(pilot, lambda: "1 yeni kayıt" in shown(app, "#sift"))
            assert box.highlighted_child.event["id"] == chosen and box.scroll_y == place

    run(work())


def test_modules_are_hidden_with_the_mouse_and_the_list_says_so(console, console_robot):
    robot = console_robot.robot
    say(robot, "camera", "Camera hardware unavailable: no sensor", logging.WARNING)
    say(robot, "gateway", "Gateway ready: 27 modules")
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: len(app.flow.list.children) == 2)
            row = app.flow._rows.index("gorme")
            await pilot.click("#mods", offset=(3, row))
            await until(pilot, lambda: texts(app) == ["Robot açıldı: 27 modül hazır"] and "Gizli: Görme" in shown(app, "#sift"))
            await pilot.click("#mods", offset=(3, row))
            await until(pilot, lambda: len(texts(app)) == 2 and not app.query_one("#sift").display)
            app._show_only("gorme")
            await until(pilot, lambda: texts(app) == ["Kamera yok"] and "Yalnız Görme" in shown(app, "#sift"))
            await pilot.click("#tab-parts")
            assert app.page == "parts"

    run(work())


# --- windows and looks -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("width, right, left", [(170, True, True), (120, False, True), (90, False, False)])
def test_a_narrow_window_loses_first_the_right_then_the_left_part(console, width, right, left):
    app = console()

    async def work():
        async with app.run_test(size=(width, 40)) as pilot:
            await pilot.pause(0.1)
            assert (app.query_one("#right").display, app.query_one("#flow .side").display) == (right, left)
            assert "çık" in shown(app, "#keys") and len(shown(app, "#keys")) <= width - 4

    run(work())


def test_a_theme_is_seen_at_once_and_kept_only_when_chosen(console):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            assert app.theme == "sentry-crimson"
            assert app.query_one(".tab.on").styles.background.hex == "#FA1E4E"  # its red marks what is chosen
            await pilot.press("t", "down")
            assert app.theme == "sade"
            await pilot.press("escape")
            assert app.theme == get_saved_theme_name() == "sentry-crimson"
            await pilot.press("t", "down", "enter")
            assert app.theme == get_saved_theme_name() == "sade"
            for name in get_theme_names():  # each of them can draw every screen
                app.theme = name
                for page in "1234":
                    await pilot.press(page)
                await pilot.pause(0.02)

    run(work())


def test_a_robot_that_was_told_to_turn_off_takes_the_console_with_it(console):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            app.robot_manager = Program(is_running=False, turned_itself_off=True)
            await until(pilot, lambda: not app.is_running or app._exit)

    run(work())
    assert app.return_value == 0


class Slow(Program):
    """A robot that takes its time to close, or never does."""

    async def stop(self):
        self.did.append("stop")
        self.closing = True
        while self.is_running:
            await asyncio.sleep(0.02)
        self.closing = False


def test_leaving_waits_until_the_robot_has_closed(console, console_robot):
    app, robot = console(), Slow(process=SimpleNamespace(returncode=0))
    robot.process.kill = lambda: (robot.did.append("kill"), setattr(robot, "is_running", False))

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.link.open)
            app.robot_manager = robot
            await pilot.press("q", "q", "q", "q", "q")  # whoever hammers on the key does not cut the robot off
            await until(pilot, lambda: "Kapanıyor" in shown(app, "#top") and "Robot kapanıyor" in notices(app))
            assert robot.did == ["stop"] and not app._exit
            app._leaves_since -= 60.0  # it hangs
            await pilot.press("q")
            await until(pilot, lambda: app._exit)
            assert robot.did == ["stop", "kill"]

    run(work())


@pytest.mark.parametrize("had_to_kill, said", [(False, "Robot kapatıldı"), (True, "Robot programı kapanmadı, zorla kapatıldı")])
def test_the_list_says_how_the_robot_was_closed(console, console_robot, had_to_kill, said):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            console_robot.up = False
            await until(pilot, lambda: not app.link.open)
            app.robot_manager = Program(had_to_kill=had_to_kill)
            await pilot.press("ctrl+k")
            await until(pilot, lambda: isinstance(app.screen, Question))
            await pilot.click("#yes")
            app.robot_manager.live = "STOPPED"
            await until(pilot, lambda: texts(app) == [said] and "Kapalı" in shown(app, "#top"))

    run(work())


def test_commands_are_found_by_name(console):
    app = console()

    async def work():
        async with app.run_test(size=WIDE) as pilot:
            await pilot.press("ctrl+p", *"kumanda")
            await pilot.pause(0.6)
            await pilot.press("down", "enter")
            await until(pilot, lambda: app.page == "hands")

    run(work())
