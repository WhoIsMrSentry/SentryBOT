"""What the terminal console draws with letters, and what it reads from the log file."""
from __future__ import annotations

import base64
import io
import time

import pytest
from PIL import Image

from modules.runtime_console.story import modules
from modules.runtime_console.tui import draw
from modules.runtime_console.tui.robot import OwnLog, Pulse


def rows(text):
    return text.plain.split("\n")


def ink_at(text, row, column):
    """The style of one letter."""
    at = sum(len(line) + 1 for line in rows(text)[:row]) + column
    return " ".join(str(span.style) for span in text.spans if span.start <= at < span.end)


@pytest.mark.parametrize("pan, tilt, said", [
    (12.4, -3.0, "12° sola, 3° aşağı"), (-20.0, 0.2, "20° sağa"), (0.0, 0.0, "düz karşıya"), (None, 3.0, "veri yok"), (-0.3, 9.6, "10° yukarı"),
])
def test_where_the_head_points_in_words(pan, tilt, said):
    assert draw.looks(pan, tilt) == said


def test_numbers_are_written_as_in_turkish():
    assert (draw.comma(1.25, 1), draw.seconds(6.16), draw.seconds(None)) == ("1,2", "6,2 sn", "")


@pytest.mark.parametrize("value, cells", [(-1.0, 0), (0.0, 0), (0.5, 10), (1.0, 20), (7.0, 20)])
def test_a_bar_is_always_as_wide_as_it_was_asked(value, cells):
    text = draw.bar(value, 20, "#ffffff", "#222222").plain
    assert len(text) == 20 and text.count("█") == cells


def test_a_part_of_a_cell_is_drawn_too():
    assert draw.bar(0.53, 10, "#ffffff", "#222222").plain[5] in "▎▍"


def test_columns_grow_from_the_floor():
    drawn = rows(draw.chart([0.0, 0.5, 1.0], 4, "#ffffff"))
    assert drawn == ["  █", "  █", " ██", "▁██"]
    assert draw.spark([0.0, 1.0, 9.0], "#ffffff").plain == "▁██"


def test_the_dot_of_a_scale_never_leaves_it():
    for value, at in ((-90, 0), (-55, 0), (0, 8), (55, 16), (300, 16)):
        line = draw.scale(value, -55, 55, 16, "#111111", "#ffffff").plain
        assert line.index("●") == at and len(line) == 17
    assert "●" not in draw.scale(None, -55, 55, 16, "#111111", "#ffffff").plain


def test_the_aim_is_seen_with_the_eyes_of_the_robot():
    reach = {"pan": (-55, 55), "tilt": (-35, 25)}

    def dot(pan, tilt):
        for y, row in enumerate(rows(draw.aim(pan, tilt, reach, "#111111", "#ffffff"))):
            if "●" in row:
                return row.index("●"), y

    middle = dot(0, 0)
    assert dot(40, 0)[0] < middle[0] < dot(-40, 0)[0] and dot(0, 20)[1] < middle[1] < dot(0, -30)[1]
    assert dot(None, None) is None


def test_the_eyes_of_the_display_become_letters():
    page = bytearray(1024)
    for x in range(64):  # the left half of the display is lit
        for y in range(8):
            page[x + y * 128] = 0xFF
    dots = draw.eye_dots(base64.b64encode(bytes(page)).decode(), 24, 6)
    assert all(row == [True] * 12 + [False] * 12 for row in dots)
    assert not any(map(any, draw.eye_dots(None, 24, 6))) and not any(map(any, draw.eye_dots(base64.b64encode(b"short").decode(), 24, 6)))


