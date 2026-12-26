"""EMA Lightning, a Turkish voice (8.6 M parameters, 48 kHz), on ONNX Runtime. No torch.

Three files do the work: letters -> features and durations, features -> sound frames, frames -> audio. Which
frame belongs to which word is worked out here; that part follows `src/ema.rs` of turkish-neural-tts
(Apache-2.0). The files come from `scripts/setup/install_ema_model.py`.
"""
from __future__ import annotations

import logging
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import numpy as np

from .pcm import PCM
from .tts_piper_model import _pronounced
from .turkish_reading import SYMBOLS, readable

logger = logging.getLogger("speak.ema_model")

SAMPLE_RATE = 48_000
FILES = ("text.onnx", "sound.onnx", "decoder.onnx")
_SAMPLES_PER_FRAME = 1920
_LATENT = 64
_STEPS = 4
_MAX_WORD_FRAMES = 250
_MAX_FRAMES = 3000
_MAX_LETTERS = 180  # about ten seconds, the longest the voice reads in one go
_SENTENCE_PAUSE_S, _CLAUSE_PAUSE_S = 0.25, 0.12
_IDS = {symbol: number for number, symbol in enumerate(SYMBOLS, start=2)}  # 0 = padding, 1 = unknown


class Timeline(NamedTuple):
    word_of_letter: np.ndarray
    first_letter: np.ndarray  # of the word each letter belongs to
    word_of_frame: np.ndarray
    place_in_word: np.ndarray  # 0..1 for every frame


def timeline(text: str, durations: np.ndarray) -> Timeline:
    letters = np.array(list(text))
    starts = np.flatnonzero((letters != " ") & np.r_[True, letters[:-1] == " "])
    starts[:1] = 0  # what stands in front of the first word belongs to it
    lengths = np.diff(np.r_[starts, len(letters)])
    word_of_letter = np.repeat(np.arange(len(starts)), lengths)
    frames = np.rint(np.bincount(word_of_letter, weights=durations)).clip(1, _MAX_WORD_FRAMES).astype(int)
    word_of_frame = np.repeat(np.arange(len(starts)), frames)[:_MAX_FRAMES]
    place = np.concatenate([np.arange(n) / n for n in frames])[:_MAX_FRAMES]
    return Timeline(word_of_letter, np.repeat(starts, lengths), word_of_frame, place.astype(np.float32))


def sound_inputs(line: Timeline, durations: np.ndarray) -> Dict[str, np.ndarray]:
    """Where each letter and each frame stands, and which words a frame may look at (its own and the next to it)."""
    letter_time = np.maximum(durations, 1e-4).astype(np.float32)
    done = np.cumsum(letter_time)
    before_word = (done - letter_time)[line.first_letter]
    total = np.bincount(line.word_of_letter, weights=letter_time)
    length = np.bincount(line.word_of_letter).astype(np.float32)
    offset = np.r_[0, np.cumsum(length)[:-1]]
    in_word = ((done - before_word - 0.5 * letter_time) / np.maximum(total[line.word_of_letter], 1e-8)).clip(0, 1)
    letter_place = offset[line.word_of_letter] + in_word * length[line.word_of_letter]
    frame_place = offset[line.word_of_frame] + line.place_in_word * length[line.word_of_frame]
    near = np.abs(line.word_of_letter[None, :] - line.word_of_frame[:, None]) <= 1
    frames = len(line.word_of_frame)
    inputs = {"cg": letter_place, "fg": frame_place, "allow": near, "fmask": np.ones(frames), "fpos": np.arange(frames)}
    return {name: value.astype(np.float32)[None] for name, value in inputs.items()}


