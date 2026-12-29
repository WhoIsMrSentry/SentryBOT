"""Pull requests get their labels from three files that must fit together; 2026-12-09 five of them got none."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
# What the relabel workflow does not take for a sub-module either.
PARTS = {
    "api", "config", "domain", "services", "devices", "tools", "transports", "repositories", "models", "widgets",
    "examples", "data", "__pycache__",
}


def _load(name):
    return yaml.safe_load((GITHUB / name).read_text(encoding="utf-8"))


def _folders(where):
    return [d for d in where.iterdir() if d.is_dir() and any(f.suffix != ".pyc" for f in d.rglob("*") if f.is_file())]


LABELS = {label["name"]: label for label in _load("labels.yml")}
RULES = _load("labeler.yml")


def test_every_rule_names_a_label_that_exists():
    assert set(RULES) <= set(LABELS)


def test_github_takes_every_description():
    assert [name for name, label in LABELS.items() if len(label.get("description", "")) > 100] == []


def test_every_module_and_service_has_a_label():
    modules = [d for d in _folders(ROOT / "modules") if d.name != "__pycache__"]
    subs = [s for d in modules for s in _folders(d) if s.name not in PARTS]
    wanted = {f"module: {d.name}" for d in modules + subs}
    wanted |= {f"service: {d.name}" for d in _folders(ROOT / "services") if d.name != "__pycache__"}
    assert sorted(wanted - set(RULES)) == []


def test_the_labeler_uses_an_event_github_allows_here():
    """On public repositories GitHub blocks ``pull_request_target``; the run ends before it starts."""
    text = (GITHUB / "workflows" / "labeler.yml").read_text(encoding="utf-8")
    events = yaml.safe_load(text)[True]  # YAML reads the key "on" as true
    assert "pull_request" in events and "pull_request_target" not in events
