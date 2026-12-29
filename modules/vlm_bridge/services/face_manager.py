"""Finds faces (YuNet) and knows whose they are (SFace).

Everybody has several samples, taken while they turned the head a little, so that a glance from the side still fits.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import numpy as np

from .cascade_loader import load_frontal_face_cascade
from .yunet_detector import get_sface_recognizer, get_yunet_detector

try:
    import cv2
except ImportError:
    cv2 = None  # type: ignore

logger = logging.getLogger("vlm_bridge.face_manager")

UNKNOWN = "Unknown"
_SIZE = 128  # numbers in one SFace sample
_SAME_PICTURE = 0.97  # two samples this alike teach nothing new
_AS_BIG = 0.5  # a second face at least this large could be the one that is meant

DEFAULTS: Dict[str, Any] = {
    "min_likeness": 0.4,
    "same_face": 0.55,
    "min_face_score": 0.7,
    "detect_width": 640,
    "max_samples": 12,
}


class FaceManager:
    """The faces the robot has been introduced to, kept in the social database or in a JSON file."""

    def __init__(
        self,
        data_dir: str = "data",
        filename: str = "faces.json",
        cfg: Optional[Dict[str, Any]] = None,
        social_db: Optional[object] = None,
    ) -> None:
        root = Path(__file__).resolve().parents[3]
        self.data_dir = str(root / data_dir)  # an absolute data_dir wins
        self.faces_file = os.path.join(self.data_dir, filename)
        self.cfg = {**DEFAULTS, **(cfg or {})}
        os.makedirs(self.data_dir, exist_ok=True)
        self._social_db: Any = _open_social_db(self.data_dir) if social_db is None else (social_db or None)
        self._lock = threading.RLock()
        self._known_embeddings: Dict[str, np.ndarray] = {}  # name -> one row per sample
        self._yunet = get_yunet_detector()
        self._sface = get_sface_recognizer()
        self._cascade = load_frontal_face_cascade(logger)
        self.load_faces()

    @property
    def known_face_names(self) -> List[str]:
        with self._lock:
            return sorted(self._known_embeddings)

    # -- finding -------------------------------------------------------------------------
    def find_faces(self, image: Any, closely: bool = True) -> List[Dict[str, Any]]:
        """``bbox``, ``confidence`` and ``raw_face`` of every face, the largest first.

        ``closely`` looks at the full picture; without it a smaller copy is much faster and only misses far faces.
        """
        if image is None or not getattr(image, "size", 0):
            return []
        if getattr(self._yunet, "is_available", False):
            width = 0 if closely else int(self.cfg["detect_width"])
            faces = [f for f in self._yunet.detect(image, max_width=width) if f["confidence"] >= self.cfg["min_face_score"]]
        else:
            faces = self._find_with_haar(image)
        return sorted(faces, key=_size_of, reverse=True)

    def _find_with_haar(self, image: Any) -> List[Dict[str, Any]]:
        """Without the YuNet model a face is still seen, only not recognised."""
        if cv2 is None or self._cascade is None or self._cascade.empty():
            return []
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        found = self._cascade.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.12, minNeighbors=5, minSize=(56, 56))
        return [
            {"bbox": [int(x), int(y), int(x + w), int(y + h)], "confidence": 0.7, "raw_face": None}
            for x, y, w, h in found
        ]

    # -- recognising ---------------------------------------------------------------------
    def identify_face_with_score(self, image: Any, raw_face: Any = None) -> Tuple[str, float]:
        """Name and certainty (0.5-1) of a face; "Unknown" for a stranger. Without ``raw_face`` the largest face."""
        with self._lock:
            known = dict(self._known_embeddings)
        if not known:
            return UNKNOWN, 0.0
        if raw_face is None:
            faces = self.find_faces(image)
            raw_face = faces[0]["raw_face"] if faces else None
        sample = self._sample(image, raw_face)
        if sample is None:
            return UNKNOWN, 0.0
        name, likeness = max(((name, _likeness(rows, sample)) for name, rows in known.items()), key=lambda hit: hit[1])
        limit = float(self.cfg["min_likeness"])
        if likeness < limit:
            return UNKNOWN, round(max(0.0, likeness), 3)
        return name, round(min(1.0, 0.5 + 0.5 * (likeness - limit) / (1.0 - limit)), 3)

    def _sample(self, image: Any, raw_face: Any) -> Optional[np.ndarray]:
        if raw_face is None or not getattr(self._sface, "is_available", False):
            return None
        vector = self._sface.extract_feature(image, raw_face)
        return None if vector is None else _rows(vector)

    # -- learning ------------------------------------------------------------------------
    def register_face(self, name: str, image: Any) -> bool:
        """Learn somebody from a single picture."""
        return bool(self.learn(name, [image])["ok"])

    def learn(
        self, name: str, pictures: Iterable[Any], is_owner: Callable[[str], bool] = lambda _name: False
    ) -> Dict[str, Any]:
        """Learn somebody from several pictures; ``reason`` says why it did not work.

        A face has one name, the one that was told last, and a new face under a known name replaces the old one.
        Only the owner's face and the owner's name stay together.
        """
        person = str(name or "").strip()
        if not person or person == UNKNOWN:
            return {"ok": False, "reason": "no_name"}
        person = next((known for known in self.known_face_names if known.lower() == person.lower()), person)
        samples, reason = self._take_samples(person, pictures)
        if samples is None:
            return {"ok": False, "reason": reason}
        with self._lock:
            others = [other for other in self._known_embeddings if other != person and self._is_face_of(other, samples)]
            if any(map(is_owner, others)) and not is_owner(person):
                return {"ok": False, "reason": "face_of_owner"}
            known = self._known_embeddings.get(person)
            if known is not None and _likeness(known, samples) < float(self.cfg["min_likeness"]):
                if is_owner(person):
                    return {"ok": False, "reason": "other_face"}
                known = None
            self._known_embeddings[person] = self._best(known, samples)
            count = len(self._known_embeddings[person])
            for other in others:
                self._take_away(other, samples)
            self._save([person, *others])
        logger.info("Learned the face of %s (%d samples)", person, count)
        return {"ok": True, "samples": count}

    def _is_face_of(self, name: str, samples: np.ndarray) -> bool:
        return _likeness(self._known_embeddings[name], samples) >= float(self.cfg["same_face"])

    def _take_away(self, name: str, samples: np.ndarray) -> None:
        """This face turned out to be somebody else's."""
        rows = [row for row in self._known_embeddings.pop(name) if _likeness(samples, row) < float(self.cfg["same_face"])]
        if rows:
            self._known_embeddings[name] = np.vstack(rows)

    def _the_one_meant(self, person: str, picture: Any) -> Tuple[Optional[np.ndarray], bool]:
        """The face in front, and whether it stays open whose it is: next to somebody known only the other one is new."""
        faces = self.find_faces(picture)
        big = [face for face in faces if _size_of(face) >= _AS_BIG * _size_of(faces[0])]
        samples = [s for face in big if (s := self._sample(picture, face["raw_face"])) is not None]
        if len(big) > 1:
            with self._lock:
                others = [name for name in self._known_embeddings if name != person]
                samples = [s for s in samples if not any(self._is_face_of(name, s) for name in others)]
            if len(samples) != 1:
                return None, True
        return (samples[0] if samples else None), False

    def _take_samples(self, person: str, pictures: Iterable[Any]) -> Tuple[Optional[np.ndarray], str]:
        samples: Optional[np.ndarray] = None
        for picture in pictures:
            sample, unclear = self._the_one_meant(person, picture)
            if unclear:
                return None, "several_faces"
            if sample is None:
                continue
            if samples is None:
                samples = sample
            elif _likeness(samples, sample) >= float(self.cfg["min_likeness"]):  # still the same person
                samples = np.vstack([samples, sample])
        return samples, "" if samples is not None else "no_face"

    def _best(self, known: Optional[np.ndarray], samples: np.ndarray) -> np.ndarray:
        """Samples that differ from each other; the oldest make room."""
        rows = known
        for row in samples:
            if rows is None:
                rows = _rows(row)
            elif _likeness(rows, row) < _SAME_PICTURE:
                rows = np.vstack([rows, _rows(row)])
        assert rows is not None
        return rows[-int(self.cfg["max_samples"]):]

    # -- keeping -------------------------------------------------------------------------
    def load_faces(self) -> None:
        with self._lock:
            self._known_embeddings = self._read_database() or self._read_file()
            logger.info("%d known faces", len(self._known_embeddings))

    def save_faces(self) -> None:
        with self._lock:
            self._save(list(self._known_embeddings))

    def _save(self, names: List[str]) -> None:
        if self._social_db is not None:
            try:
                for name in names:
                    self._write_database(name)
                return
            except Exception as exc:
                logger.error("Faces not written to the database, using %s: %s", self.faces_file, exc)
        self._write_file(names)

    def _read_database(self) -> Dict[str, np.ndarray]:
        if self._social_db is None:
            return {}
        try:
            stored = self._social_db.face_descriptors.list_all_by_kind("sface")
        except Exception as exc:
            logger.warning("Faces not read from the database: %s", exc)
            return {}
        faces: Dict[str, np.ndarray] = {}
        for _person_id, row in reversed(stored):  # the newest comes first
            name = str(row.get("display_name") or row.get("canonical_name") or "").strip()
            rows = _rows(np.frombuffer(bytes(row.get("blob") or b""), dtype=np.float32))
            if name and rows is not None:
                faces[name] = np.vstack([faces[name], rows]) if name in faces else rows
        return faces

    def _write_database(self, name: str) -> None:
        rows = self._known_embeddings.get(name)
        person = self._social_db.persons.upsert(name=name)
        if rows is None:
            self._social_db.face_descriptors.delete_for_person(str(person["id"]), kind="sface")
            return
        self._social_db.face_descriptors.replace_for_person(
            person_id=str(person["id"]), kind="sface", blob=rows.tobytes(), rows=len(rows), cols=_SIZE, score=1.0
        )

    def _file_content(self) -> Dict[str, Any]:
        try:
            content = json.loads(Path(self.faces_file).read_text(encoding="utf-8") or "{}")
        except FileNotFoundError:
            return {}
        except Exception as exc:
            logger.warning("%s cannot be read: %s", self.faces_file, exc)
            return {}
        return content if isinstance(content, dict) else {}

    def _read_file(self) -> Dict[str, np.ndarray]:
        faces: Dict[str, np.ndarray] = {}
        for name, entry in self._file_content().items():
            stored = (entry.get("embeddings") or entry.get("embedding")) if isinstance(entry, dict) else None
            try:
                rows = _rows(np.array(stored, dtype=np.float32)) if stored else None
            except (TypeError, ValueError):
                rows = None
            if rows is None:
                logger.info("The face of %s has to be shown again: it was stored in an older way", name)
            else:
                faces[str(name).strip()] = rows
        return faces

    def _write_file(self, names: List[str]) -> None:
        content = self._file_content()
        for name in names:
            if name not in self._known_embeddings:
                content.pop(name, None)
                continue
            entry = content.get(name) if isinstance(content.get(name), dict) else {}
            entry.pop("embedding", None)
            content[name] = {**entry, "embeddings": self._known_embeddings[name].tolist()}
        waiting = f"{self.faces_file}.tmp.{os.getpid()}"
        try:
            with open(waiting, "w", encoding="utf-8") as file:
                json.dump(content, file, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(waiting, self.faces_file)
        except Exception as exc:
            logger.error("Faces not written to %s: %s", self.faces_file, exc)

    def close(self) -> None:
        """Close the database."""
        close = getattr(self._social_db, "close", None)
        if callable(close):
            close()


def _open_social_db(data_dir: str) -> Any:
    try:
        from modules.cognitive_memory import get_default

        shared = get_default()
        if shared is not None:
            return shared
        from modules.cognitive_memory.services.repositories import SocialDb

        return SocialDb(path=os.path.join(data_dir, "social.sqlite3"))
    except Exception as exc:
        logger.info("No social database, faces are kept in a file: %s", exc)
        return None


def _rows(values: Any) -> Optional[np.ndarray]:
    """One row of length 1 per sample; None when these are no SFace samples."""
    flat = np.asarray(values, dtype=np.float32).reshape(-1)
    if not flat.size or flat.size % _SIZE:
        return None
    rows = flat.reshape(-1, _SIZE)
    return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-9)


def _likeness(rows: np.ndarray, sample: np.ndarray) -> float:
    """-1 to 1: how much the two most similar samples are alike."""
    known, other = _rows(rows), _rows(sample)
    return -1.0 if known is None or other is None else float((known @ other.T).max())


def _size_of(face: Dict[str, Any]) -> int:
    x1, y1, x2, y2 = face["bbox"]
    return int((x2 - x1) * (y2 - y1))


__all__ = ["FaceManager", "UNKNOWN"]