def test_the_face_shows_each_light_where_it_sits():
    dark, red = [[0, 0, 0]] * 23, [255, 0, 0]
    face = draw.Face()
    for number, (row, column) in {0: (6, 35), 7: (2, 33), 14: (2, 40), 15: (2, 3), 22: (2, 10)}.items():
        leds = [red if i == number else led for i, led in enumerate(dark)]
        text = face.draw(leds, None, True, "#000000")
        assert "#ff0000" in ink_at(text, row, column), number
        assert "#ff0000" not in " ".join(str(span.style) for span in face.draw(dark, None, True, "#000000").spans)
    for number, (row, column) in {6: (6, 35), 0: (5, 35)}.items():  # the robot says that light 6 is in the middle
        text = face.draw([red if i == number else led for i, led in enumerate(dark)], None, True, "#000000", 6)
        assert "#ff0000" in ink_at(text, row, column), number
    size = rows(face.draw(None, None, False, "#000000"))
    assert (len(size), {len(row) for row in size}) == (10, {44})


def test_who_is_seen_gets_a_frame_in_the_camera_picture():
    raw = io.BytesIO()
    Image.new("RGB", (64, 48), (10, 200, 30)).save(raw, "PNG")
    seen = [{"person": True, "box": [0.25, 0.25, 0.75, 1.0]}, {"person": False, "box": [0, 0, 1, 1]}]
    text = draw.camera_picture(raw.getvalue(), seen, 40, 20, "#ff8a3d")
    assert (len(rows(text)), len(rows(text)[0])) == (10, 40)
    assert "#ff8a3d" in ink_at(text, 2, 20) and "#ff8a3d" in ink_at(text, 9, 30) and ink_at(text, 5, 20) == "#0ac81e on #0ac81e"


def test_the_small_graphs_show_real_work_only():
    pulse = Pulse(modules())
    pulse.beat({})
    assert "sistem" not in pulse.modules and not any(map(any, pulse.modules.values()))
    pulse.beat({"mic": 0.4, "voice": None, "leds": [[0, 51, 0]], "drive": 0.0, "turn": -0.5,
                "slow": {"host": {"cpu_pct": 30.0}, "lines": {"beyin": {"busy": 0.7}}}})
    last = {name: past[-1] for name, past in pulse.modules.items()}
    assert last == {"duyma": 0.4, "beyin": 0.7, "ses": 0.0, "hafiza": 0.0, "gorme": 0.0, "yuz": 0.2, "hareket": 1.0, "otonomi": 0.0}
    assert pulse.processor[-1] == 0.3 and pulse.microphone[-1] == 0.4


# --- the log file ------------------------------------------------------------------------------------------------------


def test_the_log_file_is_told_like_the_robot_tells_it(tmp_path):
    log = tmp_path / "logs" / "sentry.log"
    log.parent.mkdir()
    old, now = (time.strftime("%H:%M:%S", time.localtime(time.time() - back)) for back in (300, 0))
    log.write_text(
        f"{old} | WARNING  | camera | Camera hardware unavailable: an earlier run\n"
        f"{now} | WARNING  | camera | Camera hardware unavailable: no sensor\n"
        f"{now} | WARNING  | camera | Camera hardware unavailable: no sensor\n"  # two loggers wrote it
        f"{now} | ERROR    | agent.core | Tool web_search failed: timeout\nTraceback (most recent call last):\n  File x\n",
        encoding="utf-8",
    )
    own = OwnLog(tmp_path)
    own.begin(time.time() - 60)
    first, second = own.events()
    assert (first["text"], first["count"], first["module"]) == ("Kamera yok", 1, "gorme")
    assert "Traceback" in second["detail"] and "File x" in second["detail"]
    assert first["id"] < 0 and second["id"] < 0  # never the number of something that the robot itself told
    with log.open("a", encoding="utf-8") as more:
        more.write(f"{now} | INFO     | gateway | Gateway ready: 27 modules\n")
    own.read_on()
    assert own.events()[-1]["text"] == "Robot açıldı: 27 modül hazır"


def test_no_log_file_is_no_trouble(tmp_path):
    own = OwnLog(tmp_path)
    own.begin(0.0)
    own.read_on()
    assert own.events() == []
