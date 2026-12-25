"""Changes single values in a YAML file and leaves its comments, its order and everything else as they are."""
from __future__ import annotations

import copy
import os
import shutil
from pathlib import Path
from typing import Any, Mapping

import yaml


def value_at(tree: Any, place: str) -> Any:
    for part in place.split("."):
        tree = tree.get(part) if isinstance(tree, Mapping) else None
    return tree


def with_value(text: str, place: str, value: Any) -> str:
    """The same YAML text with one value changed. Comments, order and everything else stay as they are."""
    node: Any = yaml.compose(text, Loader=yaml.SafeLoader)
    wanted = copy.deepcopy(yaml.safe_load(text))
    *above, last = place.split(".")
    for part in (*above, last):
        found = [child for key, child in node.value if key.value == part] if isinstance(node, yaml.MappingNode) else []
        if not found:
            raise KeyError(place)
        node = found[-1]
    if not isinstance(node, yaml.ScalarNode):
        raise ValueError(f"{place} is not a single value")
    changed = text[: node.start_mark.index] + yaml.safe_dump(value).splitlines()[0] + text[node.end_mark.index :]
    parent = wanted
    for part in above:
        parent = parent[part]
    parent[last] = value
    try:
        only_that = yaml.safe_load(changed) == wanted
    except yaml.YAMLError:
        only_that = False
    if not only_that:
        raise ValueError(f"{place} cannot be changed without touching other values")
    return changed


def save_values(path: Path, values: Mapping[str, Any]) -> None:
    """Puts the values into the file; a power cut in between leaves the old file."""
    text = path.read_bytes().decode("utf-8")
    for place, value in values.items():
        text = with_value(text, place, value)
    fresh = path.with_name(path.name + ".new")
    fresh.write_bytes(text.encode("utf-8"))
    shutil.copymode(path, fresh)
    os.replace(fresh, path)


__all__ = ["save_values", "value_at", "with_value"]
