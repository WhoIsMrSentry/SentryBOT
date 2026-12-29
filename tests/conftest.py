from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
root_s = str(ROOT)
if root_s not in sys.path:
    sys.path.insert(0, root_s)

_DATA_PROTECTED_PATTERNS = ("*.sqlite3", "*.db", "*.json")
_STATE_PROTECTED_FILES = ("world_memory.json", "arm_state.json")
_PEOPLE_DIR = ROOT / "modules" / "vlm_bridge" / "data"  # person_identity.json, when there is no social database


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--smoke-real",
        action="store_true",
        default=False,
        help="Disable workspace data/state snapshot rollback (for explicit hardware/live smoke runs).",
    )


_open_database = sqlite3.connect
_spare_memory: Path | None = None


def _open_spare_database(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
    """`data/` holds the robot's real memory: a test that opens a database there gets a throw-away one."""
    name = os.fspath(database)
    if isinstance(name, str) and _spare_memory is not None and not name.startswith((":", "file:")):
        path, real_memory = Path(name).resolve(), ROOT / "data"
        if path.is_relative_to(real_memory):
            spare = _spare_memory / path.relative_to(real_memory)
            spare.parent.mkdir(parents=True, exist_ok=True)
            name = str(spare)
    return _open_database(name, *args, **kwargs)


_ROBOT_PORTS = (8080, 18080)  # the gateway and the bridge to the board
_connect = socket.socket.connect


def _connect_to_no_robot(self: socket.socket, address: Any) -> None:
    """A robot that runs meanwhile, here or in WSL, answered a sentence out of a test."""
    if isinstance(address, tuple) and address[1] in _ROBOT_PORTS:
        raise ConnectionRefusedError(f"tests do not talk to a real robot: {address[0]}:{address[1]}")
    _connect(self, address)


def pytest_configure(config: pytest.Config) -> None:
    """From before the first import on: a database a module keeps open cannot be put back afterwards."""
    global _spare_memory
    if not config.getoption("--smoke-real", default=False):
        _spare_memory = Path(tempfile.mkdtemp(prefix="sentrybot_tests_"))
        sqlite3.connect = _open_spare_database
        socket.socket.connect = _connect_to_no_robot  # type: ignore[method-assign]


def pytest_unconfigure() -> None:
    sqlite3.connect = _open_database
    socket.socket.connect = _connect  # type: ignore[method-assign]
    if _spare_memory is not None:
        shutil.rmtree(_spare_memory, ignore_errors=True)


def _snapshot_files(directory: Path, filenames_or_globs: tuple[str, ...]) -> tuple[dict[Path, bytes], set[Path]]:
    if not directory.is_dir():
        return {}, set()
    matched: set[Path] = set()
    for pat in filenames_or_globs:
        if "*" in pat or "?" in pat:
            matched.update(p for p in directory.glob(pat) if p.is_file())
        else:
            cand = directory / pat
            if cand.is_file():
                matched.add(cand)
    snapshots: dict[Path, bytes] = {}
    for path in matched:
        try:
            snapshots[path] = path.read_bytes()
        except OSError:
            pass
    return snapshots, matched


def _restore_files(directory: Path, snapshots: dict[Path, bytes], filenames_or_globs: tuple[str, ...]) -> None:
    if not directory.is_dir():
        return
    current: set[Path] = set()
    for pat in filenames_or_globs:
        if "*" in pat or "?" in pat:
            current.update(p for p in directory.glob(pat) if p.is_file())
        else:
            cand = directory / pat
            if cand.is_file():
                current.add(cand)
    for extra in current - set(snapshots.keys()):
        try:
            extra.unlink()
        except OSError:
            pass
    for path, content in snapshots.items():
        try:
            if path.is_file() and path.read_bytes() == content:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        except OSError:
            # Skip locked singleton SQLite handles cleanly on Windows
            pass


@pytest.fixture(autouse=True)
def _isolate_runtime_state_and_data_dir(request: pytest.FixtureRequest):
    """Protect live workspace `.sentrybot_state/` and `data/` artifacts across non-`--smoke-real` tests."""
    if request.config.getoption("--smoke-real", default=False):
        yield
        return

    state_dir = ROOT / ".sentrybot_state"
    data_dir = ROOT / "data"
    state_snaps, _ = _snapshot_files(state_dir, _STATE_PROTECTED_FILES)
    data_dirs = [folder for folder in (data_dir, _spare_memory, _PEOPLE_DIR) if folder is not None]
    data_snaps = {folder: _snapshot_files(folder, _DATA_PROTECTED_PATTERNS)[0] for folder in data_dirs}

    # Isolate world_memory.json proactively for memory-heavy test suites while restoring any prior state afterwards
    nodeid = getattr(request.node, "nodeid", "")
    if any(tok in nodeid for tok in ("world_memory", "memory_", "test_migration", "autonomy")):
        wm = state_dir / "world_memory.json"
        if wm.exists():
            try:
                wm.unlink()
            except OSError:
                pass

    try:
        yield
    finally:
        _restore_files(state_dir, state_snaps, _STATE_PROTECTED_FILES)
        for folder, snaps in data_snaps.items():
            _restore_files(folder, snaps, _DATA_PROTECTED_PATTERNS)
