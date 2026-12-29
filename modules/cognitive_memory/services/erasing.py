"""Deletes the rows of a table that a rule names."""
from __future__ import annotations

import sqlite3
from typing import Callable

Rule = Callable[[str, bool], bool]  # (text, is it a note and not a line of a talk) -> is it meant


def erase_rows(con: sqlite3.Connection, table: str, column: str, persona_id: str, meant: Callable[[str], bool]) -> int:
    rows = con.execute(f"SELECT rowid, {column} FROM {table} WHERE persona_id = ?", (persona_id,)).fetchall()
    gone = [(row[0],) for row in rows if meant(str(row[1] or ""))]
    con.executemany(f"DELETE FROM {table} WHERE rowid = ?", gone)
    return len(gone)


__all__ = ["Rule", "erase_rows"]
