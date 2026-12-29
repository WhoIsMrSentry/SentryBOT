#!/usr/bin/env python3
"""Turn on the sound of the head board: two SPH0645 microphones and two MAX98357A amplifiers on one I2S line.

Raspberry Pi OS brings a driver that records and plays at the same time on that line (googlevoicehat-soundcard,
48 kHz; ALSA's "plughw" turns it into the rates the robot uses). The sound of the HDMI sockets is switched off, so
the board is always card 0, the one config/agent.yaml names (plughw:0,0). The driver also holds GPIO 16, a spare
pin of the board. A computer that already has a microphone or another sound driver is left alone.

  sudo python3 scripts/setup/pi_sound_card.py [--config /boot/firmware/config.txt]
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess
from typing import List, Optional

OVERLAY = "dtoverlay=googlevoicehat-soundcard"
_SOUND_DRIVER = re.compile(r"^\s*dtoverlay=[^#\n]*(sound|audio(?!=)|voicecard|max98357|hifiberry|i2s|dac)", re.M)
_HDMI = re.compile(r"^(dtoverlay=vc4-kms-v3d(?:-pi[45])?(?![^\n]*noaudio)[^\n#]*?)[ \t]*$", re.M)
_CONFIGS = (Path("/boot/firmware/config.txt"), Path("/boot/config.txt"))


def with_sound_card(text: str) -> str:
    """The boot settings with the head board's sound; unchanged when a sound driver is already in them."""
    if _SOUND_DRIVER.search(_HDMI.sub("", text).replace(",noaudio", "")):
        return text
    quiet = _HDMI.sub(r"\1,noaudio", text)
    return f"{quiet.rstrip()}\n\n[all]\n# SentryBOT: microphones and amplifiers of the head board\n{OVERLAY}\n"


def has_microphone() -> bool:
    try:
        listed = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return re.search(r"^\w+ \d+:", listed, re.M) is not None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=next((p for p in _CONFIGS if p.is_file()), None))
    config = parser.parse_args(argv).config
    if config is None or not config.is_file():
        print("Ses kartı: Raspberry Pi açılış ayarı bulunamadı, bir şey değişmedi.")
        return 1
    if has_microphone():
        print("Ses kartı: mikrofon zaten görünüyor, bir şey değişmedi.")
        return 0
    old = config.read_text(encoding="utf-8")
    new = with_sound_card(old)
    if new == old:
        print(f"Ses kartı: {config} içinde zaten bir ses sürücüsü var, bir şey değişmedi.")
        return 0
    backup = config.with_name(f"{config.name}.sentrybot-yedek")
    if not backup.exists():
        shutil.copyfile(config, backup)
    config.write_text(new, encoding="utf-8", newline="\n")
    print(f"Ses kartı açıldı, Pi yeniden başlayınca görünür. Eski ayar: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
