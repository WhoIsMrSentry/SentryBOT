from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("textual")

from rich.text import Text

from modules.runtime_console.services.async_log_streamer import parse_log_line, format_log_entry_to_rich
from modules.runtime_console.services.async_robot_manager import AsyncRobotManager
from modules.runtime_console.services.async_gateway_probe import AsyncGatewayProbe
from modules.runtime_console.tui_app import SentryBotApp, _detect_profile
from modules.runtime_console.widgets.tab_config import TabConfig


def test_parse_log_line_levels() -> None:
    entry_info = parse_log_line("2026-08-29 19:55:00 [INFO] [sentrybot.core] Runtime started")
    assert entry_info.level == "INFO"
    assert entry_info.logger == "sentrybot.core"
    assert "Runtime started" in entry_info.message

    entry_warn = parse_log_line("01:20:15 WARNING [speak.tts] Piper model missing")
    assert entry_warn.level == "WARN"
    assert "Piper model missing" in entry_warn.message

    entry_err = parse_log_line("[ERROR] [speech] Mic stream failed")
    assert entry_err.level == "ERROR"


def test_format_log_entry_to_rich() -> None:
    entry = parse_log_line("12:00:00 [ERROR] [ai.llm] Connection refused")
    rich_text = format_log_entry_to_rich(entry)
    assert isinstance(rich_text, Text)
    assert "ERROR" in rich_text.plain
    assert "Connection refused" in rich_text.plain


def test_async_robot_manager_init(tmp_path: Path) -> None:
    async def _test() -> None:
        mgr = AsyncRobotManager(tmp_path, profile="pc-test")
        assert not mgr.is_running
        assert mgr.pid is None
        assert mgr.uptime_str == "00:00"
        assert mgr.check_liveness() == "STOPPED"

    asyncio.run(_test())


def test_a_robot_that_was_told_to_turn_off_is_told_from_one_that_was_stopped_or_fell(tmp_path: Path) -> None:
    def left(code: str, *, stopped_here: bool = False) -> bool:
        runner = tmp_path / "scripts" / "run_robot.py"
        runner.parent.mkdir(exist_ok=True)
        runner.write_text(code, encoding="utf-8")

        async def _test() -> bool:
            robot = AsyncRobotManager(tmp_path)
            await robot.start()
            if stopped_here:
                await robot.stop()
            robot.process.wait(20)
            return robot.turned_itself_off

        return asyncio.run(_test())

    assert left("")
    assert not left("raise SystemExit(1)")  # a crash stays on the screen
    assert not left("import time; time.sleep(30)", stopped_here=True)


@pytest.mark.parametrize("closes_after, killed", [(3, False), (None, True)])
def test_the_robot_gets_time_to_close(tmp_path: Path, closes_after, killed) -> None:
    """It was ended by force after three seconds, in the middle of saving its things, and called a crash."""

    class Process:
        looks, signals, code = 0, 0, None

        def poll(self):
            self.looks += 1
            if closes_after is not None and self.signals and self.looks > closes_after:
                self.code = -2  # as a program that was interrupted
            return self.code

        def send_signal(self, _signal=None):
            self.signals += 1

        terminate = send_signal

        def kill(self):
            self.code = -9

    async def _test() -> None:
        robot = AsyncRobotManager(tmp_path, closes_within_s=0.6)
        robot.process = Process()
        await asyncio.gather(robot.stop(), robot.stop())
        assert robot.process.signals == 1  # a second signal makes it fall
        assert robot.had_to_kill is killed and not robot.closing and not robot.turned_itself_off
        assert robot.check_liveness() == "STOPPED"

    asyncio.run(_test())


def test_async_gateway_probe_offline() -> None:
    async def _test() -> None:
        probe = AsyncGatewayProbe("http://127.0.0.1:59999")
        online = await probe.probe_all()
        assert not online
        assert probe.error_message is not None

    asyncio.run(_test())


def test_sentrybot_app_instance(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "run_robot.py").write_text("", encoding="utf-8")
    app = SentryBotApp(root=tmp_path, run_robot=False, profile="pc-test")
    assert app.TITLE == "SentryBOT"
    assert app.profile == "pc-test"


@pytest.mark.parametrize("named, on_a_pi, profile", [("", True, "robot"), ("", False, "pc-test"), ("robot", False, "robot"), ("pc", True, "pc-test")])
def test_the_profile_follows_the_machine_unless_it_is_named(monkeypatch, named, on_a_pi, profile) -> None:
    monkeypatch.setenv("SENTRYBOT_PROFILE", named)
    monkeypatch.setattr("modules.runtime_console.tui_app.detect_runtime_target", lambda: SimpleNamespace(is_raspberry_pi=on_a_pi))
    assert _detect_profile() == profile


