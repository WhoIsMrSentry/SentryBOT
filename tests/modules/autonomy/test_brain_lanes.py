"""Background lanes, senses and timing record of the brain."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any, Iterator, List

import pytest

from modules.autonomy.services.brain_lanes import LANES, BrainLanes, SenseLoop, offload
from modules.autonomy.services.brain_parts.vocal import VocalMixin
from modules.autonomy.services.brain_pulse import BrainPulse, turn_stages_ms
from modules.autonomy.services.topomap_motion_executor import TopomapMotionExecutor
from modules.common.failure_log import failure_counts


@pytest.fixture
def lanes() -> Iterator[BrainLanes]:
    lanes = BrainLanes(max_waiting=3)
    lanes.start()
    yield lanes
    lanes.stop(timeout_s=0.5)


def _block(lanes: BrainLanes, lane: str) -> threading.Event:
    """Occupy a lane until the returned event is set."""
    started, release = threading.Event(), threading.Event()
    lanes.submit(lane, lambda: (started.set(), release.wait(5.0)))
    assert started.wait(2.0)
    return release


def _drain(lanes: BrainLanes, lane: str) -> None:
    done = threading.Event()
    assert lanes.submit(lane, done.set)
    assert done.wait(2.0)


def test_jobs_of_one_lane_keep_their_order_and_other_lanes_go_on(lanes):
    seen: List[Any] = []
    release = _block(lanes, "body")
    lanes.submit("body", seen.append, 1)
    lanes.submit("body", seen.append, 2)
    _drain(lanes, "notes")  # a stuck lane does not hold up its neighbour
    assert seen == []
    release.set()
    _drain(lanes, "body")
    assert seen == [1, 2]


def test_the_same_job_waits_only_once(lanes):
    seen: List[int] = []
    release = _block(lanes, "deeds")
    assert lanes.submit("deeds", seen.append, 1, key="needs")
    assert not lanes.submit("deeds", seen.append, 2, key="needs")
    release.set()
    _drain(lanes, "deeds")
    assert seen == [1]
    assert lanes.submit("deeds", seen.append, 3, key="needs")


def test_a_job_that_waited_too_long_is_dropped(lanes):
    seen: List[str] = []
    release = _block(lanes, "thoughts")
    lanes.submit("thoughts", seen.append, "stale", max_age_s=0.05)
    lanes.submit("thoughts", seen.append, "still fine", max_age_s=5.0)
    time.sleep(0.1)
    release.set()
    _drain(lanes, "thoughts")
    assert seen == ["still fine"]
    assert lanes.status()["thoughts"]["dropped"] == 1


def test_a_full_lane_drops_the_oldest_job_and_says_so(lanes):
    before = failure_counts().get("brain lane notes", {}).get("count", 0)
    seen: List[int] = []
    release = _block(lanes, "notes")
    for number in range(4):
        lanes.submit("notes", seen.append, number)
    release.set()
    deadline = time.monotonic() + 2.0
    while len(seen) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert seen == [1, 2, 3]
    assert failure_counts()["brain lane notes"]["count"] == before + 1


def test_clear_and_a_failing_job(lanes):
    seen: List[int] = []
    release = _block(lanes, "body")
    lanes.submit("body", seen.append, 1)
    assert lanes.clear("body", "deeds") == 1
    lanes.submit("body", lambda: 1 / 0)
    release.set()
    _drain(lanes, "body")  # still alive after an exception
    assert seen == []


def test_stop_does_not_wait_for_a_hanging_job():
    lanes = BrainLanes()
    lanes.start()
    release = _block(lanes, "words")
    started = time.monotonic()
    lanes.stop(timeout_s=0.2)
    assert time.monotonic() - started < 1.0
    assert not lanes.running and lanes.submit("words", print) is False
    release.set()


def test_offload_runs_inline_without_a_living_brain():
    seen: List[int] = []
    offload(SimpleNamespace(), "body", seen.append, 1)
    offload(SimpleNamespace(lanes=BrainLanes()), "body", seen.append, 2)
    assert seen == [1, 2]
    assert len(set(LANES)) == len(LANES)


def test_sense_loop_wakes_early_and_survives_errors():
    looks: List[float] = []

    def look() -> None:
        looks.append(time.monotonic())
        raise RuntimeError("camera gone")

    sense = SenseLoop("test", look, lambda: 30.0)
    sense.start()
    time.sleep(0.1)
    woken_at = time.monotonic()
    sense.wake()
    time.sleep(0.1)
    sense.stop()
    assert len(looks) == 2 and looks[1] - woken_at < 0.05


def test_pulse_reports_the_pace_of_the_loop():
    pulse = BrainPulse()
    for start in (10.0, 10.1, 10.2, 10.5):
        pulse.beat(start, start + 0.02)
    report = pulse.snapshot()
    assert report["longest_gap_ms"] == pytest.approx(300.0)
    assert report["slowest_pass_ms"] == pytest.approx(20.0)
    assert report["hz"] == pytest.approx(6.0)
    assert BrainPulse().snapshot() == {"hz": 0.0, "longest_gap_ms": 0.0, "slowest_pass_ms": 0.0}


class _Talker(VocalMixin):
    def __init__(self, answer: Any) -> None:
        self._speech_req_lock, self._active_speech_req_id, self._speech_busy = threading.Lock(), "", False
        self._answer = answer
        self.state = {"last_speech_ts": time.time() - 0.2}

    def _answer_speech(self, *_args: Any) -> None:
        assert self._speech_busy
        self._answer()


def test_robot_is_free_again_however_a_sentence_was_answered():
    talker = _Talker(lambda: None)  # follow command, blocked request, offline reply: they return early
    talker._react_to_speech("beni takip et")
    assert talker._speech_busy is False
    stages = turn_stages_ms(talker.state["last_turn_id"])
    assert 200.0 <= stages["speech.answering"] <= stages["speech.answered"]
    broken = _Talker(lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        broken._react_to_speech("merhaba")
    assert broken._speech_busy is False


def test_an_older_answer_does_not_free_the_robot_while_a_newer_one_runs():
    talker = _Talker(None)
    talker._answer = lambda: setattr(talker, "_active_speech_req_id", "newer")
    talker._react_to_speech("merhaba")
    assert talker._speech_busy is True


def test_motion_plan_ends_when_somebody_said_stop(tmp_path):
    client = SimpleNamespace(halted_at=0.0)
    cfg = {"map_path": str(tmp_path / "map.json"), "allow_base_motion": True, "require_ultrasonic_clearance": False}
    executor = TopomapMotionExecutor(cfg, client)
    plan = {"steps": [{"name": "forward"}, {"name": "forward again"}]}
    done: List[str] = []

    def step(item: dict) -> dict:
        done.append(item["name"])
        client.halted_at = time.time()  # "dur" arrives during the first step
        return {"ok": True}

    executor._execute_step = step
    result = executor.execute_goal(plan)
    assert done == ["forward"]
    assert result["actions"][-1]["reason"] == "halted" and result["moved"] is False
    executor.execute_goal(plan)  # a goal picked right after the stop does not start either
    assert done == ["forward"]
    client.halted_at -= 60.0
    executor.execute_goal(plan)
    assert done == ["forward", "forward"]
