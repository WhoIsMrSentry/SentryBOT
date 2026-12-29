"""Is everything the robot needs installed on this computer? The list is config/model_assets.json.

  python tools/pi_runtime_readiness.py                  what is missing, in plain words
  python tools/pi_runtime_readiness.py --json           everything that was checked
  python tools/pi_runtime_readiness.py --before-start   fails only when the robot could not even start (systemd)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules.common.model_asset_truth import collect_asset_truth  # noqa: E402
from modules.common.runtime_target import detect_runtime_target  # noqa: E402


def collect() -> Dict[str, Any]:
    target = detect_runtime_target()
    truth = collect_asset_truth(ROOT)
    return {**truth, "missing": truth["required_missing"], "model": target.model, "is_raspberry_pi": target.is_raspberry_pi}


def in_words(data: Dict[str, Any]) -> List[str]:
    lines = [] if data["is_raspberry_pi"] else ["Bu bilgisayar bir Raspberry Pi değil."]
    for title, missing in (("EKSİK", data["required_missing"]), ("Eksik, zorunlu değil", data["optional_missing"])):
        lines += [f"{title}: {item['name']} - {item['purpose']}" for item in missing]
    count = data["summary"]["total_checked"]
    return lines or [f"Her şey yerinde ({count} parça)."]


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--before-start", action="store_true")
    args = parser.parse_args(argv)
    data = collect()
    print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else "\n".join(in_words(data)))
    return 2 if data["blocks_start" if args.before_start else "required_missing"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
