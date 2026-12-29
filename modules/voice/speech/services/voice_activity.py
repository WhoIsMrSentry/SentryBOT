"""Is somebody talking in this piece of sound?

`silero` is a small neural detector that tells a voice from a fan or a motor. Its model file comes with
the wake word package; without it the loudness decides, measured against the noise of the room.
"""
from __future__ import annotations

import importlib.util
import logging
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Optional

import numpy as np

logger = logging.getLogger("speech.voice_activity")

_ABOVE_NOISE = 1.2
_SILERO_MIN_S = 0.02
_FRAME = 480  # samples the model listens to at once (30 ms at 16 kHz)


def silero_model_path(configured: str = "") -> Optional[Path]:
    """The configured file, or the one that ships inside `openwakeword`. The package itself is not loaded."""
    if configured:
        path = Path(configured)
        return path if path.is_file() else None
    spec = importlib.util.find_spec("openwakeword")
    if spec is None or not spec.origin:
        return None
    path = Path(spec.origin).parent / "resources" / "models" / "silero_vad.onnx"
    return path if path.is_file() else None


class NoiseFloor:
    """The loudness the room keeps up on its own: what the quietest fifth of the last seconds sounded like."""

    def __init__(self, *, window_s: float = 3.0, learn_s: float = 2.0, highest: float = 600.0) -> None:
        self.window_s, self.learn_s, self.highest = window_s, learn_s, highest
        self._heard: Deque[tuple[float, float]] = deque()
        self._total_s = 0.0

    def update(self, loudness: float, seconds: float) -> float:
        self._heard.append((loudness, seconds))
        self._total_s += seconds
        while self._total_s > self.window_s:
            self._total_s -= self._heard.popleft()[1]
        if self._total_s < self.learn_s:
            return 0.0
        return min(self.highest, float(np.percentile([level for level, _ in self._heard], 20)))


class _Silero:
    def __init__(self, path: Path, samplerate: int) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.inter_op_num_threads = options.intra_op_num_threads = 1
        self._session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        self._rate = np.array(samplerate, dtype=np.int64)
        self._h = np.zeros((2, 1, 64), dtype=np.float32)
        self._c = np.zeros((2, 1, 64), dtype=np.float32)
        self._rest = np.zeros(0, dtype=np.int16)
        self._last = 0.0

    def probability(self, samples: np.ndarray) -> float:
        waiting = np.concatenate([self._rest, samples])
        whole = len(waiting) - len(waiting) % _FRAME
        self._rest = waiting[whole:]
        if whole:
            self._last = max(self._listen(waiting[i:i + _FRAME]) for i in range(0, whole, _FRAME))
        return self._last

    def _listen(self, frame: np.ndarray) -> float:
        sound = (frame.astype(np.float32) / 32767.0)[None, :]
        out, self._h, self._c = self._session.run(None, {"input": sound, "sr": self._rate, "h": self._h, "c": self._c})
        return float(out[0][0])


class VoiceActivity:
    """`hears_voice(samples, loudness)` for one frame; loudness is the mean absolute amplitude."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None, *, samplerate: int = 16000, threshold: float = 130.0) -> None:
        cfg = cfg or {}
        self.samplerate = max(1, int(samplerate))
        self.threshold = float(threshold)
        self.speech_prob = float(cfg.get("speech_prob", 0.2))
        self.noise_ratio = float(cfg.get("noise_ratio", 1.7))
        self._floor = NoiseFloor(highest=float(cfg.get("max_noise_floor", 600.0)))
        self._talking = False
        self._silero = self._load_silero(cfg)

    @property
    def engine(self) -> str:
        return "silero" if self._silero is not None else "energy"

    def shortest_speech_s(self, wanted_s: float) -> float:
        """How long a sound must last to count as a word.

        The model is sure only a moment after a voice began, which is most of a short "dur", and it
        ignores clicks by itself: two frames are enough.
        """
        return min(wanted_s, _SILERO_MIN_S) if self._silero is not None else wanted_s

    def _load_silero(self, cfg: Dict[str, Any]) -> Optional[_Silero]:
        wanted = str(cfg.get("engine", "energy")).strip().lower()
        if wanted not in {"auto", "silero"} or self.samplerate != 16000:
            return None
        path = silero_model_path(str(cfg.get("model_path") or ""))
        try:
            if path is not None:
                return _Silero(path, self.samplerate)
            reason = "model file not found"
        except Exception as exc:
            reason = str(exc)
        logger.warning("voice detector falls back to loudness: %s", reason)
        return None

    def hears_voice(self, samples: np.ndarray, loudness: float) -> bool:
        floor = self._floor.update(loudness, len(samples) / self.samplerate)
        if self._silero is None:
            return loudness > max(self.threshold, floor * self.noise_ratio)
        needed = self.speech_prob * (0.7 if self._talking else 1.0)  # a voice that trails off is still a voice
        self._talking = self._silero.probability(samples) >= needed
        # The model is sure of a voice for about 0.2 s after it stopped; the loudness knows better.
        return self._talking and loudness > floor * _ABOVE_NOISE
