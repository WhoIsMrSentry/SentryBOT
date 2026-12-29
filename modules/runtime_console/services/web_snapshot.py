"""On-demand snapshot collector and hardware action dispatcher for Web Operations Console.

Collects non-blocking state across running SentryBOT V5 modules ONLY when
a browser client requests `/runtime_console/snapshot` or `/runtime_console/stream`,
avoiding background polling threads and idle Pi 5 CPU overhead.
"""
from __future__ import annotations

import os
import platform
import socket
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

from modules.arduino_serial.contract import (
    build_avoid_cmd,
    build_buzzer_cmd,
    build_cute_cmd,
    build_drive_cmd,
    build_encoder_calibrate_cmd,
    build_fan_cmd,
    build_ir_key_cmd,
    build_laser_cmd,
    build_lcd_cmd,
    build_liveliness_cmd,
    build_menu_goto_cmd,
    build_pid_action_cmd,
    build_pid_enable_cmd,
    build_pid_set_cmd,
    build_pid_status_cmd,
    build_set_servo_cmd,
    build_simple_cmd,
    build_sound_both_cmd,
    build_sound_output_cmd,
    build_sound_play_cmd,
    build_speech_cmd,
    build_status_led_cmd,
    build_stepper_cfg_cmd,
    build_stepper_cmd,
    build_track_cmd,
    build_tune_cmd,
    build_zero_set_cmd,
    validate_arduino_payload,
)

from ..event_bus import get_event_bus
from ..logwrapper import get_memory_handler

_SIMPLE_HW_ACTIONS = frozenset({
    "estop",
    "estop_clear",
    "home",
    "zero_now",
    "stand",
    "sit",
    "calibrate",
    "cal",
    "hb",
    "hb_stop",
    "imu_read",
    "imu_cal",
    "eeprom_save",
    "eeprom_load",
    "get_state",
    "rfid_last",
    "ultra_read",
    "temp_read",
})

_ARBITER_BYPASS_ACTIONS = frozenset({"estop", "estop_clear"})
_HEAD_ACTIONS = frozenset({"track", "set_servo"})
_HAND_HOLDS_S = 6.0  # this long after a person turned the head the robot leaves it there
_REFUSALS = {
    "estopped": "acil durdurma açık",
    "estop_button_pressed": "acil durdurma düğmesi basılı, önce bırakın",
    "update_running": "kart güncelleniyor",
}

_HOST_CACHE_LOCK = threading.Lock()
_HOST_CACHE_TS = 0.0
_HOST_CACHE_TTL_S = 2.5
_HOST_CACHE_DATA: Dict[str, Any] = {}
_STATIC_NEOPIXEL_CATALOG_CACHE: Optional[Dict[str, Any]] = None


def safe_call(obj: Any, method: str, *args: Any, default: Any = None, **kwargs: Any) -> Any:
    if obj is None:
        return default
    fn = getattr(obj, method, None)
    if not callable(fn):
        return default
    try:
        return fn(*args, **kwargs)
    except Exception:
        return default


def _read_pi_temp_c() -> Optional[float]:
    for sys_path in ("/sys/class/thermal/thermal_zone0/temp",):
        try:
            with open(sys_path, "r", encoding="utf-8") as fh:
                return round(float(fh.read().strip()) / 1000.0, 1)
        except Exception:
            pass
    if psutil is not None and hasattr(psutil, "sensors_temperatures"):
        try:
            temps = psutil.sensors_temperatures() or {}
            for key in ("cpu_thermal", "coretemp", "k10temp", "acpitz"):
                entries = temps.get(key)
                if entries:
                    return round(float(entries[0].current), 1)
        except Exception:
            pass
    return None


def _read_primary_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.05)
        try:
            sock.connect(("10.255.255.255", 1))
            return str(sock.getsockname()[0])
        finally:
            sock.close()
    except Exception:
        return "127.0.0.1"


