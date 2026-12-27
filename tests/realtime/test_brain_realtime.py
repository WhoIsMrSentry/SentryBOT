"""Timing and end-to-end checks of the real brain against the simulated robot."""
from __future__ import annotations

import statistics
import threading
import time



def _is_stop(body: dict) -> bool:
    return body.get("cmd") == "drive" and float(body.get("value", 1)) == 0.0


def _stops(sim) -> list:
    return [h for h in sim.esp_commands("drive") if _is_stop(h.body)]


def test_idle_loop_keeps_its_pace_and_http_budget(sim, make_brain, loop_probe):
    brain = make_brain()
    probe = loop_probe(brain)
    brain.start()
    assert sim.wait_for(lambda: len(probe.ends) >= 2, 10.0)
    first, hits_before, t0 = len(probe.ends), len(sim.hits), time.perf_counter()
    time.sleep(4.0)
    passes = len(probe.ends) - first
    assert passes / (time.perf_counter() - t0) >= 1.5
    assert statistics.median(probe.durations_ms[first:]) < 150.0
    assert (len(sim.hits) - hits_before) / passes <= 9.0


def test_spoken_stop_reaches_the_motors_before_the_llm(sim, make_brain):
    sim.llm_delay_s = 1.5
    brain = make_brain()
    brain.system1_engine.decide("merhaba")  # load models outside the measurement
    for _ in range(4):  # said again right away, it must work again
        before, t0 = len(_stops(sim)), time.time()
        threading.Thread(target=brain.on_speech_final, args=("Dur!", "tr", t0), daemon=True).start()
        assert sim.wait_for(lambda n=before: len(_stops(sim)) > n, 1.0), "no stop command reached the ESP"
        assert _stops(sim)[-1].at - t0 < 0.1
        time.sleep(0.2)


def test_polled_stop_reaches_the_motors(sim, make_brain, loop_probe):
    sim.llm_delay_s = 3.0
    brain = make_brain()
    probe = loop_probe(brain)
    brain.start()
    assert sim.wait_for(lambda: len(probe.ends) >= 2, 10.0)
    said_at = sim.say("Dur!")
    assert sim.wait_for(lambda: _stops(sim), 2.0), "no stop command reached the ESP"
    assert _stops(sim)[0].at - said_at < 1.0  # one poll interval plus the reflex


def test_loop_stays_alive_while_the_llm_is_slow(sim, make_brain, loop_probe):
    sim.llm_delay_s = 3.0
    brain = make_brain()
    probe = loop_probe(brain)
    brain.start()
    assert sim.wait_for(lambda: len(probe.ends) >= 2, 10.0)
    sim.say("Bugün hava nasıl olacak?")
    time.sleep(3.0)
    assert probe.longest_gap_s() < 1.0
