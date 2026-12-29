"""One address and one key in the settings, and every part knows where to ask."""
from __future__ import annotations

import pytest

from modules.common import remote_server
from modules.common.config_loader import inject_runtime_secrets
from modules.common.remote_server import connect_remote_server, read_remote_server, with_key

URL, KEY = "https://robot.example.com", "s" * 32


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    monkeypatch.setattr(remote_server, "_keys", {})


def connected(env=None, **settings) -> dict:
    env = {"SENTRYBOT_SERVER_TOKEN": KEY} if env is None else env
    return connect_remote_server({"remote_server": {"url": URL, **settings}}, env)


@pytest.mark.parametrize("cfg", [{}, {"remote_server": None}, {"remote_server": {"url": "", "brain": True, "voice": True}}])
def test_without_an_address_nothing_changes(cfg):
    env = {"SENTRYBOT_SERVER_TOKEN": KEY}
    assert connect_remote_server(dict(cfg), env) == cfg and env == {"SENTRYBOT_SERVER_TOKEN": KEY}


def test_only_what_is_asked_there_is_connected():
    cfg = connected(voice=True)
    assert cfg["speak"]["tts"]["remote"] == {"enabled": True, "endpoint": f"{URL}/tts/synthesize"}
    assert "display" not in cfg and "vlm_bridge" not in cfg
    assert connected(pictures=True)["display"]["remote_image_gen"] == {"enabled": True, "endpoint": URL}
    assert connected(eyes=True, eyes_model="m")["vlm_bridge"]["vision_llm"]["second"] == {"base_url": URL, "model": "m"}


def test_the_brain_there_is_the_only_brain():
    env = {"SENTRYBOT_SERVER_TOKEN": KEY, "OLLAMA_HOST": "http://pc.local:11434"}
    cfg = inject_runtime_secrets(connected(env, brain=True, eyes=True), env)
    assert env["OLLAMA_HOST"] == env["SENTRYBOT_OLLAMA_BASE_URL"] == URL
    assert cfg["ollama"]["base_url"] == cfg["agent"]["ollama_base_url"] == cfg["vlm_bridge"]["vision_llm"]["base_url"] == URL
    assert "second" not in cfg["vlm_bridge"]["vision_llm"]  # the same server would be asked twice


def test_the_address_of_the_environment_goes_first_and_the_key_stays_out_of_the_settings():
    cfg = connected({"SENTRYBOT_SERVER_URL": "http://192.168.1.20:8090/", "SENTRYBOT_SERVER_TOKEN": KEY}, voice=True)
    assert cfg["speak"]["tts"]["remote"]["endpoint"] == "http://192.168.1.20:8090/tts/synthesize"
    assert KEY not in str(cfg)


@pytest.mark.parametrize("url, usable", [
    ("https://robot.example.com", True), ("http://192.168.1.20:8090", True), ("http://whoismrsentry.local:8090", True),
    ("http://100.101.102.103:8090", True), ("http://localhost:8090", True), ("http://pc:8090", True),
    ("http://robot.example.com", False), ("http://8.8.8.8:8090", False), ("robot.example.com", False), ("ftp://pc", False),
])
def test_pictures_and_the_key_leave_the_house_only_encrypted(url, usable):
    assert bool(read_remote_server({"remote_server": {"url": url}}, {}).url) is usable


def test_the_key_goes_only_to_its_server():
    connected()
    assert with_key(URL) == with_key(f"{URL}/api/chat") == {"headers": {"Authorization": f"Bearer {KEY}"}}
    for other in ("http://pc.local:11434", f"{URL}.evil.com/api/chat", "https://robot.example.co", ""):
        assert with_key(other) == {}
