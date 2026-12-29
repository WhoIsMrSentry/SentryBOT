#!/usr/bin/env python3
"""Download the Turkish voice EMA Lightning (35 MB) into models/ema-lightning/.

The voice is by Canberk Aslan (https://huggingface.co/canberkkkkkk/ema-lightning, Apache-2.0). These files are
its ONNX form from the release of turkish-neural-tts (Apache-2.0): they run without torch, also on a Pi.
Use it with `speak.tts.piper.language_voices.tr: ema` in config/agent.yaml.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.setup.pinned_model import PinnedModel, arguments  # noqa: E402

TARGET = REPO_ROOT / "models" / "ema-lightning"
BASE = "https://github.com/sewox/turkish-neural-tts/releases/download/v0.1.0"

FILES: Dict[str, str] = {
    "text.onnx": "b832ac6d0a54f822a80765797053b315b31d73f8cfbdaf5347dd1865ff3c47a3",
    "sound.onnx": "679e6c0b35c8407b4c791031aab91383fde03690873f358b1813eee9951d881c",
    "decoder.onnx": "396c06a8e5711fd40bfd2c3f4f33851feb2ad07a86485833844e0ae8ff637b17",
}


def main(argv: Optional[List[str]] = None) -> int:
    return PinnedModel("EMA voice", TARGET, BASE, FILES).run(arguments(__doc__).parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
