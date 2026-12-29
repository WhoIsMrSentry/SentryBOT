#!/usr/bin/env python3
"""Download the sentence model (multilingual-e5-small, 123 MB) into models/multilingual-e5-small/.

The memories and the fast decision find Turkish sentences by meaning with it; without it only equal words count.
Every file is pinned to one revision and checked against its SHA256. MIT licence (intfloat/multilingual-e5-small).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.setup.pinned_model import PinnedModel, arguments  # noqa: E402

TARGET = REPO_ROOT / "models" / "multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
BASE = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{REVISION}"

FILES: Dict[str, str] = {
    "model.onnx": "4d24e2bc01a447951524466ef533e52944bf48509e6552810bcee1a2711cb02c",
    "sentencepiece.bpe.model": "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
}
KEPT_AS: Dict[str, str] = {"model.onnx": "onnx/model_int8.onnx"}  # our name -> the publisher's


def main(argv: Optional[List[str]] = None) -> int:
    args = arguments(__doc__).parse_args(argv)
    return PinnedModel("sentence model", TARGET, BASE, FILES, KEPT_AS).run(args)


if __name__ == "__main__":
    raise SystemExit(main())
