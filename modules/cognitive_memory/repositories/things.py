"""Things lying around: what was seen last, where, and in which direction.

One row per thing and the same for every persona: a key does not move when the character changes.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Sequence

from ..services.text_utils import same_thing, shared_words, tr_lower
from .base import BaseSqliteRepo


class ThingsRepo(BaseSqliteRepo):
    table_name = "things"
    ts_field = "seen_at"

    def saw(
        self,
        name: str,
        *,
        place: str = "",
        near: Sequence[str] = (),
        pan: Optional[float] = None,
        tilt: Optional[float] = None,
        seen_at: Optional[float] = None,
    ) -> None:
        """Write down where a thing is; an older picture never replaces a newer one."""
        name = " ".join(tr_lower(name).split())
        if not name:
            return
        seen_at = time.time() if seen_at is None else float(seen_at)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO things (name, place, near_json, pan, tilt, first_seen, seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    place = excluded.place, near_json = excluded.near_json, pan = excluded.pan,
                    tilt = excluded.tilt, seen_at = excluded.seen_at, times = times + 1
                WHERE excluded.seen_at >= things.seen_at
                """,
                (name, place, json.dumps(list(near), ensure_ascii=False), pan, tilt, seen_at, seen_at),
            )

    def find(self, name: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Everything this name can mean: the best fitting words first, then the newest."""
        found = [thing for thing in self.recent(500) if same_thing(name, thing["name"])]
        found.sort(key=lambda thing: -shared_words(name, thing["name"]))  # stable: the newest stays in front
        return found[: max(1, int(limit))]

    def recent(self, limit: int = 30) -> List[Dict[str, Any]]:
        rows = super().recent(limit)
        for row in rows:
            row["near"] = json.loads(row.pop("near_json") or "[]")
        return rows


__all__ = ["ThingsRepo"]
