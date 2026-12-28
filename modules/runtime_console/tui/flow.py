"""The screen Akış: the robot's face and modules, its log as conversations, and the times of the chosen one."""
from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

from rich.table import Table
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Click
from textual.message import Message
from textual.widgets import ListItem, ListView, Static

from .draw import NO_VALUE, Face, bar, chart, comma, looks, seconds, spark
from .look import ROBOT, Inks, color_of, name_of
from .robot import Pulse

Event = Dict[str, Any]
Modules = Mapping[str, Mapping[str, str]]
_DETAIL_LINES = 12
_NEAR_THE_END = 3
_LAST_ANSWERS = 8


def went_wrong(event: Event) -> bool:
    unanswered = bool(event["you"]) and not event["open"] and not event["answer"]
    return bool(event["level"]) or unanswered or any(step["failed"] for step in event["steps"])


def took_part(event: Event) -> Set[str]:
    return {"duyma", "ses", *(step["module"] for step in event["steps"])} if event["you"] else {event["module"]}


def words(event: Event) -> str:
    parts = [event["you"], event["text"], event["answer"], event["detail"], *(step["text"] for step in event["steps"])]
    return " ".join(parts).replace("I", "ı").replace("İ", "i").lower()


def first_sounds(events: Iterable[Event]) -> List[float]:
    """Seconds until the first word of the last answers, the oldest first."""
    return [event["first_s"] for event in events if event["first_s"] is not None][-_LAST_ANSWERS:]


def drawn(event: Event, modules: Modules, inks: Inks, detail: bool) -> Table:
    """One thing that happened is one line, a conversation one block. A long sentence breaks inside its own column."""
    grid = Table.grid(padding=(0, 2, 0, 0), expand=True)
    grid.add_column(width=8)
    grid.add_column(width=7)
    grid.add_column(ratio=1)
    grid.add_column(justify="right", no_wrap=True)
    clock = Text(time.strftime("%H:%M:%S", time.localtime(event["at"])), inks.dim)
    if event["you"]:
        _conversation(grid, clock, event, modules, inks)
    else:
        sign, ink = {"warn": ("⚠ ", inks.warn), "error": ("✖ ", inks.error)}.get(event["level"], ("", inks.ink))
        many = Text(f"{event['count']} kez", inks.dim) if event["count"] > 1 else ""
        module = event["module"]
        grid.add_row(clock, Text(name_of(modules, module), f"bold {color_of(modules, module)}"), Text(sign + event["text"], ink), many)
    if detail and event["detail"]:
        lines = event["detail"].splitlines()
        more = [f"… {len(lines) - _DETAIL_LINES} satır daha"] if len(lines) > _DETAIL_LINES else []
        grid.add_row("", "", Text("\n".join(lines[:_DETAIL_LINES] + more), inks.dim))
    return grid


def _conversation(grid: Table, clock: Text, event: Event, modules: Modules, inks: Inks) -> None:
    grid.add_row(clock, Text("Siz", "bold"), Text(event["you"], f"bold {inks.ink}"))
    for step in event["steps"]:
        took = Text("olmadı", inks.error) if step["failed"] else Text(seconds(step["s"]) or "sürüyor", inks.dim)
        grid.add_row("", Text(name_of(modules, step["module"]), color_of(modules, step["module"])), Text(step["text"], inks.soft), took)
    said = event["answer"] or event["saying"]
    answer = Text(said, inks.ink) if said else Text("Cevap hazırlanıyor", inks.dim) if event["open"] else Text("⚠ Cevap vermedi", inks.warn)
    grid.add_row("", Text("Robot", f"bold {ROBOT}"), answer, Text(seconds(event["first_s"]), inks.dim))


class Plate(Static):
    """The robot's face, drawn again only when its lights or its eyes have changed."""

    def __init__(self) -> None:
        super().__init__(classes="plate")
        self._face, self._last = Face(), None

    def show(self, now: Mapping[str, Any], there: bool, inks: Inks) -> None:
        leds, eyes = (now.get("leds"), now.get("eyes")) if there else (None, None)
        fresh = (leds, eyes, there, inks.panel, (now.get("control") or {}).get("centre") or 0)
        if self._last != fresh:
            self._last = fresh
            self.update(self._face.draw(*fresh), layout=False)


