"""Regression and contract tests for unified Cockpit backend bridges."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.arduino_serial.api.router import get_router as get_arduino_router
from modules.arduino_serial.contract import (
    build_drive_cmd,
    build_encoder_calibrate_cmd,
    build_menu_goto_cmd,
    build_speech_cmd,
    validate_arduino_payload,
)
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService
from modules.autonomy.api.memory_routes import register_memory_routes
from modules.gateway.services.bootstrap_hardware import _include_esp_link
from modules.runtime_console.api.router import get_router as get_console_router
from modules.runtime_console.services.web_snapshot import (
    build_console_snapshot,
    dispatch_hardware_action,
)
from modules.system_control.config_center.api.write import get_write_router
from modules.system_control.notifier.api.router import get_router as get_notifier_router
from modules.visual_output.oled_faces.api.router import get_router as get_oled_router
from modules.visual_output.oled_faces.xOledFacesService import xOledFacesService
from modules.voice.speak.api.router import get_router as get_speak_router
from modules.voice.speak.services.speech_queue import SpeechPriorityQueue
from modules.voice.speaker_id.api.router import get_router as get_speaker_id_router
from modules.voice.speaker_id.xSpeakerIdService import SpeakerIdService
from modules.voice.speech.api.router import get_router as get_speech_router
from modules.voice.speech.xSpeechService import SpeechService
from modules.voice.speech.services.ears import Ears
from modules.voice.wakeword.api.router import get_router as get_wakeword_router
from modules.voice.wakeword.services.openwakeword_calibration import OpenWakewordCalibrationMixin


def test_arduino_contracts_and_esp_bridge_proxy(monkeypatch) -> None:
    assert validate_arduino_payload({"cmd": "hb_stop"}) is None
    assert validate_arduino_payload({"cmd": "cal"}) is None
    assert validate_arduino_payload(build_drive_cmd(250, sit=True)) is None
    assert validate_arduino_payload({"cmd": "drive", "value": 100, "sit": "yes"}) is not None
    assert validate_arduino_payload(build_menu_goto_cmd("STATS")) is None
    assert validate_arduino_payload({"cmd": "menu_goto", "menu": "nonexistent_tab"}) is not None
    assert validate_arduino_payload(build_speech_cmd("SOS")) is None
    assert validate_arduino_payload(build_encoder_calibrate_cmd(3000)) is None

    svc = xArduinoSerialService(
        config_overrides={"transport": "esp_http", "esp_base_url": "http://127.0.0.1:8080", "auto_heartbeat": False}
    )

    class _FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload
            self.text = ""

        def json(self):
            return self._payload

    class _FakeHttp:
        def get(self, url, params=None, timeout=None):
            if url.endswith("/state"):
                return _FakeResp({"ok": True, "pitch": 1.2, "temps": [24.5] * 8})
            return _FakeResp({"ok": True, "free_heap": 120000})

        def post(self, url, json=None, params=None, timeout=None):
            return _FakeResp({"ok": True})

    svc._esp_http = _FakeHttp()
    assert svc.esp_bridge_status()["answers"] is False  # nothing was asked yet
    svc.heartbeat()
    assert svc.esp_bridge_status()["answers"] is True  # an answered heartbeat is enough, no event is needed
    svc._esp_paused_until = time.monotonic() + 25.0
    st = svc.esp_bridge_status()
    assert st["paused"] is True and 15.0 < st["pause_remaining_s"] <= 25.0

    svc._esp_paused_until = 0.0
    app = FastAPI()
    app.include_router(get_arduino_router(svc))
    _include_esp_link(app, {"arduino": svc})
    client = TestClient(app)

    r_state = client.get("/arduino/esp/state")
    assert r_state.status_code == 200 and r_state.json()["state"]["pitch"] == 1.2
    r_health = client.get("/arduino/esp/healthz")
    assert r_health.status_code == 200 and r_health.json()["health"]["free_heap"] == 120000
    r_compat = client.get("/esp/state")
    assert r_compat.status_code == 200 and r_compat.json()["ok"] is True


def test_runtime_console_extended_actions_and_esp_endpoint() -> None:
    calls = []

    class _StubArdu:
        _esp_mode = True
        _transport_mode = "esp_http"

        def request(self, payload, source="runtime_console"):
            calls.append(payload)
            return {"ok": True, "echo": payload}

        def send(self, payload, source="runtime_console", bypass_arbiter=False):
            calls.append(payload)

        def esp_bridge_status(self):
            return {"ok": True, "enabled": True, "paused": False, "pause_remaining_s": 0.0, "fail_streak": 0}

        def get_esp_state(self, timeout=None):
            return {"ok": True, "transport": "esp_http", "state": {"estop": False, "ultra_cm": 42}}

    started = {"arduino": _StubArdu()}
    for body in (
        {"action": "hb_stop"},
        {"action": "cal"},
        {"action": "drive", "value": 300, "sit": True},
        {"action": "stepper_cfg", "max_speed": 1500, "accel": 800},
        {"action": "zero_set", "p1": 10, "p2": -10},
        {"action": "pid_enable", "id": 0, "enable": True},
        {"action": "pid_set", "id": 1, "target": 200, "kp": 1.1, "ki": 0.0, "kd": 0.05},
        {"action": "pid_status", "id": 0},
        {"action": "tune", "servo_speed": 65, "skate": {"kp": 18.0}},
        {"action": "status_led", "mode": "test", "brightness": 120, "ms": 2000},
        {"action": "speech", "text": "HI"},
        {"action": "encoder_calibrate", "duration_ms": 2000},
    ):
        res = dispatch_hardware_action(started, body)
        assert res["ok"] is True

    snap = build_console_snapshot(started, include_oled_pixels=False, include_static=False)
    assert snap["hardware"]["esp"]["enabled"] is True
    assert "results" in snap["scheduler"]
    assert "mcp" in snap and "notifier" in snap

    app = FastAPI()
    app.include_router(get_console_router(started))
    client = TestClient(app)
    resp = client.get("/runtime_console/esp/state")
    assert resp.status_code == 200 and resp.json()["state"]["ultra_cm"] == 42


def test_oled_vibes_catalog_and_manual_duration_loop(tmp_path: Path) -> None:
    svc = xOledFacesService(
        config_overrides={"enabled": True, "display": {"enabled": True, "bus": 1, "address": 60}}
    )
    svc.display.begin()
    app = FastAPI()
    app.include_router(get_oled_router(svc))
    client = TestClient(app)

    cat = client.get("/oled_faces/catalog").json()
    assert "vibes" in cat and "cylon" in cat["vibes"]

    res = client.post("/oled_faces/manual", json={"mode": "vibe", "name": "cylon", "duration_s": 0.25, "loop": False})
    assert res.status_code == 200 and res.json()["ok"] is True
    assert svc._manual_clear_on_expire is True
    svc._active_hold_until = time.monotonic() - 1.0
    svc._maybe_clear_activity()
    assert svc._manual_clear_on_expire is False
    svc.stop()


def test_config_backups_notifier_status_and_scheduler_persist(tmp_path: Path, monkeypatch) -> None:
    mod_yaml = tmp_path / "mod.yml"
    mod_yaml.write_text("k: 1\n", encoding="utf-8")
    bak = tmp_path / "mod.yml.bak-20261213-120000"
    bak.write_text("k: 0\n", encoding="utf-8")

    modules = [{"name": "demo", "path": str(mod_yaml)}]
    cc_app = FastAPI()
    cc_app.include_router(get_write_router(modules, tmp_path, None, tmp_path / "cc.yml", None))
    cc_client = TestClient(cc_app)
    b_res = cc_client.get("/backups", params={"module": "demo"})
    assert b_res.status_code == 200 and b_res.json()["backups"] == [bak.name]

    n_app = FastAPI()
    n_app.include_router(
        get_notifier_router(
            {"telegram": {"bot_token": "tok", "chat_id": "123"}, "discord": {"webhook": ""}, "send": {"cooldown_sec": 5.0}},
            bot=None,
        )
    )
    n_client = TestClient(n_app)
    st = n_client.get("/status")
    # Note: notifier router uses prefix="/notify"
    st = n_client.get("/notify/status")
    assert st.status_code == 200
    body = st.json()
    assert body["channels"] == {"telegram_configured": True, "discord_configured": False}
    assert "tok" not in str(body)

    # Verify gateway _mount_scheduler passes persistence_path from scheduler config
    from modules.gateway.services import bootstrap_ops

    captured = {}

    class _FakeSched:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def start(self):
            pass

        def add_service(self, name, service):
            captured[name] = service

    monkeypatch.setattr("modules.system_control.scheduler.services.runner.Scheduler", _FakeSched)
    gw_app = FastAPI()
    bootstrap_ops._mount_scheduler(gw_app, {}, {"server": {"port": 8080}})
    assert captured.get("persist_path") == "data/scheduler_jobs.json"
    assert "reminders" in captured

    # its jobs go to this robot, not to whichever robot sits at the address in the file
    bootstrap_ops._mount_scheduler(gw_app, {"gateway_base_url": "http://127.0.0.1:8395"}, {"server": {"port": 8395}})
    assert captured["gateway_base_url"] == "http://127.0.0.1:8395"


def test_voice_bridges_and_autonomy_social_endpoints(tmp_path: Path) -> None:
    # 1. Speech status + suppress TTL
    speech_stub = SimpleNamespace(
        listening=True,
        _last_audio_level=0.123,
        source_language="tr",
        _stt_suppressed=False,
        _stt_suppressed_until=0.0,
        _stt_suppress_lock=threading.Lock(),
        stt_status=lambda: {"available": True, "primary_language": "tr"},
        is_stt_suppressed=lambda: speech_stub._stt_suppressed,
        suppress_remaining_s=lambda: SpeechService.suppress_remaining_s(speech_stub),
        set_stt_suppressed=lambda en, ttl_s=15.0: SpeechService.set_stt_suppressed(speech_stub, en, ttl_s=ttl_s),
        mic_metrics=lambda: {"rms": 0.123, "rms_left": 0.1, "rms_right": 0.14},
        track_status=lambda: {"active": False},
        ears=Ears(False, 12.0),
    )
    sp_app = FastAPI()
    sp_app.include_router(get_speech_router(speech_stub))  # type: ignore[arg-type]
    sp_client = TestClient(sp_app)
    sup = sp_client.post("/speech/stt/suppress", json={"enabled": True, "ttl_s": 42.0}).json()
    assert sup["ok"] is True and sup["ttl_s"] == 42.0
    st_sp = sp_client.get("/speech/status").json()
    assert st_sp["mic"]["rms_right"] == 0.14 and st_sp["stt_suppress_remaining_s"] > 0.0

    # 2. Speak status exposes queue_pending & available_tones
    pq = SpeechPriorityQueue()
    pq.submit("hello", priority=50)
    speak_stub = SimpleNamespace(
        is_speaking=False,
        priority_queue=pq,
        tts=SimpleNamespace(health=lambda: {"available": True, "engine": "piper"}),
        stop_speaking=lambda: {"ok": True},
    )
    sk_app = FastAPI()
    sk_app.include_router(get_speak_router(speak_stub))  # type: ignore[arg-type]
    sk_st = TestClient(sk_app).get("/speak/status").json()
    assert sk_st["queue_pending"] == 1 and "neutral" in sk_st["available_tones"]

    # 3. Wakeword calibration reset & status
    class _StubOw(OpenWakewordCalibrationMixin):
        def __init__(self):
            self._auto_calibration_enabled = True
            self._calibration_done = True
            self._calibration_scores = [0.01, 0.02]
            self._calibration_started_ts = 1.0
            self._calibration_duration_sec = 12.0
            self._calibration_min_samples = 120
            self._threshold = 0.42

    ow_inst = _StubOw()
    wk_stub = SimpleNamespace(
        listening=True,
        status=lambda: {"ok": True, "calibration": ow_inst.calibration_status()},
        reset_calibration=lambda: {"ok": True, **ow_inst.reset_calibration()},
        start_background=lambda: None,
        stop=lambda: None,
    )
    wk_app = FastAPI()
    wk_app.include_router(get_wakeword_router(wk_stub))  # type: ignore[arg-type]
    wk_client = TestClient(wk_app)
    assert wk_client.post("/wakeword/calibrate/reset").json()["done"] is False

    # 4. Speaker ID clear & store_ok
    spk_svc = SpeakerIdService.__new__(SpeakerIdService)
    spk_svc.enabled = True
    spk_svc.sim_min = 0.75
    spk_svc.margin_min = 0.05
    spk_svc.store = SimpleNamespace(names=lambda: [], count=lambda: 0, path=tmp_path / "spk.json")
    from modules.voice.speaker_id.services.identity_fusion import ActiveSpeakerResolver

    spk_svc.identity_resolver = ActiveSpeakerResolver()
    spk_svc.identity_resolver.observe_voice("emre", 0.9)
    si_app = FastAPI()
    si_app.include_router(get_speaker_id_router(spk_svc))
    si_client = TestClient(si_app)
    assert si_client.get("/speaker_id/status").json()["store_ok"] is True
    clr = si_client.post("/speaker_id/clear").json()
    assert clr["ok"] is True and clr["active_identity"]["person_id"] is None and clr["active_identity"]["active"] is False

    # 5. Autonomy social read-only routes
    from modules.cognitive_memory.db import SocialDB

    db = SocialDB(path=str(tmp_path / "social.sqlite3"))
    brain_stub = SimpleNamespace(social_db=db)
    au_app = FastAPI()
    from fastapi import APIRouter

    r = APIRouter(prefix="/autonomy")
    register_memory_routes(r, brain_stub)  # type: ignore[arg-type]
    au_app.include_router(r)
    au_client = TestClient(au_app)
    assert au_client.get("/autonomy/social/summary").json()["available"] is True
    assert au_client.get("/autonomy/social/people").json()["count"] == 0
    person = db.persons.upsert("Deniz")
    db.moments.add_or_boost(person["id"], "Kahvesini şekersiz içiyor.", 0.8)
    (listed,) = au_client.get("/autonomy/social/people").json()["people"]
    assert [note["text"] for note in listed["recent_moments"]] == ["Kahvesini şekersiz içiyor."]
    db.close()
