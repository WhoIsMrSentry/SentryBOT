"""A model made of a few files from one fixed release: fetch what is missing, check every file's SHA256."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Dict, List, Optional

from scripts.setup.install_piper_models import _download, verify_sha256


@dataclass(frozen=True)
class PinnedModel:
    name: str
    target: Path
    base: str
    files: Dict[str, str]  # name below `base` and `target` -> SHA256
    kept_as: Dict[str, str] = field(default_factory=dict)  # name below `target` -> below `base`, where they differ

    def _fetch(self, name: str, *, insecure: bool, attempts: int = 4) -> None:
        for attempt in range(1, attempts + 1):
            try:
                _download(f"{self.base}/{self.kept_as.get(name, name)}", self.target / name, insecure=insecure, expected_sha256=self.files[name])
                return
            except OSError as exc:  # a dropped connection; a wrong checksum is a ValueError and stays an error
                if attempt == attempts:
                    raise
                print(f"  connection lost ({exc.__class__.__name__}), trying again")
                time.sleep(2.0 * attempt)

    def install(self, *, insecure: bool = False) -> None:
        for name in self.files:
            self._fetch(name, insecure=insecure)

    def broken(self) -> List[str]:
        """Files that are missing or not what the publisher released."""
        return [n for n, sha in self.files.items() if not (self.target / n).is_file() or not verify_sha256(self.target / n, sha)]

    def run(self, args: argparse.Namespace) -> int:
        if not args.verify:
            self.install(insecure=args.insecure)
        bad = self.broken()
        print(f"broken or missing: {', '.join(bad)}" if bad else f"{self.name} ready: {self.target}")
        return 1 if bad else 0


def arguments(description: Optional[str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--verify", action="store_true", help="only check the files that are there")
    parser.add_argument("--insecure", action="store_true", help="skip TLS verification")
    return parser
