"""Which parts of the body are really there. A robot that only pretends to have lights must say so."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Tuple

from ..config_loader import DEFAULT_CONFIG

logger = logging.getLogger("gateway.body_parts")

REAL, SIMULATED, MISSING, OFF = "real", "simulated", "missing", "off"
_WORDS = {REAL: "çalışıyor", SIMULATED: "SAHTE", MISSING: "YOK", OFF: "kapalı"}

Finding = Tuple[str, str]


def _board(service: Any, _quiet_s: float) -> Finding:
    link = service.esp_bridge_status()
    where = link["base_url"] if link["enabled"] else "USB"
    if not link["answers"]:
        return MISSING, f"{where} cevap vermiyor"
    return REAL, where


def _camera(capture: Any, _quiet_s: float) -> Finding:
    if capture.sees:
        return REAL, str(capture.status()["backend"])
    return MISSING, capture.last_error or "görüntü gelmiyor"


def _lights(runner: Any, _quiet_s: float) -> Finding:
    power = runner.driver.power_status()
    if power["simulated"]:
        return SIMULATED, str(power["error"] or "ayarda sahte seçili")
    return REAL, str(power["backend"])


def _ears(runner: Any, _quiet_s: float) -> Finding:
    if runner.simulated:
        return SIMULATED, runner.simulated_because or "ayarda sahte seçili"
    return (MISSING, runner.last_error) if runner.last_error else (REAL, runner.backend_name)


def _face(service: Any, _quiet_s: float) -> Finding:
    screen = service.status()
    if screen.get("has_display"):
        return REAL, ""
    return MISSING, str((screen.get("display") or {}).get("last_error") or "ekran cevap vermiyor")


def _microphone(_service: Any, quiet_s: float) -> Finding:
    from modules.voice.audio_router import get_audio_router

    sound = get_audio_router().get_stats()
    if not sound["running"]:
        return MISSING, "açılamadı"
    if time.time() - sound["last_frame_time"] > quiet_s:
        return MISSING, "açık ama ses gelmiyor"
    return REAL, ""


def _speaker(service: Any, _quiet_s: float) -> Finding:
    error = service.player.missing()
    return (MISSING, error) if error else (REAL, "")


_PARTS: Tuple[Tuple[str, str, Callable[[Any, float], Finding]], ...] = (
    ("arduino", "Kart (ESP32)", _board),
    ("camera", "Kamera", _camera),
    ("speech", "Mikrofon", _microphone),
    ("speak", "Hoparlör", _speaker),
    ("oled_faces", "Yüz ekranı", _face),
    ("neopixel", "Işıklar", _lights),
    ("piservo", "Kulaklar", _ears),
)


def _look_at(service: Any, look: Callable[[Any, float], Finding], quiet_s: float) -> Finding:
    if service is None:
        return OFF, ""
    if isinstance(service, dict):  # the module gave way to a stand-in, see mount_module_stub
        return OFF, str(service.get("reason") or "")
    try:
        return look(service, quiet_s)
    except Exception as exc:
        return MISSING, f"{type(exc).__name__}: {exc}"


def _setting(cfg: Dict[str, Any], name: str) -> float:
    return float({**DEFAULT_CONFIG["body_parts"], **(cfg.get("body_parts") or {})}[name])


def body_parts(started: Dict[str, Any], cfg: Dict[str, Any]) -> List[Dict[str, str]]:
    quiet_s, found = _setting(cfg, "quiet_after_s"), []
    for part, name, look in _PARTS:
        state, detail = _look_at(started.get(part), look, quiet_s)
        found.append({"part": part, "name": name, "state": state, "detail": detail})
    return found


def in_words(parts: List[Dict[str, str]]) -> str:
    lines = [f"  {p['name']}: {_WORDS[p['state']]}" + (f" ({p['detail']})" if p["detail"] else "") for p in parts]
    return "\n".join(["Robotun parçaları:", *lines])


def tell_after(started: Dict[str, Any], cfg: Dict[str, Any], closing: threading.Event) -> None:
    """Say once what is there, when camera and board had the time to answer."""
    if closing.wait(_setting(cfg, "tell_after_s")):
        return
    parts = body_parts(started, cfg)
    all_there = all(p["state"] in (REAL, OFF) for p in parts)
    logger.log(logging.INFO if all_there else logging.WARNING, "%s", in_words(parts))
