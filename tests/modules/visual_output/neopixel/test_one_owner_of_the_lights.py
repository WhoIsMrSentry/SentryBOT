"""One owner of the lights: the resting light shares them with short effects, a conversation does not."""

from __future__ import annotations

import time

import pytest

from modules.visual_output.neopixel.services.driver import NeoDriverConfig
from modules.visual_output.neopixel.services.runner import NeoRunner

EFFECTS = ["RAINBOW", "COMET", "PULSE", "BREATHE", "WAVE", "TWINKLE", "METEOR", "THEATER_CHASE", "RANDOM_BLINK"]


@pytest.fixture
def lights():
    made = []

    def make(voice=None, **companion):
        cfg = {
            "enabled": True, "tick_ms": 5, "effects": {"hold_s": 0.15, "max_s": 0.4},
            "layout": {"jewel_start": 0, "jewel_count": 7, "sticks": [{"start": 7, "count": 8}, {"start": 15, "count": 8}]},
            **companion,
        }
        made.append(NeoRunner(NeoDriverConfig(num_leds=23, backend="sim"), companion_cfg=cfg, voice=voice or (lambda _at: None)))
        return made[-1]

    yield make
    for runner in made:
        runner.stop()


def _pixels(runner):
    return [tuple(pixel) for pixel in runner.frame_snapshot()["leds"]]


def _wait(test, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.005)
    return False


