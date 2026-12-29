"""Pictures made of letters: bars, small graphs, the robot's face and the camera picture."""
from __future__ import annotations

import base64
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from rich.text import Text

NO_VALUE = "veri yok"
OFF_LIGHT = "#26343d"
_EYE, _EYE_BACK = "#38c8ff", "#03080f"
_STEPS = " ▁▂▃▄▅▆▇█"
_PARTS = " ▏▎▍▌▋▊▉"
# One letter holds two by two dots; the number tells which: 1 upper left, 2 upper right, 4 lower left, 8 lower right.
_QUARTERS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"
Pixels = List[List[str]]


def comma(value: float, digits: int = 0) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def seconds(value: Optional[float]) -> str:
    return "" if value is None else f"{comma(value, 1)} sn"


def way(value: Optional[float], more: str, less: str) -> str:
    """An angle in words: `more` is where it grows to, "12° sola"."""
    if value is None:
        return NO_VALUE
    return "düz" if abs(value) < 0.5 else f"{abs(value):.0f}° {more if value > 0 else less}"


def looks(pan: Optional[float], tilt: Optional[float]) -> str:
    """Where the head points."""
    if pan is None or tilt is None:
        return NO_VALUE
    parts = [way(pan, "sola", "sağa"), way(tilt, "yukarı", "aşağı")]
    return ", ".join(part for part in parts if part != "düz") or "düz karşıya"


def mix(a: str, b: str, share: float) -> str:
    share = max(0.0, min(1.0, share))
    pairs = ((int(a[i : i + 2], 16), int(b[i : i + 2], 16)) for i in (1, 3, 5))
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in pairs)


def spark(values: Sequence[float], color: str, top: float = 1.0) -> Text:
    """One row of columns; a resting module still draws its thinnest line."""
    return Text("".join(_STEPS[max(1, min(8, round(value / top * 8)))] for value in values), style=color)


def bar(value: float, width: int, color: str, track: str) -> Text:
    full = max(0.0, min(1.0, value)) * width
    whole = int(full)
    part = "" if whole >= width else _PARTS[int((full - whole) * 8)].strip()
    return Text.assemble(("█" * whole + part, f"{color} on {track}"), (" " * (width - whole - len(part)), f"on {track}"))


def chart(values: Sequence[float], rows: int, color: str, top: float = 1.0, wide: int = 1) -> Text:
    """Columns that are several rows high."""
    out = Text(no_wrap=True)
    for row in range(rows - 1, -1, -1):
        for value in values:
            step = max(0, min(8, round((value / top * rows - row) * 8)))
            out.append((_STEPS[step] if step or row else "▁") * wide + (" " if wide > 1 else ""), color)
        out.append("\n" if row else "")
    return out


def scale(value: Optional[float], low: float, high: float, width: int, line: str, dot: str) -> Text:
    """A line from `low` to `high` with a dot where the value is."""
    if value is None:
        return Text("─" * width + "─", line)
    at = round((max(low, min(high, value)) - low) / (high - low) * width)
    return Text.assemble(("─" * at, line), ("●", dot), ("─" * (width - at), line))


def pixels(rows: Pixels) -> Text:
    """Two dots in one letter: the upper and the lower half in their own colours."""
    out = Text(no_wrap=True)
    for y in range(0, len(rows) - 1, 2):
        for up, down in zip(rows[y], rows[y + 1]):
            out.append("▀", f"{up} on {down}")
        out.append("\n" if y + 2 < len(rows) - 1 else "")
    return out


