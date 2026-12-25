"""config/agent.yaml lies over every module's own file, so a setting saved only there would change nothing."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Tuple

import yaml

_SPACES = " \t\r\n"
# Where a module's settings stand in agent.yaml, if not under its own name. "": from the top on.
_SECTIONS = {"agent_core": "", "ai_provider": "ollama_service"}


def flat(doc: Any, prefix: str = "") -> Dict[str, Any]:
    """{"a": {"b": 1}} as {"a.b": 1}; a list counts as one value."""
    if not isinstance(doc, Mapping):
        return {}
    out: Dict[str, Any] = {}
    for key, value in doc.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        out.update(flat(value, path) if isinstance(value, Mapping) else {path: value})
    return out


def _find(node: Any, names: Iterable[str]) -> Any:
    """The value below these names, or None."""
    for name in names:
        if not isinstance(node, yaml.MappingNode):
            return None
        node = next((value for key, value in node.value if str(key.value) == name), None)
    return node


def _place(node: Any, text: str) -> Tuple[int, int]:
    """Where a value stands in the text, without the empty lines and notes behind it."""
    # yaml lets a list end where the next word begins; its last entry knows better
    last = node
    while isinstance(last, yaml.CollectionNode) and not last.flow_style and last.value:
        last = last.value[-1][1] if isinstance(last, yaml.MappingNode) else last.value[-1]
    start, end = node.start_mark.index, last.end_mark.index
    return start, start + len(text[start:end].rstrip(_SPACES))


def _written(value: Any) -> str:
    """A value on one line, as it may stand behind "name: "."""
    line = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True, width=float("inf"))
    return line.removesuffix("\n").removesuffix("\n...")


def replace_values(text: str, section: str, values: Mapping[str, Any]) -> str:
    """The same text with other values; every note, empty line and order stays. Unknown names are left out."""
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    changes: List[Tuple[int, int, str]] = []
    for path, value in values.items():
        node = _find(root, [*filter(None, [section]), *path.split(".")])
        if node is not None:
            changes.append((*_place(node, text), _written(value)))
    for start, end, new in sorted(changes, reverse=True):  # from the end, so that the places before stay right
        before = text[:start]
        if "\n" in before[len(before.rstrip(_SPACES)):]:  # it stood on lines of its own, below its name
            before = before.rstrip(_SPACES) if before.rstrip(_SPACES).endswith(":") else before + "  "
        text = before + (" " if before.endswith(":") else "") + new + text[end:]
    return text


def _values(text: str, section: str) -> Dict[str, Any]:
    doc = yaml.safe_load(text) or {}
    return flat(doc.get(section) if section else doc)


def follow(agent_file: Path, module: str, before: Any, after: Any) -> Tuple[str, List[str], List[str]]:
    """What agent.yaml has to say after a module's file went from ``before`` to ``after``.

    Gives the new text ("" when nothing changes), the names that change in it, and the names where it still says something
    else than the module's file, because nobody touched them.
    """
    text, section = agent_file.read_text(encoding="utf-8"), _SECTIONS.get(module, module)
    over = _values(text, section)
    old, new = flat(before), flat(after)
    wanted = {path: value for path, value in new.items() if path in over and old.get(path) != value and over[path] != value}
    others = sorted(path for path, value in new.items() if path in over and path not in wanted and over[path] != value)
    if not wanted:
        return "", [], others
    changed = replace_values(text, section, wanted)
    if _values(changed, section) != {**over, **wanted}:
        raise ValueError(f"config/agent.yaml could not be changed safely: {', '.join(sorted(wanted))}")
    return changed, sorted(wanted), others


__all__ = ["flat", "follow", "replace_values"]
