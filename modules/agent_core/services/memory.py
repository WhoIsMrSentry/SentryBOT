# --- SentryBOT memory/world boundary contract ---
MEMORY_WORLD_COMPATIBILITY = True
MEMORY_WORLD_BOUNDARY_ROLE = 'agent_core_compat_memory'
MEMORY_WORLD_RUNTIME_OWNER = 'modules.cognitive_memory.services.world_memory'
MEMORY_WORLD_BOUNDARY_REASON = 'EpisodicMemory is still imported by AgentOrchestrator and agent_core public exports; keep as compatibility layer while autonomy owns runtime robot memory.'
# --- End SentryBOT memory/world boundary contract ---

import sqlite3
import logging
from datetime import datetime
from typing import Any, Callable, Dict, List
import os

from modules.agent_core.services.worth_recalling import question_of, says_something, subject_words
from modules.common.persona_scope import get_active_persona

logger = logging.getLogger("agent.memory")

_RECENT = 300  # lines that are compared with a question
_LEAST_ALIKE = 0.07  # cosine; below this two texts share only a word that every text has

class EpisodicMemory:
    """
    Long-term memory vector store / SQL DB for SentryBOT.
    Stores events, dialogue, and robot states so the Agent can recall the past.
    """
    def __init__(self, db_path: str = None):
        if db_path is None:
            # Resolve relative to project root (3 levels up from this file)
            base = os.path.dirname(os.path.abspath(__file__))
            project_root = os.path.abspath(os.path.join(base, "..", "..", ".."))
            db_path = os.path.join(project_root, "data", "memory.db")
        if db_path != ":memory:":
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.db_path = db_path
        self._conn = None
        if db_path == ":memory:":
            self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._init_db()

    def _get_conn(self):
        if self._conn:
            return self._conn
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    persona_id TEXT NOT NULL DEFAULT 'sentry',
                    timestamp TEXT,
                    event_type TEXT,
                    content TEXT,
                    importance INTEGER
                )
            ''')
            cols = {str(r[1]) for r in cursor.execute("PRAGMA table_info(episodes)").fetchall()}
            if "persona_id" not in cols:
                cursor.execute("ALTER TABLE episodes ADD COLUMN persona_id TEXT NOT NULL DEFAULT 'sentry'")
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_episodes_persona_ts ON episodes(persona_id, timestamp DESC)"
            )
            conn.commit()
        finally:
            if not self._conn:
                conn.close()

    def __del__(self):
        if self._conn:
            self._conn.close()

    def remember(self, event_type: str, content: str, importance: int = 1):
        """
        Save an event to long-term memory scoped to the active persona.
        event_type: 'dialogue', 'action', 'observation', 'error'
        """
        now = datetime.now().isoformat()
        pid = get_active_persona()
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                'INSERT INTO episodes (persona_id, timestamp, event_type, content, importance) VALUES (?, ?, ?, ?, ?)',
                (pid, now, event_type, content, importance)
            )
            conn.commit()
        finally:
            if not self._conn:
                conn.close()

    def search_memory(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """What was said about the subject of this question, in the active persona's memory.

        Lines with the very words come first, then the most alike of the recent ones. A question without a subject
        ("what do you remember") gets the newest. Answers in which the robot knew nothing are left out.
        """
        rows = self._worth_reading(self._rows(f"%{query}%") + self._rows("%"))
        words = " ".join(subject_words(query))
        out = [
            {"time": ts, "type": kind, "content": text}
            for ts, kind, text, _importance in rows
            if not words or query.casefold() in text.casefold()
        ][:limit]
        if words and len(out) < limit:
            seen = {(x["time"], x["type"], x["content"]) for x in out}
            out.extend(self._semantic_rank(query=words, rows=rows, limit=limit, seen=seen))
        return out[:limit]

    def notes(self) -> List[str]:
        """What somebody asked the robot to keep, and what it understood to be worth keeping."""
        conn = self._get_conn()
        try:
            asked = "SELECT content FROM episodes WHERE persona_id = ? AND event_type = 'fact' ORDER BY id DESC"
            return [str(row[0]) for row in conn.execute(asked, (get_active_persona(),)).fetchall()]
        finally:
            if not self._conn:
                conn.close()

    def erase(self, meant: Callable[[str, bool], bool]) -> int:
        """Delete every line `meant` names; it is told whether the line is a note."""
        conn = self._get_conn()
        try:
            asked = "SELECT id, content, event_type FROM episodes WHERE persona_id = ?"
            rows = conn.execute(asked, (get_active_persona(),)).fetchall()
            gone = [(row[0],) for row in rows if meant(str(row[1] or ""), row[2] == "fact")]
            conn.executemany("DELETE FROM episodes WHERE id = ?", gone)
            conn.commit()
            return len(gone)
        finally:
            if not self._conn:
                conn.close()

    def _rows(self, like: str) -> List[Any]:
        conn = self._get_conn()
        try:
            return conn.execute(
                """
                SELECT timestamp, event_type, content, importance FROM episodes
                WHERE persona_id = ? AND content LIKE ? ORDER BY timestamp DESC, id DESC LIMIT ?
                """,
                (get_active_persona(), like, _RECENT),
            ).fetchall()
        finally:
            if not self._conn:
                conn.close()

    @staticmethod
    def _worth_reading(rows: List[Any]) -> List[Any]:
        """Newest answer to each question."""
        newest: Dict[str, Any] = {}
        for row in rows:
            if says_something(row[2]):
                newest.setdefault(question_of(row[2]), row)
        return sorted(newest.values(), key=lambda row: str(row[0]), reverse=True)

    def _semantic_rank(
        self,
        query: str,
        rows: List[Any],
        limit: int,
        seen: set[tuple[str, str, str]],
    ) -> List[Dict[str, Any]]:
        from .semantic_index import rank as _tfidf_rank

        if not rows or not str(query).strip():
            return []

        # Build candidate docs (most-recent first), skipping already-returned rows.
        candidates: List[tuple[str, str, str, Any]] = []
        for row in rows:
            try:
                ts, ev_type, content, importance = row
            except Exception:
                continue
            key = (str(ts), str(ev_type), str(content))
            if key in seen:
                continue
            candidates.append((str(ts), str(ev_type), str(content), importance))

        if not candidates:
            return []

        docs = [c[2] for c in candidates]
        ranked = _tfidf_rank(query, docs, top_k=len(docs))
        total = max(1, len(candidates))

        scored: List[tuple[float, Dict[str, Any]]] = []
        for doc_idx, similarity in ranked:
            if similarity < _LEAST_ALIKE:
                continue
            ts, ev_type, content, importance = candidates[doc_idx]
            recency = (total - doc_idx) / total  # candidates are recent-first
            try:
                imp = max(0.0, min(1.0, float(importance) / 10.0))
            except Exception:
                imp = 0.0
            score = (0.7 * similarity) + (0.2 * recency) + (0.1 * imp)
            scored.append(
                (
                    score,
                    {
                        "time": ts,
                        "type": ev_type,
                        "content": content,
                        "score": round(score, 4),
                    },
                )
            )

        scored.sort(key=lambda item: item[0], reverse=True)
        return [entry for _, entry in scored[:limit]]