def read_cached_host_metrics() -> Dict[str, Any]:
    """Return cached non-blocking host telemetry refreshed at most every 2.5s."""
    global _HOST_CACHE_TS, _HOST_CACHE_DATA
    now = time.monotonic()
    with _HOST_CACHE_LOCK:
        if _HOST_CACHE_DATA and (now - _HOST_CACHE_TS) < _HOST_CACHE_TTL_S:
            return dict(_HOST_CACHE_DATA)

        cpu_pct: Optional[float] = None
        cpu_freq_mhz: Optional[float] = None
        mem_pct: Optional[float] = None
        mem_used_mb: Optional[int] = None
        mem_total_mb: Optional[int] = None
        disk_free_gb: Optional[float] = None
        disk_pct: Optional[float] = None
        uptime_s: Optional[int] = None

        if psutil is not None:
            try:
                cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
            except Exception:
                pass
            try:
                freq = psutil.cpu_freq()
                if freq and freq.current:
                    cpu_freq_mhz = round(float(freq.current), 0)
            except Exception:
                pass
            try:
                vm = psutil.virtual_memory()
                mem_pct = round(float(vm.percent), 1)
                mem_used_mb = int(vm.used // (1024 * 1024))
                mem_total_mb = int(vm.total // (1024 * 1024))
            except Exception:
                pass
            try:
                du = psutil.disk_usage(os.getcwd())
                disk_free_gb, disk_pct = round(float(du.free) / (1024.0 ** 3), 1), round(float(du.percent), 1)
            except Exception:
                pass
            try:
                uptime_s = max(0, int(time.time() - float(psutil.boot_time())))
            except Exception:
                pass

        data = {
            "hostname": socket.gethostname(),
            "ip": _read_primary_ip(),
            "platform": platform.system(),
            "cpu_pct": cpu_pct,
            "cpu_freq_mhz": cpu_freq_mhz,
            "cpu_temp_c": _read_pi_temp_c(),
            "mem_pct": mem_pct,
            "mem_used_mb": mem_used_mb,
            "mem_total_mb": mem_total_mb,
            "disk_free_gb": disk_free_gb,
            "disk_pct": disk_pct,
            "uptime_s": uptime_s,
        }
        _HOST_CACHE_TS = now
        _HOST_CACHE_DATA = dict(data)
        return data


def _collect_services_health(started: Mapping[str, Any]) -> Dict[str, Any]:
    services: Dict[str, Any] = {}
    for key, val in started.items():
        if str(key).startswith("_"):
            continue
        if isinstance(val, Mapping):
            services[str(key)] = bool(val.get("ok", val.get("mounted", True)))
        else:
            services[str(key)] = val is not None
    return services


def _collect_neopixel(started: Mapping[str, Any], include_static: bool) -> Dict[str, Any]:
    global _STATIC_NEOPIXEL_CATALOG_CACHE
    neo = started.get("neopixel")
    if neo is None:
        return {"available": False, "num_leds": 23, "leds": [[0, 0, 0]] * 23}

    snap = safe_call(neo, "frame_snapshot", default={}) or {}
    out: Dict[str, Any] = {"available": True, **snap}
    if include_static:
        if _STATIC_NEOPIXEL_CATALOG_CACHE is None:
            animations: List[str] = []
            emotions: List[str] = []
            try:
                from modules.visual_output.neopixel.services import ANIMATIONS  # type: ignore

                animations = sorted(str(k) for k in ANIMATIONS.keys())
            except Exception:
                pass
            try:
                from modules.visual_output.neopixel.emotions.loader import get_shared_store  # type: ignore

                emotions = sorted(str(k) for k in get_shared_store().load().entries_by_emotion.keys())
            except Exception:
                pass
            _STATIC_NEOPIXEL_CATALOG_CACHE = {"animations": animations, "emotions": emotions}
        out["animations"] = _STATIC_NEOPIXEL_CATALOG_CACHE["animations"]
        out["emotions"] = _STATIC_NEOPIXEL_CATALOG_CACHE["emotions"]
        out["presets"] = safe_call(neo, "list_presets", default={}) or {}
    return out


def _collect_oled(started: Mapping[str, Any], include_pixels: bool) -> Dict[str, Any]:
    oled = started.get("oled_faces")
    if oled is None:
        return {"available": False, "has_display": False, "width": 128, "height": 64, "frame_b64": ""}
    snap = safe_call(oled, "frame_snapshot", include_pixels=include_pixels, default={}) or {}
    return {"available": True, **snap}


def _collect_hardware(started: Mapping[str, Any], state_data: Dict[str, Any]) -> Dict[str, Any]:
    ardu = started.get("arduino")
    vlm = started.get("vlm_bridge")
    piservo = started.get("piservo")

    head_status: Dict[str, Any] = {}
    if vlm is not None and getattr(vlm, "head_arbiter", None) is not None:
        head_status = safe_call(vlm.head_arbiter, "get_status", default={}) or {}

    ear_status = safe_call(piservo, "status", default={}) or {}
    measured = safe_call(getattr(started.get("agent_core"), "world_state", None), "get_state", default={}) or {}
    wd = getattr(ardu, "watchdog", None) if ardu is not None else None
    wd_status = safe_call(wd, "status", default={}) if wd is not None else {}
    switches = safe_call(getattr(ardu, "last_orders", None), "now", default={}) or {}

    return {
        "arduino_available": ardu is not None,
        "esp_mode": bool(getattr(ardu, "_esp_mode", False)) if ardu is not None else False,
        "esp": safe_call(ardu, "esp_bridge_status", default={}) or {},
        "firmware": safe_call(ardu, "get_firmware_info", default={}) or {},
        "metrics": safe_call(ardu, "get_metrics", default={}) or {},
        "watchdog": wd_status or {"enabled": False},
        "rfid_last": safe_call(ardu, "get_last_rfid", default=None),
        "head": {
            "pan": head_status.get("pan"),
            "tilt": head_status.get("tilt"),
            "owner": head_status.get("owner") or head_status.get("source"),
        },
        "ears": {
            "available": piservo is not None,
            "ok": bool(ear_status.get("ok", False)),
            "left": ear_status.get("left"),
            "right": ear_status.get("right"),
            "backend": ear_status.get("backend"),
        },
        "telemetry": {
            "sonar_cm": measured.get("distance_front_cm") if measured.get("distance_front_cm", -1) >= 0 else None,
            "temp_c": measured.get("body_temp_c"),
            "pitch_deg": measured.get("imu_pitch"),
            "roll_deg": measured.get("imu_roll"),
            "yaw_deg": measured.get("imu_yaw"),
            "estop": bool(state_data.get("estop", False)),
            "avoid_enabled": switches.get("avoid"),
            "liveliness_enabled": switches.get("liveliness"),
        },
    }


def _collect_camera_and_display(started: Mapping[str, Any]) -> Dict[str, Any]:
    cam = started.get("camera")
    imx = started.get("imx500_runner")
    vlm = started.get("vlm_bridge")
    disp = started.get("display")

    disp_status = safe_call(disp, "status", default={}) or {}
    sink = getattr(disp, "sink", None) if disp is not None else None
    cur_frame = safe_call(sink, "current_frame", default=None)
    gallery = safe_call(sink, "list_gallery", limit=12, default=[]) or []
    jobs = safe_call(disp, "list_jobs", limit=8, default=[]) or []

    faces: List[Any] = []
    fm = getattr(vlm, "face_manager", None) if vlm is not None else None
    if fm is not None:
        faces = list(getattr(fm, "known_face_names", []) or [])

    return {
        "camera": {
            "available": cam is not None,
            "capture": safe_call(cam, "status", default={}) or {},
            "tracks": safe_call(imx, "tracks", default={}) or {},
            "target": safe_call(imx, "target", default={}) or {},
            "follow": safe_call(vlm, "follow_status", default={}) or {},
            "known_faces": faces,
            "latest_results": list(getattr(vlm, "latest_results", []) or [])[:12] if vlm is not None else [],
        },
        "display": {
            "available": disp is not None,
            "status": disp_status,
            "current": cur_frame.to_dict() if hasattr(cur_frame, "to_dict") else cur_frame,
            "gallery": gallery,
            "jobs": jobs,
        },
    }


def _collect_audio(started: Mapping[str, Any]) -> Dict[str, Any]:
    speech = started.get("speech")
    speak = started.get("speak")
    wake = started.get("wakeword")
    spk_id = started.get("speaker_id")

    tts_health = safe_call(getattr(speak, "tts", None), "health", default={}) or {}
    stt_status = safe_call(speech, "stt_status", default={}) or {}
    return {
        "speech": {
            "available": speech is not None,
            "listening": bool(getattr(speech, "listening", False)) if speech is not None else False,
            "suppressed": bool(safe_call(speech, "is_stt_suppressed", default=False)),
            "last_angle": getattr(speech, "last_angle", None) if speech is not None else None,
            "stt": stt_status,
            "track": safe_call(speech, "track_status", default={}) or {},
        },
        "speak": {
            "available": speak is not None,
            "is_speaking": bool(getattr(speak, "is_speaking", False)) if speak is not None else False,
            "tts": tts_health,
        },
        "wakeword": {
            "available": wake is not None,
            "status": safe_call(wake, "status", default={}) or {},
        },
        "speaker_id": {
            "available": spk_id is not None,
            "status": safe_call(spk_id, "status", default={}) or {},
            "profiles": safe_call(spk_id, "list_profiles", default=[]) or [],
            "active_identity": safe_call(spk_id, "active_identity", default={}) or {},
        },
    }


def _collect_autonomy_and_agent(started: Mapping[str, Any]) -> Dict[str, Any]:
    auto_obj = started.get("autonomy")
    brain = getattr(auto_obj, "brain", auto_obj) if auto_obj is not None else None
    agent = started.get("agent_core")

    pm = getattr(agent, "progress_manager", None) if agent is not None else None
    aa = getattr(agent, "action_arbiter", None) if agent is not None else None
    s1 = getattr(agent, "system1_engine", None) if agent is not None else None
    gs = getattr(agent, "goal_store", None) if agent is not None else None
    dt = getattr(agent, "decision_traces", None) if agent is not None else None
    pmgr = getattr(agent, "persona_manager", None) if agent is not None else None
    from modules.agent_core.services.realtime_profile import active, profiles

    agent_cfg = getattr(agent, "config", None)

    mood_snap: Any = {}
    mood_obj = getattr(brain, "mood", None) if brain is not None else None
    if hasattr(mood_obj, "snapshot"):
        mood_snap = safe_call(mood_obj, "snapshot", default={}) or {}
    elif isinstance(mood_obj, Mapping):
        mood_snap = dict(mood_obj)

    auto_state = safe_call(brain, "get_state_snapshot", default=None)
    if auto_state is None and brain is not None and isinstance(getattr(brain, "state", None), Mapping):
        auto_state = dict(brain.state)

    return {
        "autonomy": {
            "available": brain is not None,
            "state": auto_state or {},
            "mood": mood_snap,
            "needs": safe_call(brain, "get_needs_snapshot", default={}) or {},
            "living_needs": safe_call(brain, "get_living_needs_snapshot", default={}) or {},
            "companion_goal": safe_call(brain, "get_companion_goal_snapshot", default={}) or {},
            "navigation": safe_call(brain, "get_safe_navigation_status", default={}) or {},
            "places": safe_call(brain, "list_safe_places", default={}) or {},
            "topomap": safe_call(brain, "get_navigation_topomap", default={}) or {},
            "owner_learning": safe_call(brain, "get_owner_learning_status", default={}) or {},
        },
        "agent": {
            "available": agent is not None,
            "busy": bool(getattr(agent, "is_busy", False)) if agent is not None else False,
            "persona": safe_call(agent, "get_persona_state", default={}) or {},
            "personas": safe_call(pmgr, "list_personas", default=[]) or [],
            "profile": {
                "active": active(agent_cfg),
                "modes": list(profiles(agent_cfg)),
            },
            "system1": safe_call(s1, "get_telemetry", default={}) or {},
            "arbiters": safe_call(pm, "arbiter_snapshot", default={}) or {},
            "exclusive_locks": safe_call(aa, "get_exclusive_status", default={}) or {},
            "goals": safe_call(gs, "status_summary", default={}) or {},
            "decision_traces": safe_call(dt, "query", limit=12, default=[]) or [],
        },
    }


def _collect_memory(started: Mapping[str, Any]) -> Dict[str, Any]:
    db = started.get("social_db")
    if db is None:
        return {"available": False, "owner": None, "persons": [], "facts": [], "places": []}
    try:
        from modules.cognitive_memory.repositories.persons import PersonsRepo
        from modules.cognitive_memory.repositories.world_memory import WorldMemoryRepo

        persons_repo = PersonsRepo(db)
        world_repo = WorldMemoryRepo(db)
        return {
            "available": True,
            "owner": persons_repo.get_owner(),
            "persons": persons_repo.list_all()[:25],
            "facts": world_repo.list_by_kind("fact", limit=15),
            "places": world_repo.list_by_kind("place", limit=15),
        }
    except Exception:
        return {"available": False, "owner": None, "persons": [], "facts": [], "places": []}


def build_console_snapshot(
    started: Optional[Mapping[str, Any]],
    *,
    include_oled_pixels: bool = True,
    include_static: bool = False,
) -> Dict[str, Any]:
    """Assemble a JSON-serializable operational state snapshot on demand."""
    mods: Mapping[str, Any] = started or {}
    state_mgr = mods.get("state_manager")
    state_data = safe_call(state_mgr, "get", default={}) or {}
    if not isinstance(state_data, dict):
        state_data = {}

    scheduler = mods.get("scheduler")
    jobs = safe_call(scheduler, "list_jobs", default=[]) or []
    job_results = safe_call(scheduler, "list_results", default={}) or {}

    mcp_c = mods.get("mcp_client")
    mcp_s = mods.get("mcp_server")
    notifier_info = mods.get("notifier") if isinstance(mods.get("notifier"), Mapping) else {}

    cam_disp = _collect_camera_and_display(mods)
    auto_agent = _collect_autonomy_and_agent(mods)

    mem_handler = get_memory_handler()
    logs = mem_handler.tail_struct(40) if mem_handler is not None and hasattr(mem_handler, "tail_struct") else []

    return {
        "ok": True,
        "ts": round(time.time(), 3),
        "system": read_cached_host_metrics(),
        "services": _collect_services_health(mods),
        "state": state_data,
        "neopixel": _collect_neopixel(mods, include_static=include_static),
        "oled": _collect_oled(mods, include_pixels=include_oled_pixels),
        "hardware": _collect_hardware(mods, state_data),
        "camera": cam_disp["camera"],
        "display": cam_disp["display"],
        "audio": _collect_audio(mods),
        "autonomy": auto_agent["autonomy"],
        "agent": auto_agent["agent"],
        "memory": _collect_memory(mods),
        "scheduler": {"available": scheduler is not None, "jobs": jobs, "results": job_results},
        "mcp": {
            "client": safe_call(mcp_c, "status", default={}) or {},
            "server": safe_call(mcp_s, "status", default={}) or {},
        },
        "notifier": dict(notifier_info),
        "events": [dict(ev.__dict__) for ev in get_event_bus().tail(35)],
        "logs": logs,
    }


def _build_action_payload(action: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    if action in _SIMPLE_HW_ACTIONS:
        return build_simple_cmd(action)

    builders: Dict[str, Callable[[Mapping[str, Any]], Dict[str, Any]]] = {
        "avoid": lambda b: build_avoid_cmd(bool(b.get("enable", False))),
        "liveliness": lambda b: build_liveliness_cmd(
            enable=bool(b.get("enable", True)),
            mode=str(b.get("mode") or "breathe"),
            amplitude_deg=b.get("amplitude_deg"),
            period_ms=b.get("period_ms"),
        ),
        "ir_key": lambda b: build_ir_key_cmd(str(b.get("key") or "").strip() or (_ for _ in ()).throw(ValueError("ir_key requires non-empty key"))),
        "menu_goto": lambda b: build_menu_goto_cmd(str(b.get("menu") or "").strip() or (_ for _ in ()).throw(ValueError("menu_goto requires non-empty menu"))),
        "sound_out": lambda b: build_sound_output_cmd(str(b.get("mode") or "loud").lower()),
        "sound_both": lambda b: build_sound_both_cmd(bool(b.get("enable", True))),
        "pid_action": lambda b: build_pid_action_cmd(
            str(b.get("pid_cmd") or "pid_status"), int(b.get("id", 0))
        ),
        "pid_status": lambda b: build_pid_status_cmd(int(b.get("id", 0))),
        "pid_enable": lambda b: build_pid_enable_cmd(int(b.get("id", 0)), bool(b.get("enable", True))),
        "pid_set": lambda b: build_pid_set_cmd(
            int(b.get("id", 0)),
            target=b.get("target"),
            kp=b.get("kp"),
            ki=b.get("ki"),
            kd=b.get("kd"),
        ),
        "tune": lambda b: build_tune_cmd(
            pid=b.get("pid"),
            skate=b.get("skate"),
            servo_speed=b.get("servo_speed"),
        ),
        "drive": lambda b: build_drive_cmd(
            int(b.get("value", 0)), sit=b.get("sit"), turn=b.get("turn"), ttl_ms=b.get("ttl_ms")
        ),
        "stepper_cfg": lambda b: build_stepper_cfg_cmd(
            max_speed=b.get("max_speed", b.get("maxSpeed")),
            accel=b.get("accel"),
        ),
        "zero_set": lambda b: build_zero_set_cmd(int(b.get("p1", 0)), int(b.get("p2", 0))),
        "encoder_calibrate": lambda b: build_encoder_calibrate_cmd(duration_ms=b.get("duration_ms")),
        "status_led": lambda b: build_status_led_cmd(
            mode=b.get("mode"),
            brightness=b.get("brightness"),
            ms=b.get("ms"),
        ),
        "speech": lambda b: build_speech_cmd(str(b.get("text") or "")),
        "track": lambda b: build_track_cmd(
            head_tilt=b.get("head_tilt"),
            head_pan=b.get("head_pan"),
            drive=b.get("drive"),
        ),
        "set_servo": lambda b: build_set_servo_cmd(int(b.get("index", 0)), float(b.get("deg", 90))),
        "stepper": lambda b: build_stepper_cmd(
            int(b.get("id", 0)),
            str(b.get("mode") or "pos"),
            b.get("value", 0),
            drive=b.get("drive"),
        ),
        "lcd": lambda b: build_lcd_cmd(
            top=b.get("top"),
            bottom=b.get("bottom"),
            l1=b.get("l1"),
            l2=b.get("l2"),
            l3=b.get("l3"),
            l4=b.get("l4"),
            overlay=b.get("overlay"),
            restore=b.get("restore"),
        ),
        "laser": lambda b: build_laser_cmd(
            on=bool(b.get("on", False)),
            id_=b.get("id"),
            both=b.get("both"),
        ),
        "fan": lambda b: build_fan_cmd(duty=b.get("duty"), auto=b.get("auto")),
        "buzzer": lambda b: build_buzzer_cmd(
            freq=int(b.get("freq", 2200)),
            ms=int(b.get("ms", 80)),
            out=b.get("out"),
        ),
        "cute": lambda b: build_cute_cmd(str(b.get("name") or "happy")),
        "sound_play": lambda b: build_sound_play_cmd(str(b.get("name") or ""), out=b.get("out")),
    }
    fn = builders.get(action)
    if fn is None:
        raise ValueError(f"unsupported hardware action: {action}")
    return fn(body)


def dispatch_hardware_action(
    started: Optional[Mapping[str, Any]],
    body: Mapping[str, Any],
) -> Dict[str, Any]:
    """Validate and dispatch a structured hardware control command via contract builders."""
    mods: Mapping[str, Any] = started or {}
    action = str(body.get("action") or "").strip().lower()
    if not action:
        raise ValueError("action is required")

    ardu = mods.get("arduino")
    if ardu is None:
        return {"ok": False, "error": "arduino service unavailable", "action": action}

    if action == "watchdog_reset":
        wd = getattr(ardu, "watchdog", None)
        if wd is None:
            return {"ok": False, "error": "watchdog disabled", "action": action}
        wd.reset_trip()
        return {"ok": True, "action": action, "watchdog": wd.status()}

    payload = _build_action_payload(action, body)
    err = validate_arduino_payload(payload)
    if err:
        raise ValueError(err)

    bypass = action in _ARBITER_BYPASS_ACTIONS
    source = "manual" if action in _HEAD_ACTIONS else "runtime_console"  # a person's hand comes before the robot's own ideas
    if action in _HEAD_ACTIONS:
        safe_call(getattr(mods.get("vlm_bridge"), "head_arbiter", None), "lock_source", source, _HAND_HOLDS_S)
    # Stopping never waits for a reply. Arming does: the board may refuse, and the user has to know.
    wait = action == "estop_clear" or (action != "estop" and bool(body.get("wait", True)))
    if not wait:
        send_fn = getattr(ardu, "send", None)
        if callable(send_fn):
            try:
                send_fn(payload, source=source, bypass_arbiter=bypass)
            except TypeError:
                send_fn(payload)
            return {"ok": True, "action": action, "payload": payload, "async": True}

    req_fn = getattr(ardu, "request", None)
    if callable(req_fn):
        try:
            resp = req_fn(payload, source=source)
        except TypeError:
            resp = req_fn(payload)
        out = {"ok": bool((resp or {}).get("ok", True)), "action": action, "payload": payload, "resp": resp}
        if not out["ok"]:
            out["error"] = _REFUSALS.get(str(resp.get("err")), str(resp.get("err") or "kart reddetti"))
        return out

    ardu.send(payload)
    return {"ok": True, "action": action, "payload": payload, "async": True}
