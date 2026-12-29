import time

from modules.arduino_serial.services.safety_watchdog import HardwareSafetyWatchdog


def test_watchdog_lifecycle():
    tripped_reasons = []

    def on_estop(reason: str):
        tripped_reasons.append(reason)

    wd = HardwareSafetyWatchdog(
        timeout_s=0.3,
        check_interval_s=0.05,
        on_estop_callback=on_estop,
    )
    assert wd.status()["active"] is False

    wd.start()
    assert wd.status()["active"] is True
    assert wd.status()["tripped"] is False

    # Feed periodically
    for _ in range(4):
        time.sleep(0.08)
        wd.feed("test_feed")

    # Should not be tripped because we fed it
    assert wd.status()["tripped"] is False
    assert len(tripped_reasons) == 0

    # Now let it expire
    time.sleep(0.4)
    status = wd.status()
    assert status["tripped"] is True
    assert len(tripped_reasons) == 1
    assert "timeout" in tripped_reasons[0].lower()

    # Test re-arm
    wd.reset_trip()
    assert wd.status()["tripped"] is False

    wd.stop()
    assert wd.status()["active"] is False



def test_a_board_that_never_answered_is_not_lost():
    """Without a board the robot raised a red emergency six seconds after every start."""
    tripped = []
    wd = HardwareSafetyWatchdog(timeout_s=0.1, check_interval_s=0.02, on_estop_callback=tripped.append)
    wd.start()
    try:
        time.sleep(0.3)
        assert not tripped and wd.status()["board_seen"] is False
        wd.feed("esp_hb")  # now it is there, and its silence counts
        time.sleep(0.3)
        assert len(tripped) == 1
    finally:
        wd.stop()


def test_motion_is_watched_even_before_the_first_answer():
    tripped = []
    wd = HardwareSafetyWatchdog(timeout_s=0.1, check_interval_s=0.02, on_estop_callback=tripped.append)
    wd.start()
    try:
        wd.set_motion_state(True)
        time.sleep(0.3)
        assert len(tripped) == 1
    finally:
        wd.stop()
