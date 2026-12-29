"""The meaning side of the memories: a vector beside every row, and the rows closest to a question.

What the robot knows, its talks and the stories of a character each have one table with the columns ``id``,
``embedding`` and ``embed_state`` (1 = has a vector).
"""
from __future__ import annotations

import heapq
import logging
import sqlite3
import threading
from typing import Any, Callable, Collection, Dict, List, Optional, Sequence, Tuple
import zlib

logger = logging.getLogger("cognitive_memory.vectors")

EmbedFn = Callable[[str], Any]

# Two sentences with nothing in common still reach 0.72 with an e5 model, the same one said differently about 0.90.
_NOTHING_IN_COMMON = 0.72
_SAME_MEANING = 0.90


def _closeness(cosine: float) -> float:
    return max(0.0, min(1.0, (cosine - _NOTHING_IN_COMMON) / (_SAME_MEANING - _NOTHING_IN_COMMON)))


class Vectors:
    """``text_of`` gives the words of a row that count; ``layout`` rises when it starts to give others."""

    def __init__(
        self, con: sqlite3.Connection, lock: Any, table: str, text_of: Callable[[sqlite3.Row], str], layout: int = 1
    ) -> None:
        self._con, self._lock, self._table, self._text_of, self._layout = con, lock, table, text_of, layout
        self.embed: Optional[EmbedFn] = None
        self._filling: Optional[threading.Thread] = None

    def of(self, text: str) -> Tuple[Optional[bytes], int]:
        """The vector of something to keep, and its ``embed_state``."""
        if self.embed is None:
            return None, 0
        try:
            vector = self.embed(f"passage: {text}")
            if vector is not None:
                import numpy as np

                return np.asarray(vector, dtype="float32").tobytes(), 1
        except Exception as exc:
            logger.debug("no vector for a row of %s: %s", self._table, exc)
        return None, 0

    def close_to(self, question: str, where: str = "1=1", params: Sequence[Any] = ()) -> Dict[Any, float]:
        """id -> 0..1 for every row that has a vector, however old it is."""
        if self.embed is None or not str(question or "").strip():
            return {}
        try:
            import numpy as np

            asked = np.asarray(self.embed(f"query: {question}"), dtype="float32")
            with self._lock:
                rows = self._con.execute(
                    f"SELECT id, embedding FROM {self._table} WHERE embedding IS NOT NULL AND {where}", tuple(params)
                ).fetchall()
            rows = [row for row in rows if len(row["embedding"]) == asked.nbytes]
            if not rows:
                return {}
            kept = np.frombuffer(b"".join(row["embedding"] for row in rows), dtype="float32").reshape(len(rows), -1)
            lengths = np.linalg.norm(kept, axis=1) * float(np.linalg.norm(asked))
            cosines = (kept @ asked) / np.maximum(lengths, 1e-9)
            return {row["id"]: _closeness(float(cosine)) for row, cosine in zip(rows, cosines)}
        except Exception as exc:
            logger.debug("search by meaning in %s failed: %s", self._table, exc)
            return {}

    def closest(self, near: Dict[Any, float], most: int, without: Collection[Any] = ()) -> List[sqlite3.Row]:
        """The rows of the best answers of ``close_to`` that are not known yet."""
        best = [key for key in heapq.nlargest(most, near, key=near.__getitem__) if key not in without]
        marks = ",".join("?" * len(best))
        with self._lock:
            return self._con.execute(f"SELECT * FROM {self._table} WHERE id IN ({marks})", best).fetchall()

    def fill(self, most: int = 32) -> int:
        """Work out vectors that are missing."""
        if self.embed is None:
            return 0
        with self._lock:
            rows = self._con.execute(
                f"SELECT * FROM {self._table} WHERE embed_state = 0 ORDER BY rowid DESC LIMIT ?", (max(1, int(most)),)
            ).fetchall()
        found = [(vector, row["id"]) for row in rows for vector, ok in [self.of(self._text_of(row))] if ok]
        if found:
            with self._lock:
                self._con.executemany(f"UPDATE {self._table} SET embedding = ?, embed_state = 1 WHERE id = ?", found)
                self._con.commit()
        return len(found)

    def made_by(self, model: str) -> None:
        """Vectors of another model say nothing to this one: forget them, and work out the missing ones beside."""
        mark = zlib.crc32(f"{model}|{self._layout}".encode("utf-8")) & 0x7FFFFFFF
        with self._lock:
            if self._con.execute("PRAGMA user_version").fetchone()[0] != mark:
                self._con.execute(f"UPDATE {self._table} SET embedding = NULL, embed_state = 0")
                self._con.execute(f"PRAGMA user_version = {mark}")
                self._con.commit()
        self.fill_beside()

    def fill_beside(self) -> None:
        """Work out all missing vectors without keeping anybody waiting; until then the words are searched."""
        with self._lock:
            missing = self._con.execute(f"SELECT 1 FROM {self._table} WHERE embed_state = 0 LIMIT 1").fetchone()
            if self.embed is None or not missing or (self._filling and self._filling.is_alive()):
                return
            self._filling = threading.Thread(target=self._fill_all, name=f"vectors:{self._table}", daemon=False)
            self._filling.start()

    def _fill_all(self) -> None:
        """Ends with the program: a thread cut off inside the model would bring the whole process down."""
        done = 0
        try:
            while threading.main_thread().is_alive() and (count := self.fill(4)):
                done += count
        except sqlite3.Error as exc:  # the memory was closed meanwhile; the rest follows at the next start
            logger.debug("vectors of %s are not complete: %s", self._table, exc)
        if done:
            logger.info("%d memories of %s can now be found by meaning", done, self._table)


__all__ = ["EmbedFn", "Vectors"]
