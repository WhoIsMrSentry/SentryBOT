"""Turkish speech to text on the robot itself, without a network.

A small streaming model (seda-v0.1, about 170 MB of memory, one processor thread) reads along while somebody
talks, so its text is there almost as soon as the sentence ends. It also tells how sure it is; the recognizer
asks the online service when it is not. The files come from `scripts/setup/install_stt_model.py`.
"""
from __future__ import annotations

import importlib.util
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

from modules.common.spoken_numbers import with_digits

logger = logging.getLogger("speech.local_stt")

LANGUAGE = "tr"
_REPO_ROOT = Path(__file__).resolve().parents[4]
_NEEDED = {"tokens": "tokens.txt", "encoder": "encoder.int8.onnx", "decoder": "decoder.onnx", "joiner": "joiner.int8.onnx"}
_PADDING_S = 0.7  # the model reads in pieces of 0.64 s; this much silence pushes the last word out
_NOTHING = -99.0


@dataclass(frozen=True)
class LocalText:
    text: str = ""
    confidence: float = _NOTHING  # mean log probability of its pieces, 0 is certain


@dataclass(frozen=True)
class LocalConfig:
    engine: str = "off"  # auto: used when package and files are there
    model_dir: str = "models/seda-v0.1"
    threads: int = 1
    sure: float = -0.4  # at least this confident: the online service is not asked
    usable: float = -0.9  # at least this confident: good enough when the online service has no text
    head_start_s: float = 0.2  # how long its text is waited for before the online service is asked too
    online_patience_s: float = 1.6  # how long the online service may take when there is a usable text
    online_rest_s: float = 20.0  # after such a timeout the online service is left alone this long
    agrees: float = 0.8  # local and online text this alike (0 to 1): somebody spoke Turkish

    @classmethod
    def read(cls, raw: Any) -> "LocalConfig":
        raw = raw if isinstance(raw, dict) else {}
        known = {name: type(default)(raw[name]) for name, default in vars(cls()).items() if raw.get(name) is not None}
        return cls(**known)

    @property
    def folder(self) -> Path:
        path = Path(self.model_dir)
        return path if path.is_absolute() else _REPO_ROOT / path


def missing_parts(cfg: LocalConfig) -> str:
    """What keeps the model from being used, in words; empty when everything is there."""
    if importlib.util.find_spec("sherpa_onnx") is None:
        return "sherpa-onnx is not installed"
    lost = [name for name in _NEEDED.values() if not (cfg.folder / name).is_file()]
    return f"missing in {cfg.folder}: {', '.join(lost)}" if lost else ""


class LocalReader:
    """Reads one utterance piece by piece on the model's own thread."""

    def __init__(self, model: "LocalModel") -> None:
        self._model = model
        self._stream = model.recognizer.create_stream()

    def feed(self, pcm: bytes, samplerate: int) -> None:
        self._model.thread.submit(self._read, np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0, samplerate)

    def text(self) -> "Future[LocalText]":
        """What was said so far. More sound may follow; it is then read on from here."""
        return self._model.thread.submit(self._finish)

    def _read(self, samples: np.ndarray, samplerate: int) -> None:
        self._stream.accept_waveform(samplerate, samples)
        while self._model.recognizer.is_ready(self._stream):
            self._model.recognizer.decode_stream(self._stream)

    def _finish(self) -> LocalText:
        self._read(np.zeros(int(_PADDING_S * 16000), dtype=np.float32), 16000)
        result = self._model.recognizer.get_result_all(self._stream)
        text = str(result.text or "").strip()
        if not text or not result.ys_probs:
            return LocalText()
        return LocalText(with_digits(text), float(np.mean(result.ys_probs)))


class LocalModel:
    def __init__(self, cfg: LocalConfig) -> None:
        import sherpa_onnx

        options: Dict[str, Any] = {key: str(cfg.folder / name) for key, name in _NEEDED.items()}
        lm, bigram = cfg.folder / "lm" / "rnnlm.int8.onnx", cfg.folder / "lm" / "2gram.fst"
        if lm.is_file() and bigram.is_file():  # scales as published with the model
            options.update(lm=str(lm), lm_scale=0.6, lodr_fst=str(bigram), lodr_scale=-0.5)
        self.recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            num_threads=max(1, cfg.threads), decoding_method="modified_beam_search", max_active_paths=4, **options
        )
        self.thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="local-stt")


class LocalStt:
    """Loads the model in the background, once per process, and hands out readers as soon as it is there."""

    _lock = threading.Lock()
    _loading: Dict[LocalConfig, "Future[LocalModel]"] = {}

    def __init__(self, cfg: LocalConfig, *, language: str) -> None:
        self.cfg = cfg
        self.problem = self._why_not(cfg, language)

    @staticmethod
    def _why_not(cfg: LocalConfig, language: str) -> str:
        if cfg.engine != "auto":
            return "switched off"
        if language.split("-", 1)[0].lower() != LANGUAGE:
            return "it only knows Turkish"
        return missing_parts(cfg)

    def prepare(self) -> None:
        """Start loading; takes seconds, so nobody waits for it."""
        if self.problem:
            logger.info("Local speech recognition not used: %s", self.problem)
            return
        with self._lock:
            if self.cfg in self._loading:
                return
            self._loading[self.cfg] = Future()
        threading.Thread(target=self._load, args=(self._loading[self.cfg],), name="local-stt-load").start()

    def _load(self, done: "Future[LocalModel]") -> None:
        try:
            done.set_result(LocalModel(self.cfg))
            logger.info("Local speech recognition ready (%s)", self.cfg.folder.name)
        except Exception as exc:
            logger.warning("Local speech recognition failed to load: %s", exc)
            done.set_exception(exc)

    def state(self) -> str:
        if self.problem:
            return self.problem
        loading = self._loading.get(self.cfg)
        if loading is None or not loading.done():
            return "loading" if loading else "not started"
        return f"failed: {loading.exception()}" if loading.exception() else "ready"

    def open(self) -> Optional[LocalReader]:
        return LocalReader(self._loading[self.cfg].result()) if self.state() == "ready" else None
