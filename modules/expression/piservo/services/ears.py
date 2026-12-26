from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass
class EarPose:
    left: float
    right: float


EMOTION_POSES: Dict[str, EarPose] = {
    # 90: up, <90 down-forward, >90 back
    "neutral": EarPose(90, 90),
    "joy": EarPose(70, 70),
    "fear": EarPose(110, 110),
    "anger": EarPose(80, 100),
    "sadness": EarPose(100, 100),
    "surprise": EarPose(60, 60),
    "curiosity": EarPose(75, 85),
}


def pose_for_emotion(name: str) -> EarPose:
    """Resolve an arbitrary emotion label to an ear pose.

    Accepts canonical autonomy moods or any alias (happy/sleepy/angry) by
    routing through the shared emotion vocabulary, then falling back to a
    direct table lookup and finally to the neutral pose.
    """
    key = str(name or "").strip().lower()
    if key in EMOTION_POSES:
        return EMOTION_POSES[key]
    try:
        from modules.common.emotion_vocab import get_vocab  # lazy optional dep

        ears_key = get_vocab().render(key).ears
        if ears_key in EMOTION_POSES:
            return EMOTION_POSES[ears_key]
    except Exception:
        pass
    return EMOTION_POSES["neutral"]


# Semantic gestures that are simply an emotion held by the ears.
GESTURE_EMOTIONS: Dict[str, str] = {
    "attend": "curiosity",
    "happy": "joy",
    "alert": "surprise",
    "sleep": "tired",
}


def gesture_wakeword() -> Tuple[float, float]:
    # quick raise both then relax
    return (60, 60)


def gesture_sound() -> Tuple[float, float]:
    # tilt to one side inquisitively
    return (80, 100)
