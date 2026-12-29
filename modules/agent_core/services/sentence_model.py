"""Turns a sentence into numbers: two sentences that mean the same end up close to each other.

The model is multilingual-e5-small (Turkish included), `scripts/setup/install_sentence_model.py` fetches it. Its words are
split by sentencepiece: the same split from `tokenizer.json` needs 358 MB of memory instead of 45.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence

logger = logging.getLogger("agent.sentence_model")

_PREFIXES = ("query:", "passage:")
_LONGEST = 510  # what the model can read at once, without the start and the end sign

Split = Callable[[str], List[int]]


def _splitter(path: Path) -> Split:
    import sentencepiece

    pieces = sentencepiece.SentencePieceProcessor(model_file=str(path))
    # The model counts one further than sentencepiece; 0 starts a sentence, 2 ends it, 3 is "never seen".
    return lambda text: [0, *(piece + 1 if piece else 3 for piece in pieces.encode(text)[:_LONGEST]), 2]


def bare(text: str) -> str:
    """The sentence without the "query:" or "passage:" in front of it."""
    words = str(text or "").strip()
    while words.lower().startswith(_PREFIXES):
        words = words.split(":", 1)[1].strip()
    return words


class SentenceModel:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self.file = self.folder / "model.onnx"
        self._session: Any = None
        self._inputs: frozenset[str] = frozenset()
        self._split: Optional[Split] = None

    @property
    def name(self) -> str:
        """Which model this is. Vectors of two different ones cannot be compared."""
        size = self.file.stat().st_size if self.file.is_file() else 0
        return f"{self.folder.name}:{size}"

    @property
    def is_there(self) -> bool:
        return self.file.is_file()

    def load(self) -> bool:
        try:
            self._split = _splitter(self.folder / "sentencepiece.bpe.model")
            self._session = self._open()
        except Exception as exc:
            logger.warning("the sentence model %s cannot be used: %s", self.folder, exc)
            return False
        self._inputs = frozenset(str(entry.name) for entry in self._session.get_inputs())
        return True

    def _open(self) -> Any:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        return onnxruntime.InferenceSession(str(self.file), sess_options=options, providers=["CPUExecutionProvider"])

    def question(self, text: str) -> Any:
        return self._vector("query", text)

    def statement(self, text: str) -> Any:
        return self._vector("passage", text)

    def statements(self, texts: Sequence[str]) -> Any:
        """One by one: in a batch the small model rounds differently, and the same sentence gets other numbers."""
        import numpy as np

        return np.stack([self.statement(text) for text in texts])

    def _vector(self, prefix: str, text: str) -> Any:
        words = bare(text)
        if not words or self._session is None or self._split is None:
            return None
        import numpy as np

        ids = np.asarray([self._split(f"{prefix}: {words}")], dtype="int64")
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
        hidden = self._session.run(None, {name: value for name, value in feed.items() if name in self._inputs})[0]
        mean = np.asarray(hidden, dtype="float32")[0].mean(axis=0)
        return mean / max(1e-9, float(np.linalg.norm(mean)))


__all__ = ["SentenceModel", "bare"]