class Row(ListItem):
    def __init__(self, event: Event, look: Any) -> None:
        super().__init__(Static(look), classes="talk" if event["you"] else "")
        self.event = event

    def show(self, event: Event, look: Any) -> None:
        self.event = event
        self.query_one(Static).update(look)


class Flow(Horizontal):
    """`take` hands over the log and `tick` the live picture; `sync` brings the list up to date afterwards."""

    class Sifted(Message):
        """Something else is shown now."""

    def __init__(self, modules: Modules, most_rows: int) -> None:
        super().__init__(id="flow")
        self.modules, self._most = modules, most_rows
        self.only, self.deep, self.find = False, False, ""
        self.off: Set[str] = set()
        self._cleared_at, self._opened = 0.0, set()
        self._events: List[Event] = []
        self._rows: List[str] = []  # the modules as they stand on the left, for a click
        self.dirty, self._again, self._busy, self._unseen = False, False, False, 0

    def compose(self) -> ComposeResult:
        with Vertical(classes="side"):
            yield Plate()
            yield Static(id="needs")
            yield Static(id="mods")
        with Vertical(id="middle"):
            yield Static(id="sift")
            yield ListView(id="list")
            yield Static(id="none")
        with VerticalScroll(id="right"):
            yield Static(id="turn")
            yield Static(id="speeds")
            yield Static(id="detail")

    @property
    def list(self) -> ListView:
        return self.query_one("#list", ListView)

    @property
    def inks(self) -> Inks:
        return self.app.inks

    # --- what is shown ------------------------------------------------------------------------------------------------

    def take(self, events: List[Event]) -> None:
        self._events, self.dirty = events, True

    def redraw(self) -> None:
        """Every row again: another theme, or with more detail."""
        self.dirty = self._again = True

    def sift(self, **change: Any) -> None:
        for name, value in change.items():
            setattr(self, name, value)
        self.dirty = True
        self.post_message(self.Sifted())

    def toggle(self, module: str) -> None:
        self.sift(off=self.off ^ {module})

    def show_only(self, module: str) -> None:
        self.sift(off=set(self.modules) - {module})

    def clear(self) -> None:
        """Hides what is there; nothing is deleted, `show_all` brings it back."""
        self._cleared_at = time.time()
        self.sift()

    def show_all(self) -> None:
        self._cleared_at = 0.0
        self.sift(only=False, find="", off=set())

    def visible(self) -> List[Event]:
        found = [event for event in self._events if self._fits(event)]
        return found[-self._most :]

    def _fits(self, event: Event) -> bool:
        return (
            (not self.only or went_wrong(event)) and not took_part(event) <= self.off and event["at"] >= self._cleared_at
            and self.find in words(event)
        )

    async def sync(self) -> None:
        """Rows that did not change stay as they are, so the place in the list stays too."""
        if self._busy or not self.dirty:
            return
        self._busy, self.dirty, again, self._again = True, False, self._again, False
        try:
            await self._bring_up_to_date(self.visible(), again)
        finally:
            self._busy = False

    async def _bring_up_to_date(self, wanted: List[Event], again: bool) -> None:
        box = self.list
        chosen = box.highlighted_child.event["id"] if isinstance(box.highlighted_child, Row) else None
        at_end = chosen is None or box.max_scroll_y - box.scroll_y < _NEAR_THE_END
        rows: List[Row] = [row for row in box.children if isinstance(row, Row)]
        last = rows[-1].event["at"] if rows else None
        ids = [event["id"] for event in wanted]
        gone = [index for index, row in enumerate(rows) if row.event["id"] not in set(ids)]
        stay = [row for row in rows if row.event["id"] in set(ids)]
        if [row.event["id"] for row in stay] != ids[: len(stay)]:
            await box.clear()
            stay = []
        elif gone:
            await box.remove_items(gone)
        for row, event in zip(stay, wanted):
            if again or row.event is not event:
                row.show(event, self._look(event))
        fresh = wanted[len(stay) :]
        if fresh:
            await box.extend([Row(event, self._look(event)) for event in fresh])
        if not self.app.is_running:
            return  # closed while the rows were made
        self._stand(ids, chosen, at_end)
        self._unseen = 0 if at_end else self._unseen + sum(1 for event in fresh if last is not None and event["at"] >= last)
        self._head_line(bool(wanted))
        self._show_chosen()

    def _stand(self, ids: List[int], chosen: Optional[int], at_end: bool) -> None:
        box = self.list
        if at_end:
            box.index = len(ids) - 1 if ids else None
            self.call_after_refresh(box.scroll_end, animate=False)
        elif chosen in ids and box.index != ids.index(chosen):
            box.index = ids.index(chosen)

    def _look(self, event: Event) -> Table:
        return drawn(event, self.modules, self.inks, self.deep or event["id"] in self._opened)

    def _head_line(self, anything: bool) -> None:
        """Says what is hidden; a list with a hole that nobody mentions looks like a broken robot."""
        parts = ["yalnız sorunlar"] if self.only else []
        shown = [name_of(self.modules, name) for name in self.modules if name not in self.off]
        if self.off:
            hidden = [name_of(self.modules, name) for name in self.modules if name in self.off]
            parts.append(f"yalnız {', '.join(shown)}" if len(shown) < len(hidden) else f"gizli: {', '.join(hidden)}")
        if self.find:
            parts.append(f"“{self.find}” geçenler")
        if self._cleared_at:
            parts.append(f"{time.strftime('%H:%M', time.localtime(self._cleared_at))} sonrası")
        line = Text()
        if parts:
            line.append(", ".join([parts[0][0].upper() + parts[0][1:], *parts[1:]]), f"bold {self.inks.warn}").append("   Esc: hepsi", self.inks.dim)
        if self._unseen:
            line.append("   " if parts else "").append(f"↓ {self._unseen} yeni kayıt", f"bold {ROBOT}").append("   End: sona git", self.inks.dim)
        head = self.query_one("#sift", Static)
        head.update(line)
        head.display = bool(parts or self._unseen)
        none = self.query_one("#none", Static)
        none.display, self.list.display = not anything, anything
        none.update(Text("Bu seçimle görünecek kayıt yok." if parts else "Henüz kayıt yok. Robot bir şey yaptıkça burada görünür.", self.inks.dim))

    # --- the live part ------------------------------------------------------------------------------------------------

    def tick(self, now: Mapping[str, Any], pulse: Pulse, there: bool) -> None:
        self.query_one(Plate).show(now, there, self.inks)
        slow = now.get("slow") or {}
        self._needs(now, slow, there)
        self._rows, rows, lines = list(pulse.modules), Text(), slow.get("lines") or {}
        for name in pulse.modules:
            line, color = lines.get(name) if there else None, color_of(self.modules, name)
            text, busy = (line["text"], line["busy"] > 0.05) if line else (NO_VALUE, False)
            ink = self.inks.warn if line and line["trouble"] else self.inks.ink if busy else self.inks.dim
            rows.append("▌", color if busy else self.inks.line)
            rows.append(f"{name_of(self.modules, name):<9}", f"{'strike ' if name in self.off else ''}bold {color}")
            rows.append(f"{text if len(text) < 21 else text[:19] + '…':<20} ", ink).append_text(spark(pulse.modules[name], color)).append("\n")
        self.query_one("#mods", Static).update(rows, layout=False)

    def _needs(self, now: Mapping[str, Any], slow: Mapping[str, Any], there: bool) -> None:
        out = Text()
        needs = (slow.get("needs") or []) if there else []
        for need in needs:
            out.append(f"{need['name']:<13}", self.inks.soft).append_text(bar(need["value"], 24, self.inks.soft, self.inks.track))
            out.append(f"  %{need['value'] * 100:.0f}\n", self.inks.ink)
        if not needs:
            out.append(f"{'İstekleri':<13}", self.inks.soft).append(f"{NO_VALUE}\n\n\n", self.inks.dim)
        pan, tilt, free = (now.get(name) if there else None for name in ("pan", "tilt", "sonar"))
        for name, text, known in (("Baş", looks(pan, tilt), pan is not None and tilt is not None), ("Önü", NO_VALUE if free is None else f"{comma(free)} cm boş", free is not None)):
            out.append(f"{name:<13}", self.inks.soft).append(f"{text}\n", self.inks.ink if known else self.inks.dim)
        self.query_one("#needs", Static).update(out, layout=False)

    # --- the chosen line ----------------------------------------------------------------------------------------------

    def _show_chosen(self) -> None:
        row, inks = self.list.highlighted_child, self.inks
        event = row.event if isinstance(row, Row) else None
        before = [one for one in self._events if one["you"] and (event is None or one["at"] <= event["at"])]
        turn = event if event is not None and event["you"] else before[-1] if before else None
        times = self.query_one("#turn", Static)
        times.update(self._times(turn) if turn else "")
        times.display = turn is not None
        firsts = first_sounds(self._events)
        speeds = Text.assemble(("Son cevapların ilk sesi\n", f"bold {inks.ink}"))
        if firsts:
            speeds.append_text(chart(firsts, 4, color_of(self.modules, "ses"), max(5.0, *firsts), wide=3))
            speeds.append("\n" + " ".join(f"{comma(value, 1):<3}" for value in firsts), inks.dim)
            speeds.append(f"\nen hızlı {seconds(min(firsts))}, en yavaş {seconds(max(firsts))}", inks.soft)
        else:
            speeds.append("Henüz ölçülen cevap yok.", inks.dim)
        self.query_one("#speeds", Static).update(speeds)
        detail = Text.assemble(("Seçili kaydın ayrıntısı\n", f"bold {inks.ink}"))
        detail.append((event["detail"] if event else "") or "Bu kaydın teknik ayrıntısı yok.", inks.soft if event and event["detail"] else inks.dim)
        self.query_one("#detail", Static).update(detail)

    def _times(self, turn: Event) -> Text:
        inks, heard, first = self.inks, turn["heard_s"], turn["first_s"]
        out = Text.assemble(("Konuşmanın süresi\n", f"bold {inks.ink}"), (f"“{turn['you']}”\n\n", inks.soft))
        spans = [("Duyma", color_of(self.modules, "duyma"), heard)] if heard is not None else []
        if first is not None:
            spans.append(("İlk ses", color_of(self.modules, "beyin"), first - (heard or 0.0)))
        spans += [(name_of(self.modules, step["module"]), color_of(self.modules, step["module"]), step["s"]) for step in turn["steps"]]
        longest = max((value for *_, value in spans if value), default=0.0)
        for name, color, value in spans:
            out.append(f"{name:<8}", color)
            if value is None:
                out.append("sürüyor\n", inks.dim)
            else:
                out.append_text(bar(max(0.03, value / longest if longest else 0.0), 20, color, self.inks.track)).append(f" {seconds(value)}\n", inks.ink)
        if not spans:
            out.append("Süresi ölçülmedi.\n", inks.dim)
        elif first is not None:
            out.append(f"Sorudan ilk sese {seconds(first)}\n", inks.soft)
        return out

    def on_list_view_highlighted(self) -> None:
        self._show_chosen()

    def on_list_view_selected(self, message: ListView.Selected) -> None:
        if isinstance(message.item, Row):
            event = message.item.event
            self._opened ^= {event["id"]}
            message.item.show(event, self._look(event))

    def on_click(self, click: Click) -> None:
        if click.widget is not None and click.widget.id == "mods":
            if 0 <= click.y < len(self._rows):
                self.toggle(self._rows[click.y])
