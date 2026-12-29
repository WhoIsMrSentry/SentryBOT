"""What the robot needs on this computer and whether it is there. The only list is config/model_assets.json."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import platform
import shutil
import sys
from typing import Any, Callable, Dict, List, Optional

from modules.common.system_python import system_python_with

_ROOT = Path(__file__).resolve().parents[2]
_KINDS = ("assets", "python_modules", "system_python_modules", "commands")
Check = Callable[[Path, str, Dict[str, Any]], Dict[str, Any]]


def _load_manifest(root: Path) -> Dict[str, Dict[str, Any]]:
    data = json.loads((root / "config" / "model_assets.json").read_text(encoding="utf-8"))
    return {kind: dict(data.get(kind) or {}) for kind in _KINDS}


def _check_asset(root: Path, _name: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    names = [key for key in ("path", "model_path", "config_path") if spec.get(key)]
    paths = {key: root / str(spec[key]) for key in names}  # an absolute path stays as it is
    if spec.get("kind") == "directory":
        ok = all(p.is_dir() and any(p.iterdir()) for p in paths.values())
    else:
        ok = all(p.is_file() for p in paths.values())
    return {**{key: str(p) for key, p in paths.items()}, "ok": bool(paths) and ok}


def _check_module(_root: Path, name: str, _spec: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": importlib.util.find_spec(name) is not None}


def _check_system_module(_root: Path, name: str, _spec: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": system_python_with(name) is not None}


def _check_command(_root: Path, name: str, _spec: Dict[str, Any]) -> Dict[str, Any]:
    found = shutil.which(name) or ""
    return {"ok": bool(found), "path": found}


_CHECKS: Dict[str, Check] = {
    "assets": _check_asset,
    "python_modules": _check_module,
    "system_python_modules": _check_system_module,
    "commands": _check_command,
}


def _check(root: Path, kind: str, name: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    about = {
        "name": name,
        "required": bool(spec.get("required", False)),
        "blocks_start": bool(spec.get("blocks_start", False)),
        "purpose": spec.get("purpose", ""),
    }
    return {**about, **_CHECKS[kind](root, name, spec)}


def collect_asset_truth(project_root: Optional[str | Path] = None) -> Dict[str, Any]:
    root = Path(project_root).resolve() if project_root else _ROOT
    found = {
        kind: [_check(root, kind, name, spec) for name, spec in listed.items()]
        for kind, listed in _load_manifest(root).items()
    }
    missing: List[Dict[str, Any]] = [item for items in found.values() for item in items if not item["ok"]]
    required = [item for item in missing if item["required"]]
    optional = [item for item in missing if not item["required"]]
    return {
        "ok": not required,
        "available": True,
        "project_root": str(root),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        **found,
        "required_missing": required,
        "optional_missing": optional,
        "blocks_start": [item for item in missing if item["blocks_start"]],
        "summary": {
            "required_missing_count": len(required),
            "optional_missing_count": len(optional),
            "total_checked": sum(len(items) for items in found.values()),
        },
    }