def eye_dots(packed: Optional[str], width: int, height: int) -> List[List[bool]]:
    """The 128x64 dots of the eye display, made smaller: a dot is lit when a quarter of its field is."""
    dark = [[False] * width for _ in range(height)]
    data = base64.b64decode(packed) if packed else b""
    if len(data) < 1024:
        return dark
    lit = [[0] * width for _ in range(height)]
    for y in range(64):
        for x in range(128):
            if data[x + (y >> 3) * 128] >> (y & 7) & 1:
                lit[y * height // 64][x * width // 128] += 1
    enough = 128 * 64 / (width * height) / 4
    return [[count >= enough for count in row] for row in lit]


class Face:
    """The front of the robot, 44x20 dots: brows, eye display, camera, sonar and the round light."""

    WIDTH, HEIGHT = 44, 20
    _PLATE, _GONE = "#e4eaf2", "#4a555d"
    _SCREEN = (8, 1, 14, 4)  # letters: from column, from row, columns to, rows to

    def __init__(self) -> None:
        self._eyes: Tuple[Optional[str], List[List[bool]]] = ("?", [])

    def draw(self, leds: Optional[Sequence[Sequence[float]]], eyes: Optional[str], there: bool, back: str,
             centre: int = 0) -> Text:
        """`back`: the colour behind the plate, `there`: False while the robot is not reached, `centre`: the middle light."""
        plate = self._plate(leds or [], self._PLATE if there else self._GONE, back, centre)
        if self._eyes[0] != eyes:
            self._eyes = (eyes, eye_dots(eyes, 24, 6))
        dots, out = self._eyes[1], Text(no_wrap=True)
        for row in range(self.HEIGHT // 2):
            for column in range(self.WIDTH):
                x, y = (column - 16) * 2, (row - 1) * 2
                if 0 <= x < 24 and 0 <= y < 6:
                    number = dots[y][x] + 2 * dots[y][x + 1] + 4 * dots[y + 1][x] + 8 * dots[y + 1][x + 1]
                    out.append(_QUARTERS[number], f"{_EYE} on {_EYE_BACK}")
                else:
                    out.append("▀", f"{plate[row * 2][column]} on {plate[row * 2 + 1][column]}")
            out.append("\n" if row < self.HEIGHT // 2 - 1 else "")
        return out

    def _plate(self, leds: Sequence[Sequence[float]], color: str, back: str, centre: int) -> Pixels:
        dots = [[color] * self.WIDTH for _ in range(self.HEIGHT)]
        lights = [self._light(leds[i]) if i < len(leds) else OFF_LIGHT for i in range(23)]
        for i in range(8):  # 7-14 are the brow over the round light, 15-22 the other one
            for y in (3, 4):
                dots[y][3 + i], dots[y][33 + i] = lights[15 + i], lights[7 + i]
        for radius, ink in ((4.4, "#c3ced9"), (3.2, "#1e293b"), (1.6, "#0a1018")):
            self._disc(dots, 8.5, 13.5, radius, ink)
        for y in range(11, 17):
            dots[y][20:24] = ["#0b1120"] * 4
        for y in (13, 14):
            dots[y][21:23] = ["#475569"] * 2
        self._disc(dots, 35.5, 13.5, 4.4, "#182234")
        dots[13][35] = lights[centre]
        for place, i in enumerate(i for i in range(7) if i != centre):
            angle = math.radians(-90 + place * 60)
            dots[int(13.5 + math.sin(angle) * 2.7)][int(35.5 + math.cos(angle) * 2.7)] = lights[i]
        for y, x in ((0, 0), (0, 1), (1, 0)):  # round corners
            for row, column in ((y, x), (y, -1 - x), (-1 - y, x), (-1 - y, -1 - x)):
                dots[row][column] = back
        return dots

    @staticmethod
    def _light(led: Sequence[float]) -> str:
        bright = max(led) / 255.0
        if bright < 0.02:
            return OFF_LIGHT
        full = "#" + "".join(f"{round(value / bright):02x}" for value in led)
        return mix(OFF_LIGHT, full, 0.35 + 0.65 * bright)  # a dim light is still seen on a lit screen

    @staticmethod
    def _disc(dots: Pixels, cx: float, cy: float, radius: float, ink: str) -> None:
        for y in range(int(cy - radius), int(cy + radius) + 1):
            for x in range(int(cx - radius), int(cx + radius) + 1):
                if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 < radius * radius:
                    dots[y][x] = ink


def camera_picture(jpeg: bytes, seen: Sequence[Dict[str, Any]], width: int, height: int, frame: str) -> Text:
    """The camera picture in `width` x `height` dots, with a frame around everybody the robot sees."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(jpeg)) as image:
        small = image.convert("RGB").resize((width, height), Image.Resampling.BOX)
    data = small.tobytes()
    dots = [["#%02x%02x%02x" % tuple(data[(y * width + x) * 3 : (y * width + x) * 3 + 3]) for x in range(width)] for y in range(height)]
    for one in seen:
        if one.get("person"):
            _frame(dots, one["box"], frame)
    return pixels(dots)


def _frame(dots: Pixels, box: Sequence[float], ink: str) -> None:
    height, width = len(dots), len(dots[0])
    x0, y0, x1, y1 = (min(size - 1, int(part * size)) for part, size in zip(box, (width, height, width, height)))
    for x in range(x0, x1 + 1):
        dots[y0][x] = dots[y1][x] = ink
    for y in range(y0, y1 + 1):
        dots[y][x0] = dots[y][x1] = ink


def aim(pan: Optional[float], tilt: Optional[float], reach: Dict[str, Sequence[float]], line: str, dot: str) -> Text:
    """Where the head looks, as a dot in the field before the robot, seen with its own eyes: its left is left."""
    (right, left), (low, high) = reach.get("pan") or (-55, 55), reach.get("tilt") or (-35, 25)
    width, height = 42, 10

    def place(side: float, up: float) -> Tuple[int, int]:
        x, y = (left - side) / (left - right), (high - up) / (high - low)
        return round(max(0.0, min(1.0, x)) * width), round(max(0.0, min(1.0, y)) * height)

    middle, at = place(0, 0), None if pan is None or tilt is None else place(pan, tilt)
    out = Text(no_wrap=True)
    for y in range(height + 1):
        for x in range(width + 1):
            if (x, y) == at:
                out.append("●", dot)
            else:
                out.append("┼" if (x, y) == middle else "─" if y == middle[1] else "│" if x == middle[0] else " ", line)
        out.append("\n" if y < height else "")
    return out
