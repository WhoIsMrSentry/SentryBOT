#!/usr/bin/env python3
"""Download the local Turkish speech recognition model (seda-v0.1, 79 MB) into models/seda-v0.1/.

Every file is pinned to one revision and checked against its SHA256. The recognizer and its tokens are
Apache-2.0, the small language model in `lm/` is CC BY-SA 4.0 (leave it out with --no-lm).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.setup.pinned_model import PinnedModel, arguments  # noqa: E402

TARGET = REPO_ROOT / "models" / "seda-v0.1"
REVISION = "5cbbda1b34bde5e3004e79b137dc3871587ea282"
BASE = f"https://huggingface.co/atasoglu/seda-v0.1/resolve/{REVISION}"

FILES: Dict[str, str] = {
    "encoder.int8.onnx": "2596861911cec5ca1de31adc12a7fc983d05395434f92239f4e007eeae3a5dcc",
    "decoder.onnx": "dc28b7ae3f5e67c0daa2d51886dae2ac8287a25333f46a363f3684b3cd1220c9",
    "joiner.int8.onnx": "b4d1cff7c410d14c85c143885954be09a6a4a076cd35d22aeba58655665582bb",
    "tokens.txt": "f6e134fa357558d0c4ab56fbe380323c30e3d50a13fe402a68328d5a13c2236b",
    "lm/rnnlm.int8.onnx": "d74691d1f2ba5e05950786d22269c4f30391d3c5cee76473b4d2e01384d8172a",
    "lm/2gram.fst": "52eb47abd4758ed834bbb0d1af7573bda9e6ce34bde92c231a3d75478091f2f5",
}


def main(argv: Optional[List[str]] = None) -> int:
    parser = arguments(__doc__)
    parser.add_argument("--no-lm", action="store_true", help="leave out the language model")
    args = parser.parse_args(argv)
    files = {name: sha for name, sha in FILES.items() if not (args.no_lm and name.startswith("lm/"))}
    return PinnedModel("speech model", TARGET, BASE, files).run(args)


if __name__ == "__main__":
    raise SystemExit(main())
