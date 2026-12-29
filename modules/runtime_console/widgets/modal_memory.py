from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Static

from ..story import sentences
from ..tui.windows import Window


def _format_ts(raw_ts: Any) -> str:
    if raw_ts is None or raw_ts == "":
        return "zamanı bilinmiyor"
    try:
        val = float(raw_ts)
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(val))
    except (TypeError, ValueError, OSError):
        return str(raw_ts)[:19]


def _word(value: Any) -> str:
    """The Turkish word for a mood or a kind that the program writes down in English."""
    return str(sentences()["words"].get(str(value).lower(), value))


def _figure(value: Any) -> str:
    return f"{float(value):.0f}" if value is not None else "veri yok"


class MemoryExplorerModal(Window):
    """What the robot wrote down about people and the world, read from its files; it need not run for this."""

    def __init__(self, root: Path, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.root = root
        self.db_path = root / "data" / "social.sqlite3"
        self.world_db_path = root / "data" / "world_memory.sqlite3"
        self.active_tab = "social"

    def compose(self) -> ComposeResult:
        with Vertical(id="memory_dialog", classes="window"):
            yield Static("[b]Hafıza[/b]  [dim]Esc: kapat[/]")

            with Horizontal(classes="row"):
                yield Button("Kişiler", id="memory_tab_social", classes="on")
                yield Button("Dünya", id="memory_tab_world")

                yield Input(placeholder="Ara, Enter", id="memory_query_input")

            with VerticalScroll(id="memory_scroll"):
                yield Static(id="memory_content")

    def on_mount(self) -> None:
        self.load_memory_records()

    def _apply_memory_content(self, rendered: Text | str) -> None:
        try:
            self.query_one("#memory_content", Static).update(rendered)
        except Exception:
            pass

    def _build_social_renderable(self, query: str = "") -> Text | str:
        if not self.db_path.exists():
            return (
                "Henüz hafıza dosyası yok. Robot ilk kez çalışınca oluşur."
            )

        try:
            conn = sqlite3.connect(str(self.db_path), timeout=2.0)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            rich_text = Text()
            rich_text.append(
                f"{self.db_path.name}, {self.db_path.stat().st_size / 1024:.0f} KB\n\n",
                style="dim",
            )

            # 1. Sightings (schema: person_id, ts, source, mood, distance_m joined with persons)
            try:
                if query:
                    like = f"%{query}%"
                    cursor.execute(
                        """
                        SELECT COALESCE(NULLIF(p.display_name, ''), p.canonical_name, s.person_id) AS person_name,
                               s.person_id, s.ts, s.source, s.mood, s.distance_m
                        FROM sightings s
                        LEFT JOIN persons p ON s.person_id = p.id
                        WHERE s.person_id LIKE ?
                           OR COALESCE(p.canonical_name, '') LIKE ?
                           OR COALESCE(p.display_name, '') LIKE ?
                           OR s.mood LIKE ?
                           OR s.source LIKE ?
                        ORDER BY s.ts DESC, s.id DESC LIMIT 10
                        """,
                        (like, like, like, like, like),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT COALESCE(NULLIF(p.display_name, ''), p.canonical_name, s.person_id) AS person_name,
                               s.person_id, s.ts, s.source, s.mood, s.distance_m
                        FROM sightings s
                        LEFT JOIN persons p ON s.person_id = p.id
                        ORDER BY s.ts DESC, s.id DESC LIMIT 8
                        """
                    )
                sightings = cursor.fetchall()
                rich_text.append("Son görülen kişiler\n", style="bold")
                if sightings:
                    for row in sightings:
                        ts = _format_ts(row["ts"])
                        name = row["person_name"] or row["person_id"] or "tanınmayan"
                        src = row["source"] or "camera"
                        mood = row["mood"] or "neutral"
                        dist_raw = row["distance_m"]
                        dist_txt = f", {float(dist_raw):.2f}".replace(".", ",") + " m" if dist_raw is not None else ""
                        rich_text.append(f"• [{ts}] ", style="dim")
                        rich_text.append(f"{str(name):<16} ", style="bold")
                        rich_text.append(f"{_word(mood)}{dist_txt}").append(f"  {src}\n", style="dim")
                else:
                    rich_text.append("• Kayıt yok.\n", style="dim")
            except Exception as e:
                rich_text.append(f"Okunamadı: {e}\n", style="dim")

            rich_text.append("\n")

            # 2. Owner Sessions (schema: id, start_ts, end_ts, source, authority_level, notes)
            try:
                if query:
                    like = f"%{query}%"
                    cursor.execute(
                        """
                        SELECT id, start_ts, end_ts, source, authority_level, notes
                        FROM owner_sessions
                        WHERE source LIKE ? OR notes LIKE ?
                        ORDER BY start_ts DESC, id DESC LIMIT 5
                        """,
                        (like, like),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT id, start_ts, end_ts, source, authority_level, notes
                        FROM owner_sessions
                        ORDER BY start_ts DESC, id DESC LIMIT 5
                        """
                    )
                sessions = cursor.fetchall()
                rich_text.append("Sahibiyle oturumlar\n", style="bold")
                if sessions:
                    for row in sessions:
                        s_id = row["id"]
                        start = _format_ts(row["start_ts"])
                        src = row["source"] or "local"
                        auth = int(row["authority_level"] or 0)
                        is_active = row["end_ts"] is None
                        act = "sürüyor" if is_active else "bitti"
                        rich_text.append(f"• [{start}] ", style="dim")
                        rich_text.append(
                            f"Oturum {s_id} ({src}, yetki {auth}): ",
                            style="bold" if is_active else "",
                        )
                        rich_text.append(f"{act}\n", style="bold" if is_active else "dim")
                else:
                    rich_text.append("• Kayıt yok.\n", style="dim")
            except Exception as e:
                rich_text.append(f"Okunamadı: {e}\n", style="dim")

            rich_text.append("\n")

            # 3. Mood Snapshots (schema: ts, happiness, energy, curiosity, fear, dominant)
            try:
                if query:
                    cursor.execute(
                        """
                        SELECT ts, happiness, energy, curiosity, fear, dominant
                        FROM mood_snapshots
                        WHERE dominant LIKE ?
                        ORDER BY ts DESC LIMIT 6
                        """,
                        (f"%{query}%",),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT ts, happiness, energy, curiosity, fear, dominant
                        FROM mood_snapshots
                        ORDER BY ts DESC LIMIT 6
                        """
                    )
                moods = cursor.fetchall()
                rich_text.append("Ruh hâli\n", style="bold")
                if moods:
                    for row in moods:
                        ts = _format_ts(row["ts"])
                        dom = _word(row["dominant"] or "neutral")
                        names = (("mutluluk", "happiness"), ("enerji", "energy"), ("merak", "curiosity"), ("korku", "fear"))
                        rich_text.append(f"• [{ts}] ", style="dim")
                        rich_text.append(f"{dom:<12} ", style="bold")
                        rich_text.append(", ".join(f"{name} {_figure(row[column])}" for name, column in names) + "\n")
                else:
                    rich_text.append("• Kayıt yok.\n", style="dim")
            except Exception as e:
                rich_text.append(f"Okunamadı: {e}\n", style="dim")

            conn.close()
            return rich_text
        except Exception as exc:
            return f"Hafıza okunamadı: {exc}"

    def _resolve_world_db_path(self) -> Optional[Path]:
        if self.world_db_path.exists():
            return self.world_db_path
        if self.db_path.exists():
            return self.db_path
        return None

    def _build_world_memory_renderable(self, query: str = "") -> Text | str:
        db_target = self._resolve_world_db_path()
        if db_target is None:
            return (
                "Henüz hafıza dosyası yok. Robot bir şey öğrenince oluşur."
            )

        try:
            conn = sqlite3.connect(str(db_target), timeout=2.0)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            rich_text = Text()
            rich_text.append(
                f"{db_target.name}, {db_target.stat().st_size / 1024:.0f} KB\n\n",
                style="dim",
            )

            try:
                if query:
                    like = f"%{query}%"
                    cursor.execute(
                        """
                        SELECT id, kind, name, summary, source, confidence, salience,
                               observation_count, last_seen, location
                        FROM world_memories
                        WHERE name LIKE ? OR summary LIKE ? OR kind LIKE ? OR location LIKE ?
                        ORDER BY last_seen DESC LIMIT 12
                        """,
                        (like, like, like, like),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT id, kind, name, summary, source, confidence, salience,
                               observation_count, last_seen, location
                        FROM world_memories
                        ORDER BY last_seen DESC LIMIT 10
                        """
                    )
                memories = cursor.fetchall()
                rich_text.append("Bildikleri\n", style="bold")
                if memories:
                    for row in memories:
                        ts = _format_ts(row["last_seen"])
                        kind = _word(row["kind"] or "fact")
                        name = str(row["name"] or row["id"] or "adsız")
                        summary = str(row["summary"] or "").strip()
                        conf = float(row["confidence"] or 0.0)
                        obs_cnt = int(row["observation_count"] or 1)
                        loc = str(row["location"] or "").strip()
                        loc_suffix = f" ({loc})" if loc else ""
                        rich_text.append(f"• [{ts}] ", style="dim")
                        rich_text.append(f"{name}{loc_suffix} ", style="bold")
                        rich_text.append(f"{kind}, %{conf * 100:.0f} emin, {obs_cnt} kez\n")
                        if summary:
                            rich_text.append(f"  {summary[:110]}\n", style="dim")
                else:
                    rich_text.append("• Kayıt yok.\n", style="dim")
            except Exception as e:
                rich_text.append(f"Okunamadı: {e}\n", style="dim")

            rich_text.append("\n")

            try:
                if query:
                    like = f"%{query}%"
                    cursor.execute(
                        """
                        SELECT wo.ts, wo.memory_id, wo.source, wo.text
                        FROM world_observations wo
                        LEFT JOIN world_memories wm ON wo.memory_id = wm.id
                        WHERE wo.text LIKE ?
                           OR wo.memory_id LIKE ?
                           OR wo.source LIKE ?
                           OR COALESCE(wm.name, '') LIKE ?
                           OR COALESCE(wm.summary, '') LIKE ?
                        ORDER BY wo.ts DESC LIMIT 8
                        """,
                        (like, like, like, like, like),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT ts, memory_id, source, text
                        FROM world_observations
                        ORDER BY ts DESC LIMIT 6
                        """
                    )
                observations = cursor.fetchall()
                rich_text.append("Son gözlemleri\n", style="bold")
                if observations:
                    for row in observations:
                        ts = _format_ts(row["ts"])
                        src = str(row["source"] or "sensor")
                        text = str(row["text"] or "").strip()
                        rich_text.append(f"• [{ts}] ", style="dim")
                        rich_text.append(f"[{src}] ", style="bold")
                        rich_text.append(f"{text[:110]}\n")
                else:
                    rich_text.append("• Kayıt yok.\n", style="dim")
            except Exception as e:
                rich_text.append(f"Okunamadı: {e}\n", style="dim")

            conn.close()
            return rich_text
        except Exception as exc:
            return f"Hafıza okunamadı: {exc}"

    def _build_memory_renderable(self, query: str = "", tab: Optional[str] = None) -> Text | str:
        target_tab = (tab or self.active_tab).strip().lower()
        if target_tab == "world":
            return self._build_world_memory_renderable(query=query)
        return self._build_social_renderable(query=query)

    @work(thread=True, exclusive=True)
    def _load_memory_worker(self, query: str = "", tab: str = "social") -> None:
        rendered = self._build_memory_renderable(query=query, tab=tab)
        self.app.call_from_thread(self._apply_memory_content, rendered)

    def load_memory_records(self, query: str = "", tab: Optional[str] = None) -> None:
        if tab is not None:
            self.active_tab = tab
        if self.is_mounted:
            try:
                _ = self.app
                self._load_memory_worker(query=query, tab=self.active_tab)
                return
            except Exception:
                pass
        rendered = self._build_memory_renderable(query=query, tab=self.active_tab)
        self._apply_memory_content(rendered)

    def _switch_tab(self, tab: str) -> None:
        for name in ("social", "world"):
            self.query_one(f"#memory_tab_{name}", Button).set_class(name == tab, "on")
        self.load_memory_records(query=self.query_one("#memory_query_input", Input).value.strip(), tab=tab)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self._switch_tab((event.button.id or "").removeprefix("memory_tab_"))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.load_memory_records(query=event.value.strip())
