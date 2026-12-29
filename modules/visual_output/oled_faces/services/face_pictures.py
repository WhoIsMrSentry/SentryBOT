"""Pictures of the eye display as the page of the robot sends and shows them.

A picture is base64 of the bytes that the display itself takes: eight rows of dots in one byte, the top one lowest.
"""
from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from typing import Any, Dict, List

from PIL import Image

from .eyes.engine import EyeEngine
from .eyes.moods import MOODS

WIDTH, HEIGHT = 128, 64
_SIZE = WIDTH * HEIGHT // 8
_SHOWN_AT_S = 1.0  # a mood with a moving detail is drawn as it looks at this moment


def pack(image: Image.Image) -> str:
    columns = image.convert("1").transpose(Image.Transpose.TRANSPOSE)  # one row of dots for each column of the display
    dots = columns.tobytes("raw", "1;R")
    pages = HEIGHT // 8
    return base64.b64encode(b"".join(dots[page::pages] for page in range(pages))).decode("ascii")


def unpack(text: str) -> Image.Image:
    """The picture; ValueError when it is not one of this display."""
    try:
        packed = base64.b64decode(text, validate=True)
    except binascii.Error as exc:
        raise ValueError("not base64") from exc
    if len(packed) != _SIZE:
        raise ValueError("wrong size")
    dots = b"".join(packed[column::WIDTH] for column in range(WIDTH))
    return Image.frombytes("1", (HEIGHT, WIDTH), dots, "raw", "1;R").transpose(Image.Transpose.TRANSPOSE)


@lru_cache(maxsize=1)
def mood_pictures() -> List[Dict[str, Any]]:
    """Every mood as it looks on the display; `single`: one eye alone can wear it."""
    found = []
    for name, spec in MOODS.items():
        engine = EyeEngine(lambda _image: None, width=WIDTH, height=HEIGHT, widgets=False)
        engine.mood = name
        engine.ew, engine.eh = engine.eye_w + spec.get("dw", 0), engine.eye_h + spec.get("dh", 0)
        found.append({
            "name": name, "picture": pack(engine._render(_SHOWN_AT_S)),
            "single": not (spec.get("bare") or spec.get("decor")),
        })
    return found
