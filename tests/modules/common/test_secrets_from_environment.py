"""Keys come from the environment or .env; example text and empty lines are not keys."""

from __future__ import annotations

import pytest

from modules.common.config_loader import inject_runtime_secrets, is_placeholder_secret, load_dotenv


@pytest.mark.parametrize("text", ["changeme", "replace_me", "replace-with-strong-tts-token", "REPLACE-WITH-YOUR-KEY"])
def test_example_text_is_not_a_key(text):
    assert is_placeholder_secret(text)
    assert inject_runtime_secrets({}, {"SENTRYBOT_VLM_AUTH_TOKEN": text}) == {}


def test_a_real_key_is_used():
    assert not is_placeholder_secret("k7-unit-test")
    cfg = inject_runtime_secrets({}, {"SENTRYBOT_AGENT_AUTH_TOKEN": "k7-unit-test"})
    assert cfg["agent"]["auth_token"] == "k7-unit-test"


def test_an_empty_line_of_the_service_does_not_hide_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("SENTRYBOT_UNIT_A=from-file\nSENTRYBOT_UNIT_B=from-file\n", encoding="utf-8")
    monkeypatch.setenv("SENTRYBOT_UNIT_A", "")
    monkeypatch.setenv("SENTRYBOT_UNIT_B", "from-service")
    load_dotenv(env)
    import os

    assert (os.environ["SENTRYBOT_UNIT_A"], os.environ["SENTRYBOT_UNIT_B"]) == ("from-file", "from-service")