def pieces(text: str, limit: int = _MAX_LETTERS) -> List[Tuple[str, float]]:
    """[(part, seconds of silence after it)], cut at sentence ends, else at commas, else between words."""
    parts: List[Tuple[str, float]] = []
    rest = text.strip()
    while rest:
        cut, pause = len(rest), 0.0
        if cut > limit:
            for pattern, pause in ((r"[.!?](?= )", _SENTENCE_PAUSE_S), (r"[,;:](?= )", _CLAUSE_PAUSE_S), (r"\S(?= )", _CLAUSE_PAUSE_S)):
                ends = [m.end() for m in re.finditer(pattern, rest[: limit + 1])]
                if ends:
                    break
            cut = ends[-1] if ends else limit
        part, rest = rest[:cut].strip(), rest[cut:].strip()
        if any(c.isalpha() for c in part):
            parts.append((part if part.rstrip("\"')")[-1:] in {".", "!", "?"} else part.rstrip(",;:- ") + ".", pause))
    return [*parts[:-1], (parts[-1][0], 0.0)] if parts else []


class EmaModel:
    """The same face as `PersistentPiperModel`, so a voice can be either."""

    def __init__(self, cfg: Any, piper_cfg: Dict[str, Any], resolved: Dict[str, Any],
                 synth_cancel: Optional[threading.Event] = None) -> None:
        import onnxruntime as ort

        folder = Path(str(resolved.get("model_dir") or ""))
        missing = [name for name in FILES if not (folder / name).is_file()]
        if missing:
            raise RuntimeError(f"EMA voice not found: {folder} ({', '.join(missing)})")
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, int(resolved.get("threads") or 3))
        started = time.monotonic()
        self._text, self._sound, self._decoder = (
            ort.InferenceSession(str(folder / name), options, providers=["CPUExecutionProvider"]) for name in FILES
        )
        self.model_load_ms = round((time.monotonic() - started) * 1000.0, 2)
        self.model_path = str(folder)
        self.samplerate = SAMPLE_RATE
        self._gain = float(resolved.get("gain") or 1.0)  # this voice is recorded more quietly than the others
        self._volume = float(cfg.volume)
        self._length_scale = resolved.get("length_scale")
        self._pronunciations = (piper_cfg.get("pronunciations") or {}).get("tr") or {}
        self._synth_cancel = synth_cancel
        self._lock = threading.Lock()
        logger.info("EMA voice loaded in %.0f ms: %s", self.model_load_ms, folder)

    def health(self) -> Dict[str, Any]:
        return {"available": True, "backend": "EmaModel", "model_path": self.model_path,
                "samplerate": self.samplerate, "model_load_ms": self.model_load_ms}

    def _stop_if_cancelled(self) -> None:
        if self._synth_cancel is not None and self._synth_cancel.is_set():
            raise RuntimeError("synthesis cancelled")

    def _piece(self, text: str, length_scale: float) -> np.ndarray:
        ids = np.array([[_IDS.get(c, 1) for c in text]], dtype=np.int64)
        features, durations = self._text.run(["h", "dur"], {"ids": ids, "mask": np.ones(ids.shape, np.float32)})
        durations = durations[0] * length_scale
        line = timeline(text, durations)
        frames = len(line.word_of_frame)
        self._stop_if_cancelled()
        # The same start noise every time: a sentence sounds the same whenever it is said
        noise = np.random.default_rng(0).standard_normal((1, _STEPS, frames, _LATENT), dtype=np.float32)
        (latents,) = self._sound.run(["latents"], {"h": features, "noise": noise, **sound_inputs(line, durations)})
        self._stop_if_cancelled()
        (audio,) = self._decoder.run(["audio"], {"z": latents.transpose(0, 2, 1)})
        return audio.reshape(-1)[: frames * _SAMPLES_PER_FRAME]

    def synthesize(self, text: str, runtime: Optional[Dict[str, Any]] = None) -> PCM:
        said = readable(_pronounced(str(text or "").strip(), self._pronunciations))
        if not said:
            raise ValueError("text is empty")
        length_scale = float((runtime or {}).get("length_scale") or self._length_scale or 1.0)
        volume = self._gain * float((runtime or {}).get("volume") or self._volume)
        audio = []
        with self._lock:
            for part, pause in pieces(said):
                self._stop_if_cancelled()
                audio += [self._piece(part, length_scale), np.zeros(int(pause * SAMPLE_RATE), np.float32)]
        return PCM(data=np.clip(np.concatenate(audio) * volume, -1.0, 1.0).astype(np.float32), samplerate=SAMPLE_RATE, channels=1)
