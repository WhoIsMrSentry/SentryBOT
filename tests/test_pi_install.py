"""Installing on the Pi: one command, one list of what is needed, sound of the head board."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from modules.common import model_asset_truth, system_python
from scripts.setup import pi_sound_card as sound
import tools.pi_runtime_readiness as readiness

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = (ROOT / "scripts" / "install_all.sh").read_text(encoding="utf-8")
FRESH = "dtparam=audio=on\ncamera_auto_detect=1\ndtoverlay=vc4-kms-v3d\n\n[cm5]\ndtoverlay=dwc2,dr_mode=host\n"


# --- the installer -------------------------------------------------------------------------------

def test_there_is_one_installer_and_it_fetches_every_model():
    assert "install_all_requirements.sh --profile pi" in INSTALLER and "torch==" not in INSTALLER
    voices = ("install_piper_models.py", "install_ema_model.py", "install_stt_model.py")
    for script in (*voices, "install_sentence_model.py", "pi_sound_card.py"):
        assert (ROOT / "scripts" / "setup" / script).is_file() and script in INSTALLER
    assert not list((ROOT / "tools").glob("pi_*install*er.sh"))


def test_the_camera_bridge_gets_its_packages_from_the_system():
    listed = model_asset_truth._load_manifest(ROOT)
    assert set(listed["system_python_modules"]) == {"picamera2", "cv2"} and "picamera2" not in listed["python_modules"]
    assert "python3-picamera2 python3-opencv" in INSTALLER


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_the_installer_is_valid_and_refuses_unknown_options():
    script = "scripts/install_all.sh"
    assert subprocess.run(["bash", "-n", script], cwd=ROOT, timeout=30).returncode == 0
    said = subprocess.run(["bash", script, "--nope"], cwd=ROOT, capture_output=True, timeout=30)
    assert said.returncode == 2 and b"--nope" in said.stderr


# --- sound ---------------------------------------------------------------------------------------

def test_the_board_becomes_the_first_sound_card():
    new = sound.with_sound_card(FRESH)
    assert "dtoverlay=vc4-kms-v3d,noaudio\n" in new
    assert new.rstrip().endswith(sound.OVERLAY) and new.index("[all]") > new.index("[cm5]")  # not for the CM5 only
    assert sound.with_sound_card(new) == new


@pytest.mark.parametrize("driver", ["googlevoicehat-soundcard", "max98357a,no-sdmode", "hifiberry-dac", "i2s-mmap"])
def test_a_sound_driver_that_is_there_stays(driver):
    text = f"{FRESH}dtoverlay={driver}\n"
    assert sound.with_sound_card(text) == text


def test_a_driver_in_a_comment_does_not_count():
    assert sound.with_sound_card(f"{FRESH}#dtoverlay=hifiberry-dac\n").rstrip().endswith(sound.OVERLAY)


def test_the_old_settings_are_kept(tmp_path, monkeypatch):
    config = tmp_path / "config.txt"
    config.write_text(FRESH, encoding="utf-8")
    monkeypatch.setattr(sound, "has_microphone", lambda: True)
    assert sound.main(["--config", str(config)]) == 0 and config.read_text(encoding="utf-8") == FRESH
    monkeypatch.setattr(sound, "has_microphone", lambda: False)
    assert sound.main(["--config", str(config)]) == 0 and sound.OVERLAY in config.read_text(encoding="utf-8")
    assert (tmp_path / "config.txt.sentrybot-yedek").read_text(encoding="utf-8") == FRESH


@pytest.mark.parametrize(("listed", "there"), [
    ("**** List of CAPTURE Hardware Devices ****\ncard 0: sndrpigooglevoi [snd], device 0: x []\n", True),
    ("**** Liste der Hardware-Geräte (CAPTURE) ****\n", False),
])
def test_a_microphone_is_recognised(monkeypatch, listed, there):
    monkeypatch.setattr(sound.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=listed))
    assert sound.has_microphone() is there


# --- the check before the start --------------------------------------------------------------------

def _truth(**missing):
    item = {"name": "x", "purpose": "y"}
    kinds = {kind: [item] if missing.get(kind) else [] for kind in ("required_missing", "optional_missing", "blocks_start")}
    return {**kinds, "summary": {"total_checked": 3}}


def test_a_missing_camera_does_not_keep_the_robot_from_starting(monkeypatch, capsys):
    monkeypatch.setattr(readiness, "collect_asset_truth", lambda _root: _truth(required_missing=True))
    assert readiness.main(["--before-start"]) == 0 and readiness.main([]) == 2
    assert "EKSİK: x - y" in capsys.readouterr().out
    monkeypatch.setattr(readiness, "collect_asset_truth", lambda _root: _truth(blocks_start=True))
    assert readiness.main(["--before-start"]) == 2
    unit = (ROOT / "deploy" / "systemd" / "sentrybot.service").read_text(encoding="utf-8")
    assert "tools/pi_runtime_readiness.py --before-start" in unit


def test_packages_of_the_system_are_looked_for_in_its_own_python(monkeypatch):
    asked = []

    def run(command, **_kwargs):
        asked.append(command)
        return SimpleNamespace(returncode=0 if "picamera2" in command else 1)

    monkeypatch.setattr(system_python.os.path, "isfile", lambda path: path == "/usr/bin/python3")
    monkeypatch.setattr(system_python.subprocess, "run", run)
    system_python.system_python_with.cache_clear()
    try:
        assert system_python.system_python_with("picamera2") == "/usr/bin/python3"
        assert system_python.system_python_with("picamera2") and len(asked) == 1  # asked once
        assert system_python.system_python_with("cv2") is None
    finally:
        system_python.system_python_with.cache_clear()
