"""What the model on the PC gets to see and to read.

Measured on 2026-12-26: shown a wide (16:9) picture of a desk with a key, it answered "I do not see it"; the same
picture on a 4:3 canvas gave "on the table, beside the cup", and its boxes were right within 1 %.
"""
from __future__ import annotations

import base64

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from modules.vlm_bridge.services import vision_prompts  # noqa: E402
from modules.vlm_bridge.services.picture_fit import fit_picture, picture_share, pieces  # noqa: E402
from modules.vlm_bridge.services.vision_client import encode_picture  # noqa: E402


@pytest.mark.parametrize("shape", [(720, 1280), (480, 640), (960, 960), (240, 320)])
def test_every_picture_arrives_in_4_by_3_and_whole(shape):
    frame = np.full((*shape, 3), 255, np.uint8)
    sent = encode_picture(frame, max_width=640)
    seen = cv2.imdecode(np.frombuffer(base64.b64decode(sent), np.uint8), cv2.IMREAD_COLOR)
    assert seen.shape[:2] == (480, 640)
    share_x, share_y = picture_share(frame)
    white = (fit_picture(frame, 640) > 200).all(axis=2)
    assert white.any(axis=0).mean() == pytest.approx(share_x, abs=0.01)
    assert white.any(axis=1).mean() == pytest.approx(share_y, abs=0.01)
    assert share_x / share_y == pytest.approx((shape[1] / shape[0]) / (4 / 3), abs=0.01)  # not squeezed


def test_the_questions_are_real_turkish():
    texts = [value for name, value in vars(vision_prompts).items() if name.isupper() and isinstance(value, str)]
    assert len(texts) >= 4
    for text in texts:
        assert not set("ÃÄÅ") & set(text)
    assert "görüntü" in " ".join(texts) and "ı" in vision_prompts.SCENE


@pytest.mark.parametrize(("shape", "count"), [((720, 1280), 2), ((480, 640), 1), ((960, 960), 1), ((480, 1920), 3)])
def test_a_wide_picture_is_looked_at_in_parts_without_a_gap(shape, count):
    height, width = shape
    parts = pieces(np.zeros((*shape, 3), np.uint8))
    assert len(parts) == count
    assert parts[0][1] == 0 and parts[-1][1] + parts[-1][2] == pytest.approx(1)
    for frame, _left, part in parts:
        assert frame.shape[1] == pytest.approx(part * width) and frame.shape[1] <= height * 4 / 3 + 1
    for (_f, left, part), (_g, following, _p) in zip(parts, parts[1:]):
        assert following <= left + part
