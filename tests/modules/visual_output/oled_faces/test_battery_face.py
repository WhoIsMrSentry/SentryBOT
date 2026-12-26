"""The eyes and the strip above them follow the battery."""
from __future__ import annotations

import pytest

pytest.importorskip("PIL")

from modules.visual_output.oled_faces.config_loader import load_config
from modules.visual_output.oled_faces.xOledFacesService import xOledFacesService

from .test_talking_face import Face


@pytest.fixture
def service():
    made = xOledFacesService(cfg=load_config(overrides={"display": {"enabled": False}}))
    made.display._engine = Face().engine
    return made


def test_low_battery_and_charged_again_have_their_own_eyes(service, monkeypatch) -> None:
    shown = []
    monkeypatch.setattr(service.display, "apply", lambda mode, name, **_how: shown.append((mode, name)) or True)
    for event in ("power.low", "power.fine"):
        service.on_gesture_event(event, {})
        service._last_apply_ts = service._active_hold_until = 0.0  # hours lie between the two
    assert shown == [("bitmap", "battery_low"), ("bitmap", "battery_full")]


def test_the_strip_shows_only_what_was_measured(service) -> None:
    engine = service.display._engine
    for state, text in (({"battery_percent": 42.4}, "42%"), ({"battery_percent": None}, ""), ({"battery_percent": 7}, "7%"), ({}, "")):
        service._maybe_feed_widgets(state)
        assert engine._widget_battery == text