def test_the_resting_light_does_not_refuse_effects(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    assert [name for name in EFFECTS if not runner.animate(name, color=(255, 0, 0))] == []


def test_an_effect_is_seen_and_the_resting_light_comes_back(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    assert _wait(lambda: len(set(_pixels(runner))) > 2)
    assert runner.fill(200, 0, 0)
    red = _pixels(runner)[0]
    assert red[0] > 0 and red[1] == red[2] == 0 and set(_pixels(runner)) == {red}
    time.sleep(0.05)
    assert set(_pixels(runner)) == {red}  # nobody draws over it
    assert _wait(lambda: len(set(_pixels(runner))) > 2)
    assert runner.companion_status()["mode"] == "eye"


def test_an_endless_effect_ends_when_the_resting_light_wants_back(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    runner.animate("BREATHE", color=(255, 0, 0), iterations=50)
    assert _wait(lambda: runner.companion_status()["lent"])
    assert _wait(lambda: not runner.companion_status()["lent"], 1.0)


@pytest.mark.parametrize("mode", ["listen", "thinking", "wake_spin"])
def test_a_conversation_keeps_the_lights(lights, mode):
    runner = lights()
    runner.companion_set_mode(mode)
    assert not runner.animate("RAINBOW") and not runner.fill(1, 2, 3)


def test_somebody_who_speaks_ends_an_effect_at_once(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    runner.animate("BREATHE", color=(255, 0, 0), iterations=50)
    assert _wait(lambda: runner.companion_status()["lent"])
    runner.companion_set_mode("listen")
    assert not runner.companion_status()["lent"]
    assert _wait(lambda: runner.companion_status()["active_animation"] == "", 0.3)


def test_a_new_resting_colour_does_not_cut_an_effect_off(lights):
    """The mood changes: the effect and the new colour of the resting light arrive together."""
    runner = lights()
    runner.companion_set_mode("eye")
    runner.animate("BREATHE", color=(255, 0, 0), iterations=50)
    assert _wait(lambda: runner.companion_status()["lent"])
    runner.companion_set_mode("eye")
    runner.companion_set_mode("face")
    assert runner.companion_status()["lent"]


def test_without_a_resting_light_everything_is_as_before(lights):
    runner = lights()
    assert runner.fill(10, 0, 0)
    before = _pixels(runner)
    time.sleep(0.25)
    assert _pixels(runner) == before


def test_the_lights_follow_the_voice(lights):
    voice = {"level": None}
    runner = lights(voice=lambda _at: voice["level"])
    runner.companion_set_mode("eye")

    def brightness(level):
        voice["level"] = level
        time.sleep(0.25)
        return sum(sum(pixel) for pixel in _pixels(runner))

    quiet, half, loud = brightness(0.0), brightness(0.5), brightness(1.0)
    assert 0 < quiet < half < loud and loud > 2 * quiet
    assert not runner.animate("RAINBOW")  # it is talking
    voice["level"] = None
    assert runner.animate("RAINBOW")


def test_the_api_says_who_has_the_lights(lights):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from modules.visual_output.neopixel.api.router import get_router

    runner, app = lights(), FastAPI()
    app.include_router(get_router(runner))
    client = TestClient(app)
    client.post("/neopixel/companion/mode", json={"mode": "eye"})
    assert client.post("/neopixel/animate", json={"name": "RAINBOW"}).json()["ok"] is True
    assert client.post("/neopixel/emote", params={"emotion": "joy"}).json()["ok"] is True
    client.post("/neopixel/companion/mode", json={"mode": "listen"})
    answer = client.post("/neopixel/animate", json={"name": "RAINBOW"}).json()
    assert answer["ok"] is False and answer["error"] == "the robot is listening or talking"


# ── A light that a person asked for ──────────────────────────────────────────

def _only(runner, *colour_on):
    """Every LED shows the same colour, made of these channels only (red, green, blue)."""
    pixels = set(_pixels(runner))
    return len(pixels) == 1 and [value > 0 for value in next(iter(pixels))] == [bool(c) for c in colour_on]


def test_a_light_somebody_asked_for_waits_for_the_answer_and_stays(lights):
    """'Make the lights red' arrives while the robot thinks; it was refused."""
    runner = lights()
    runner.companion_set_mode("thinking")
    assert runner.animate("SOLID", color=(220, 0, 0), order=True)
    time.sleep(0.05)
    assert not _only(runner, 1, 0, 0)  # it still shows that it thinks
    runner.companion_set_mode("eye")
    assert _wait(lambda: _only(runner, 1, 0, 0))
    time.sleep(0.3)  # longer than an effect may last
    assert _only(runner, 1, 0, 0) and not runner.animate("COMET")  # moods do not cover it
    runner.companion_set_mode("listen")
    assert _wait(lambda: not _only(runner, 1, 0, 0))
    runner.companion_set_mode("eye")
    assert _wait(lambda: _only(runner, 1, 0, 0))


def test_lights_off_means_off_even_when_the_robot_talks(lights):
    voice = {"level": None}
    runner = lights(voice=lambda _at: voice["level"])
    runner.companion_set_mode("eye")
    assert runner.animate("OFF", order=True)
    assert _wait(lambda: _only(runner, 0, 0, 0))
    voice["level"] = 1.0
    runner.companion_set_mode("listen")
    time.sleep(0.05)
    assert _only(runner, 0, 0, 0)


def test_an_animation_somebody_asked_for_plays_after_the_answer(lights):
    runner = lights()
    runner.companion_set_mode("thinking")
    assert runner.animate("BLINK", color=(0, 0, 255), order=True)
    time.sleep(0.05)
    assert runner.companion_status()["active_animation"] == ""
    runner.companion_set_mode("eye")
    assert _wait(lambda: runner.companion_status()["active_animation"] == "BLINK")
    assert _wait(lambda: not runner.companion_status()["lent"])
    time.sleep(0.05)
    assert max(_pixels(runner)[7:], key=sum)[:2] == (0, 0)  # and the colour stays: the brows breathe in blue


def test_breathing_is_the_usual_light_again(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    runner.animate("SOLID", color=(220, 0, 0), order=True)
    assert _wait(lambda: _only(runner, 1, 0, 0))
    runner.animate("BREATHE", order=True)
    assert _wait(lambda: len(set(_pixels(runner))) > 2)


def test_a_light_somebody_asked_for_does_not_stay_for_ever(lights):
    runner = lights(effects={"hold_s": 0.1, "max_s": 0.2, "order_stays_s": 0.3})
    runner.companion_set_mode("eye")
    runner.animate("SOLID", color=(220, 0, 0), order=True)
    assert _wait(lambda: _only(runner, 1, 0, 0))
    assert _wait(lambda: len(set(_pixels(runner))) > 2, 1.0)


def test_the_api_passes_an_order_on(lights):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from modules.visual_output.neopixel.api.router import get_router

    runner, app = lights(), FastAPI()
    app.include_router(get_router(runner))
    client = TestClient(app)
    client.post("/neopixel/companion/mode", json={"mode": "eye"})
    assert client.post("/neopixel/animate", json={"name": "SOLID", "color": "#DC0000", "order": True}).json()["ok"]
    assert _wait(lambda: _only(runner, 1, 0, 0))
    refused = client.post("/neopixel/animate", json={"name": "COMET"}).json()
    assert refused["ok"] is False and refused["error"] == "somebody asked for this light"
    assert client.post("/neopixel/fill?r_=0&g=0&b=200&order=true").json()["ok"]
    assert _wait(lambda: _only(runner, 0, 0, 1))
    assert client.post("/neopixel/clear?order=true").json()["ok"]
    assert _wait(lambda: _only(runner, 0, 0, 0))


def test_a_forgotten_conversation_ends_by_itself(lights):
    """Nobody said that the robot stopped thinking: the lights do not stay taken for ever."""
    runner = lights(effects={"hold_s": 0.1, "max_s": 0.2, "conversation_max_s": 0.2})
    runner.companion_set_mode("thinking")
    assert not runner.animate("COMET")
    assert _wait(lambda: runner.companion_status()["mode"] == "eye", 1.0)
    assert runner.animate("COMET")


def test_the_last_wish_counts(lights):
    """'Blink blue' ... 'no, as usual', both said before the robot was done: nothing blinks."""
    runner = lights()
    runner.companion_set_mode("thinking")
    runner.animate("COMET", color=(0, 0, 255), order=True)
    runner.animate("BREATHE", order=True)
    runner.companion_set_mode("eye")
    assert not _wait(lambda: runner.companion_status()["active_animation"] != "", 0.3)


# ── Single lights in a colour of their own ───────────────────────────────────

BROW = {index: (250, 0, 0) for index in range(7, 15)}


def _is(pixel, *colour_on):
    return [value > 0 for value in pixel] == [bool(c) for c in colour_on]


def test_single_lights_keep_their_colour_and_the_others_go_on(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    assert runner.paint({3: (0, 250, 0), **BROW})
    assert _wait(lambda: _is(_pixels(runner)[3], 0, 1, 0) and all(_is(pixel, 1, 0, 0) for pixel in _pixels(runner)[7:15]))
    first = _pixels(runner)[15:]
    assert _wait(lambda: _pixels(runner)[15:] != first)  # the other brow still breathes
    assert _is(_pixels(runner)[3], 0, 1, 0)
    assert runner.companion_status()["painted"] == [3, *BROW] and runner.companion_status()["asked_for"]
    assert not runner.animate("COMET")  # moods do not cover it


def test_a_conversation_covers_single_lights_and_they_come_back(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    runner.paint(BROW)
    assert _wait(lambda: _is(_pixels(runner)[7], 1, 0, 0))
    runner.companion_set_mode("thinking")
    assert _wait(lambda: not _is(_pixels(runner)[7], 1, 0, 0))
    runner.companion_set_mode("eye")
    assert _wait(lambda: _is(_pixels(runner)[7], 1, 0, 0))


def test_one_light_after_the_other_and_back_again(lights):
    runner = lights()
    runner.companion_set_mode("eye")
    runner.animate("SOLID", color=(0, 0, 250), order=True)
    runner.paint({0: (250, 0, 0)})
    assert _wait(lambda: _is(_pixels(runner)[0], 1, 0, 0) and all(_is(pixel, 0, 0, 1) for pixel in _pixels(runner)[1:]))
    runner.paint({0: None, 8: None})
    assert runner.companion_status()["painted"] == [i for i in range(23) if i not in (0, 8)]
    runner.animate("BREATHE", order=True)
    assert runner.companion_status()["painted"] == [] and not runner.companion_status()["asked_for"]


def test_all_lights_painted_black_stay_dark_when_the_robot_talks(lights):
    runner = lights(voice=lambda _at: 1.0)
    runner.companion_set_mode("listen")
    runner.paint(dict.fromkeys(range(23), (0, 0, 0)))
    assert _wait(lambda: _only(runner, 0, 0, 0))
    runner.paint({4: (250, 0, 0)})  # no longer off: the voice shows again
    assert _wait(lambda: not _only(runner, 0, 0, 0))


def test_lights_can_be_painted_without_a_resting_light(lights):
    runner = lights()
    assert runner.paint({2: (0, 0, 250)})
    assert _is(_pixels(runner)[2], 0, 0, 1) and not any(_pixels(runner)[3])
    assert not runner.paint({23: (0, 0, 250)}) and not runner.paint({-1: None})


def test_the_api_paints_and_says_what_is_wrong(lights):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from modules.visual_output.neopixel.api.router import get_router

    runner, app = lights(layout={"jewel_count": 7, "jewel_center_index": 6}), FastAPI()
    app.include_router(get_router(runner))
    client = TestClient(app)
    client.post("/neopixel/companion/mode", json={"mode": "eye"})
    paint = lambda pixels: client.post("/neopixel/paint", json={"pixels": pixels})  # noqa: E731
    assert paint({"6": "#FF2D55", "7": "#00FF00"}).json() == {"ok": True, "error": None}
    status = client.get("/neopixel/companion/status").json()
    assert status["painted"] == [6, 7] and status["centre"] == 6
    assert paint({"6": None}).json()["ok"] and runner.companion_status()["painted"] == [7]
    assert paint({"6": "bordo"}).json() == {"ok": False, "error": "unknown colour"}
    assert paint({"99": "#FF2D55"}).json() == {"ok": False, "error": "unknown light"}
    assert paint({}).status_code == 422