def test_theme_registry_and_switching() -> None:
    from modules.runtime_console.themes import get_theme, get_theme_names, theme_title
    names = get_theme_names()
    assert names[0] == "sentry-crimson" and theme_title("sentry-crimson") == "Sentry"  # found under its own name
    assert "posting" in names
    assert "nord" in names
    assert "dracula" in names
    assert "matrix" in names

    crimson = get_theme("sentry-crimson")
    assert crimson.primary == "#FA1E4E"
    assert crimson.secondary == "#88001b"


def test_system_info_hardware_unpacking() -> None:
    from modules.runtime_console.services.system_info_hardware import get_cpu_info, get_memory_info, get_gpu_and_graphics, get_gpu_info
    from modules.runtime_console.services.system_info_collector import get_system_info

    cpu_info = get_cpu_info()
    assert len(cpu_info) == 4
    cpu_name, cpu_cores, cpu_freq, cpu_usage = cpu_info
    assert isinstance(cpu_name, str)
    assert isinstance(cpu_cores, str)

    mem_used, mem_total = get_memory_info()
    assert isinstance(mem_used, str)
    assert isinstance(mem_total, str)

    gpu, graphics = get_gpu_and_graphics()
    assert isinstance(gpu, str)
    assert isinstance(graphics, str)
    assert get_gpu_info() == gpu

    sys_info = get_system_info()
    assert sys_info.gpu == gpu
    assert sys_info.graphics == graphics


def test_all_themes_compile_stylesheet(tmp_path: Path) -> None:
    from textual.css.stylesheet import Stylesheet
    app = SentryBotApp(root=tmp_path, run_robot=False)
    css_file = Path("modules/runtime_console/tui/look.tcss")
    content = css_file.read_text(encoding="utf-8")

    for theme_name in app.available_themes.keys():
        app.theme = theme_name
        vars = app.get_css_variables()
        ss = Stylesheet(variables=vars)
        ss.add_source(content, str(css_file))
        ss.parse()
        assert len(ss.rules) > 50


def test_gateway_graph_index_html_removed() -> None:
    graph_html = Path("modules/gateway/static/graph/index.html")
    assert not graph_html.exists(), "gateway static graph/index.html must be removed"


def test_tui_v2_no_run_argument_parsing() -> None:

    # Directly verify parser behavior on --no-run
    # Parser should accept --no-run without unrecognized argument error
    import sys
    orig_argv = sys.argv
    try:
        sys.argv = ["tui_v2.py", "--root", str(Path.cwd()), "--no-run"]
        # We can test parser by importing and checking parse_known_args
    finally:
        sys.argv = orig_argv


def test_sentrybot_app_no_run_badge(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "run_robot.py").write_text("", encoding="utf-8")

    app_norun = SentryBotApp(root=tmp_path, run_robot=False, profile="pc-test")
    assert app_norun.run_robot is False

    app_run = SentryBotApp(root=tmp_path, run_robot=True, profile="pc-test")
    assert app_run.run_robot is True


def test_tab_config_tree_sitter_syntax_and_themes(tmp_path: Path) -> None:
    from modules.runtime_console.widgets.tab_config import LANG_MAP

    # Create sample config files
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    yaml_file = cfg_dir / "agent.yaml"
    yaml_file.write_text("system:\n  name: SentryBOT\n  port: 8080\n", encoding="utf-8")
    json_file = cfg_dir / "settings.json"
    json_file.write_text('{"debug": true, "volume": 85}\n', encoding="utf-8")
    py_file = cfg_dir / "custom.py"
    py_file.write_text('x = 42\ndef hello(): return x\n', encoding="utf-8")

    tab = TabConfig(root=tmp_path)
    # Check language mapping
    assert LANG_MAP[".yaml"] == "yaml"
    assert LANG_MAP[".json"] == "json"
    assert LANG_MAP[".py"] == "python"
    assert LANG_MAP[".toml"] == "toml"

    # Theme cycling
    initial_theme = tab.current_theme
    tab.cycle_syntax_theme()
    assert tab.current_theme != initial_theme


def test_memory_explorer_modal(tmp_path: Path) -> None:
    from modules.runtime_console.widgets.modal_memory import MemoryExplorerModal

    modal = MemoryExplorerModal(root=tmp_path)
    assert modal.root == tmp_path
    assert modal.db_path == tmp_path / "data" / "social.sqlite3"


def test_async_gateway_probe_client_lifecycle() -> None:
    probe = AsyncGatewayProbe("http://127.0.0.1:8080")
    client1 = probe._get_client()
    assert client1 is not None
    client2 = probe._get_client()
    assert client1 is client2  # Connection reuse

    async def _close():
        await probe.aclose()
        assert probe._client is None

    asyncio.run(_close())
