"""What the robot does at this moment, for the stage of the web console.

A small picture of the robot goes out several times a second: how it stands, its lights and eyes, how loud it is.
Slower things (its parts, needs, the computer) follow once a second, and of the log only what is new. What nobody
measures is None; the page then says so instead of drawing a number.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Mapping, Optional, Tuple

from modules.gateway.config_loader import load_config as load_gateway_config
from modules.gateway.services.body_parts import MISSING, OFF, REAL, SIMULATED, body_parts

from ..story import Story, get_story, modules
from .web_snapshot import read_cached_host_metrics, safe_call

_FULL_SPEED = 1000.0  # steps/s that move the drawn tracks at full speed
_CENTER = 90.0  # servo angle of a head that looks straight ahead, and of ears that stand up
_HEARD_FOR_S = 3.0
_STATES = {
    "dur": ("Durduruldu", "sistem"), "konusuyor": ("Konuşuyor", "ses"), "ariyor": ("Arıyor", "gorme"),
    "yuruyor": ("Yürüyor", "hareket"), "dinliyor": ("Dinliyor", "duyma"), "dusunuyor": ("Düşünüyor", "beyin"),
    "oynuyor": ("Gösteri yapıyor", "hareket"),
    "uyuyor": ("Uyuyor", "sistem"), "takip": ("Takip ediyor", "gorme"), "bakiyor": ("Bakıyor", "gorme"),
    "bosta": ("Boşta", "otonomi"),
}
_HOST = ("cpu_pct", "cpu_temp_c", "mem_pct", "mem_used_mb", "mem_total_mb", "disk_pct", "disk_free_gb", "uptime_s")
_NEEDS = (("curiosity", "Merak"), ("energy", "Enerji"), ("social", "İlgi isteği"))
MOODS = {
    "normal": "sakin", "neutral": "sakin", "happy": "mutlu", "joy": "mutlu", "curious": "meraklı", "sleepy": "uykulu",
    "tired": "yorgun", "angry": "kızgın", "sad": "üzgün", "scared": "korkmuş", "surprised": "şaşkın",
    "smoking": "dumanlı", "chill": "keyifli", "lovely": "âşık", "skeptical": "şüpheci", "focused": "odaklı", "dumb": "saf",
    "confused": "kafası karışık", "bored": "sıkılmış", "dead": "bitkin", "alert": "tetikte", "furious": "öfkeli",
    "worried": "endişeli", "despair": "umutsuz", "disoriented": "sersem", "attentive": "dikkatli", "standby": "beklemede",
    "suspicious": "kuşkulu", "awe": "hayran", "wired": "kahveli", "nervous": "gergin", "gloomy": "bulutlu",
    "cool": "gözlüklü", "devil": "şeytan", "kawaii": "sevimli", "cat": "kedi",
}
_FAN = {None: "kendi ayarında", "auto": "otomatik", "0": "kapalı"}


def _number(value: Any) -> Optional[float]:
    try:
        return None if value is None or isinstance(value, bool) else round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _comma(value: float, digits: int = 0) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


class Robot:
    """Reads the running modules. Every reader gives None when its module is not there."""

    def __init__(self, started: Mapping[str, Any], story: Optional[Story] = None) -> None:
        self.started, self.story = started, story or get_story()

    def part(self, name: str) -> Any:
        service = self.started.get(name)
        return None if isinstance(service, Mapping) else service  # a stand-in of a module that is switched off

    @property
    def brain(self) -> Any:
        autonomy = self.part("autonomy")
        return getattr(autonomy, "brain", autonomy)

    @property
    def brain_state(self) -> Mapping[str, Any]:
        state = getattr(self.brain, "state", None)
        return state if isinstance(state, Mapping) else {}

    @property
    def world(self) -> Mapping[str, Any]:
        state = safe_call(getattr(self.part("agent_core"), "world_state", None), "get_state", default={})
        return state if isinstance(state, Mapping) else {}

    @property
    def finder(self) -> Any:
        return getattr(self.part("vlm_bridge"), "object_finder", None)

    # --- how it stands ---------------------------------------------------------------------------------------------

    def orders(self) -> Dict[str, Any]:
        orders = safe_call(getattr(self.part("arduino"), "last_orders", None), "now", default=None)
        return orders if isinstance(orders, dict) else {}

    def head(self, now: float, orders: Mapping[str, Any]) -> Tuple[Optional[float], Optional[float]]:
        """To the left and up, in degrees. Without a board: where the robot wanted to look."""
        arbiter = getattr(self.part("vlm_bridge"), "head_arbiter", None)
        at = safe_call(arbiter, "position_at", now, default=None) if self.has_board() else None
        pan, tilt = at if isinstance(at, tuple) else (orders.get("pan"), orders.get("tilt"))
        pan, tilt = _number(pan), _number(tilt)
        return (None if pan is None else _CENTER - pan), (None if tilt is None else _CENTER - tilt)

    def ears(self) -> Tuple[Optional[float], Optional[float]]:
        status = safe_call(self.part("piservo"), "status", default={}) or {}
        left, right = _number(status.get("left")), _number(status.get("right"))
        return (None if left is None else _CENTER - left), (None if right is None else _CENTER - right)

    def has_board(self) -> bool:
        return bool((safe_call(self.part("arduino"), "esp_bridge_status", default={}) or {}).get("answers"))

    def stopped(self) -> bool:
        shared = safe_call(self.part("state_manager"), "get", default={}) or {}
        board = getattr(getattr(self.part("arduino"), "estop_state", None), "value", None)
        return bool(board) or bool(isinstance(shared, Mapping) and shared.get("estop"))

    def sonar_cm(self) -> Optional[float]:
        value = _number(self.world.get("distance_front_cm"))
        return value if value is not None and value >= 0 else None

    def reach(self) -> Dict[str, Any]:
        """How far a person may turn the head, in the same degrees as `head`."""
        arbiter = getattr(self.part("vlm_bridge"), "head_arbiter", None)
        limits = [_number(getattr(arbiter, name, None)) for name in ("min_pan", "max_pan", "min_tilt", "max_tilt")]
        if None in limits:
            return {}
        return {"pan": [_CENTER - limits[1], _CENTER - limits[0]], "tilt": [_CENTER - limits[3], _CENTER - limits[2]]}

    def middle_light(self) -> int:
        """The number of the light in the middle of the round one."""
        return int((safe_call(self.part("neopixel"), "companion_status", default={}) or {}).get("centre") or 0)

    def asked(self) -> Dict[str, Any]:
        """What a person chose for the face; the robot keeps it until somebody gives it back."""
        lights = safe_call(self.part("neopixel"), "companion_status", default={}) or {}
        eyes = safe_call(self.part("oled_faces"), "frame_snapshot", include_pixels=False, default={}) or {}
        return {"lights": bool(lights.get("asked_for")), "eyes": eyes.get("asked"), "mood": str(eyes.get("mood") or "")}

    def eyes(self) -> Optional[str]:
        """The dots of the eye display, None while it is off."""
        frame = safe_call(self.part("oled_faces"), "frame_snapshot", default={}) or {}
        return None if frame.get("sleeping") else frame.get("frame_b64") or None

    # --- what it hears, says and sees ------------------------------------------------------------------------------

    def voice(self, now: float) -> Optional[float]:
        """How loud it speaks, None when it does not."""
        if self.part("speak") is None:
            return None
        from modules.voice.played_sound import played_sound

        level = played_sound().loudness(now)
        return None if level is None else round(level, 2)

    def microphone(self) -> Optional[float]:
        if self.part("speech") is None:
            return None
        from modules.voice.audio_router import get_audio_router

        return _number(get_audio_router().get_stats().get("level"))

    def called(self) -> bool:
        return bool(getattr(getattr(self.part("speech"), "ears", None), "called", False))

    def heard_from(self, now: float) -> Optional[float]:
        """The side a sound came from, to the left in degrees."""
        speech = self.part("speech")
        angle, at = _number(getattr(speech, "last_angle", None)), _number(getattr(speech, "last_angle_ts", None))
        return -angle if angle is not None and at is not None and now - at < _HEARD_FOR_S else None

    def people(self, now: float) -> List[Dict[str, Any]]:
        gaze = getattr(self.part("vlm_bridge"), "soft_gaze", None)
        seen = safe_call(gaze, "people", now, default=[]) or []
        return [{"name": one["name"], "at": round(_CENTER - one["pan"], 1)} for one in seen if isinstance(one, dict)]

    def follows(self) -> bool:
        status = safe_call(self.part("vlm_bridge"), "follow_status", default={}) or {}
        return bool(isinstance(status, Mapping) and status.get("active"))

    def plays(self) -> str:
        """The dance or trick it is doing."""
        return str((safe_call(self.part("animate"), "status", default={}) or {}).get("title") or "")

    def looks_for(self) -> str:
        return str(getattr(self.finder, "looking_for", "") or "")


def _what_it_does(robot: Robot, now: float, fast: Mapping[str, Any]) -> Tuple[str, str]:
    turn = robot.story.current()
    if robot.stopped():
        return "dur", "Motorlar ve servolar kapalı."
    if fast["voice"] is not None:
        return "konusuyor", f"“{robot.story.saying}”" if robot.story.saying else "Ses çalıyor."
    if fast["looks_for"]:
        return "ariyor", f"Aranan: {fast['looks_for']}. Başını çevirip bakıyor."
    if fast["drive"] or fast["turn"]:
        way = "İleri gidiyor" if fast["drive"] > 0 else "Geri gidiyor" if fast["drive"] < 0 else "Dönüyor"
        return "yuruyor", way + (f", önü {_comma(fast['sonar'])} cm boş." if fast["sonar"] is not None else ".")
    if robot.called():
        return "dinliyor", "Sizi dinliyor."
    show = robot.plays()
    if show:
        return "oynuyor", f"{show}."
    if turn is not None:
        return "dusunuyor", f"{turn.steps[-1]['text']}." if turn.steps else f"“{turn.you}”"
    if robot.brain_state.get("is_sleeping"):
        return "uyuyor", "Dinleniyor. Adını söyleyince uyanır."
    people = fast["people"]
    if people:
        who = ", ".join(one["name"] for one in people if one["name"])
        line = f"Karşısında: {who}." if who else f"Karşısında {len(people)} kişi var."
        return ("takip" if robot.follows() else "bakiyor"), line
    waits = getattr(getattr(robot.part("speech"), "ears", None), "needs_wakeword", False)
    return "bosta", "Adının söylenmesini bekliyor." if waits else "Bir şey söylemenizi bekliyor."


def fast_picture(robot: Robot, now: float) -> Dict[str, Any]:
    orders = robot.orders()
    pan, tilt = robot.head(now, orders)
    ear_left, ear_right = robot.ears()
    world = robot.world
    lights = safe_call(robot.part("neopixel"), "frame_snapshot", default={}) or {}
    picture: Dict[str, Any] = {
        "at": round(now, 3), "pan": pan, "tilt": tilt, "earL": ear_left, "earR": ear_right,
        "pitch": _number(world.get("imu_pitch")), "roll": _number(world.get("imu_roll")),
        "drive": round(orders.get("drive", 0.0) / _FULL_SPEED, 2), "turn": round(-orders.get("turn", 0.0) / _FULL_SPEED, 2),
        "lasers": orders.get("lasers") or [False, False], "lcd": orders.get("lcd"),
        "sonar": robot.sonar_cm(), "voice": robot.voice(now), "mic": robot.microphone(),
        "heard": robot.heard_from(now), "people": robot.people(now), "looks_for": robot.looks_for(),
        "leds": lights.get("leds") or None,
    }
    state, line = _what_it_does(robot, now, picture)
    word, module = _STATES[state]
    return {**picture, "state": state, "word": word, "module": module, "line": line}


# --- once a second -------------------------------------------------------------------------------------------------


def _module_lines(robot: Robot, fast: Mapping[str, Any], body: Mapping[str, Mapping[str, str]]) -> Dict[str, Dict[str, Any]]:
    """One short sentence for each module, how busy it is (0 to 1) and whether something is wrong with it."""
    turn, state, gone = robot.story.current(), fast["state"], robot.story.model_is_gone
    persona = safe_call(robot.part("agent_core"), "get_persona_state", default={}) or {}
    missing = {part for part, item in body.items() if item["state"] in (MISSING, SIMULATED)}
    lights = fast["leds"] or []
    brightness = max((max(led) for led in lights), default=0) / 255.0
    steps = {step["module"] for step in turn.steps if step["s"] is None} if turn is not None else set()
    heard = "mikrofon yok" if "speech" in missing else "dinliyor" if state == "dinliyor" else "adını bekliyor"
    people = len(fast["people"])
    seen = "kamera yok" if "camera" in missing else f"{people} kişi" if people else "kimse yok"
    face = [name for part, name in (("oled_faces", "ekran"), ("neopixel", "ışık")) if part in missing]
    rolls = bool(fast["drive"] or fast["turn"])
    lines = {
        "duyma": (heard, fast["mic"] or 0.0, "speech" in missing),
        "beyin": ("cevap hazırlıyor" if turn is not None else "modele ulaşılamıyor" if gone else
                  ", ".join(filter(None, ("hazır", persona.get("display_name")))), 1.0 if turn is not None else 0.0, gone),
        "ses": ("konuşuyor" if fast["voice"] is not None else "hoparlör yok" if "speak" in missing else "hazır",
                fast["voice"] or 0.0, "speak" in missing),
        "hafiza": ("arıyor" if "hafiza" in steps else "hazır", 1.0 if "hafiza" in steps else 0.0, False),
        "gorme": (f"arıyor: {fast['looks_for']}" if fast["looks_for"] else seen,
                  1.0 if fast["looks_for"] else min(1.0, people * 0.5), "camera" in missing),
        "yuz": (f"{' ve '.join(face)} yok" if face else "çalışıyor", brightness, bool(face)),
        "hareket": ("kart bağlı değil" if "arduino" in missing else "durduruldu" if state == "dur" else
                    "paletler çalışıyor" if rolls else "hazır", 1.0 if rolls else 0.0, "arduino" in missing),
        "otonomi": ("uyuyor" if state == "uyuyor" else "kendi hâlinde" if state == "bosta" else "bekliyor",
                    0.0, False),
    }
    return {name: {"text": text, "busy": round(busy, 2), "trouble": trouble} for name, (text, busy, trouble) in lines.items()}


def _needs(robot: Robot) -> List[Dict[str, Any]]:
    needs = robot.brain_state.get("living_needs")
    scores = needs.get("scores") if isinstance(needs, Mapping) else None
    if not isinstance(scores, Mapping):
        return []
    return [{"name": name, "value": _number(scores[key])} for key, name in _NEEDS if _number(scores.get(key)) is not None]


def _said(item: Optional[Mapping[str, str]], working: str) -> str:
    state = (item or {}).get("state", OFF)
    return {REAL: working, SIMULATED: "yok", MISSING: "yok", OFF: "kapalı"}[state]


_NOT_INSTALLED = re.compile(r"No module named '([\w.]+)'")
_NO_DEVICE = re.compile(r"No such file or directory: '(/dev/[\w./-]+)'")


def _reason(item: Mapping[str, str]) -> str:
    """Why a part is missing; a missing driver package or connection in plain words."""
    detail = str(item.get("detail") or "")
    for pattern, what in ((_NOT_INSTALLED, "sürücüsü"), (_NO_DEVICE, "bağlantısı")):
        if found := pattern.search(detail):
            return f"{what} bu bilgisayarda yok ({found.group(1)})"
    return detail


def _last_card(board: Any) -> Optional[Dict[str, Any]]:
    """The card that was read last and whether it is the owner's: "yes", "no", or "none" when no card was ever taught."""
    seen = safe_call(board, "get_last_rfid", default=None) or {}
    if not seen.get("uid"):
        return None
    answer = safe_call(board, "authorize_rfid", seen["uid"], default={}) or {}
    known = "yes" if answer.get("authorized") else "none" if answer.get("reason") == "no_allowed_uids" else "no"
    return {"uid": str(seen["uid"]), "at": _number(seen.get("seen_at")), "known": known}


def _battery(world: Mapping[str, Any]) -> str:
    level = _number(world.get("battery_percent"))
    return f"pil %{_comma(level)}" if level is not None else "prize takılı" if world.get("power_source") == "adapter" else ""


def _parts(robot: Robot, fast: Mapping[str, Any], body: Mapping[str, Mapping[str, str]]) -> Dict[str, Dict[str, Any]]:
    """The parts inside the robot: what they measure or do now, and `ok` False where something is missing."""
    host, board = read_cached_host_metrics(), body.get("arduino")
    eyes = safe_call(robot.part("oled_faces"), "frame_snapshot", include_pixels=False, default={}) or {}
    card, remote = _last_card(robot.part("arduino")), safe_call(robot.part("arduino"), "get_last_ir", default=None)
    power = (safe_call(robot.part("neopixel"), "frame_snapshot", default={}) or {}).get("power") or {}
    fan, warmest = robot.orders().get("fan"), _number(robot.world.get("body_temp_c"))

    def degrees(*names: str) -> str:
        values = [fast[name] for name in names]
        return " ve ".join(f"{_comma(value)}°" for value in values) if None not in values else "veri yok"

    def on_board(text: str) -> Dict[str, Any]:
        there = (board or {}).get("state") == REAL
        return {"value": text if there or text != "veri yok" else "kart yok", "ok": there}

    def of(part: str, text: str) -> Dict[str, Any]:
        item = body.get(part)
        return {"value": _said(item, text), "ok": (item or {}).get("state") == REAL, "why": _reason(item or {})}

    used, memory = host.get("cpu_pct"), host.get("mem_used_mb")
    computer = [f"işlemci %{_comma(used)}" if used is not None else "",
                f"bellek {_comma(memory / 1024, 1)} / {_comma((host.get('mem_total_mb') or 0) / 1024)} GB" if memory else ""]
    lcd = next((line.strip() for line in fast["lcd"] or [] if line.strip()), "")
    milliamps = power.get("estimated_ma")
    return {
        "brows": {**of("neopixel", "yanıyor" if any(any(led) for led in fast["leds"] or []) else "sönük"),
                  "detail": f"yaklaşık {_comma(milliamps)} mA" if milliamps is not None else ""},
        "eyes": of("oled_faces", MOODS.get(str(eyes.get("mood")), str(eyes.get("mood") or "açık"))),
        "camera": of("camera", "açık"),
        "pi": {"value": f"{_comma(host['cpu_temp_c'])} °C" if host.get("cpu_temp_c") is not None else "çalışıyor", "ok": True,
               "detail": ", ".join(text for text in computer if text), "share": None if used is None else used / 100.0},
        "rfid": {**on_board("kart okundu" if card else "veri yok" if robot.has_board() is False else "kart bekliyor"), "card": card},
        "sonar": on_board(f"{_comma(fast['sonar'])} cm" if fast["sonar"] is not None else "veri yok"),
        "lasers": on_board("yanıyor" if any(fast["lasers"]) else "kapalı"),
        "ears": {**of("piservo", degrees("earL", "earR")), "value": degrees("earL", "earR")},
        "pan": on_board(degrees("pan")), "tilt": on_board(degrees("tilt")),
        "ir": {**on_board("kumanda bekliyor"),
               "key": {"name": remote["key"], "at": _number(remote["seen_at"])} if remote else None},
        "fan": {**on_board(_FAN.get(fan, f"%{fan}")), "set": fan,
                "detail": f"içerisi en çok {_comma(warmest)} °C" if warmest is not None else ""},
        "board": {**of("arduino", "bağlı"), "detail": _battery(robot.world)}, "lcd": on_board(lcd or "kendi menüsü"),
        "tracks": on_board("durduruldu" if fast["state"] == "dur" else "çalışıyor" if fast["drive"] or fast["turn"] else "duruyor"),
    }


def slow_picture(robot: Robot, fast: Mapping[str, Any], gateway_cfg: Mapping[str, Any]) -> Dict[str, Any]:
    body = {item["part"]: item for item in body_parts(dict(robot.started), dict(gateway_cfg))}
    host = read_cached_host_metrics()
    return {
        "host": {name: host.get(name) for name in _HOST},
        "lines": _module_lines(robot, fast, body), "needs": _needs(robot), "parts": _parts(robot, fast, body),
        "asked": robot.asked(), "board": (body.get("arduino") or {}).get("state") == REAL,
        "camera": (body.get("camera") or {}).get("state") == REAL,
    }


class StageFeed:
    """The pictures for one open page; it remembers what this page has already got."""

    def __init__(self, started: Mapping[str, Any], cfg: Mapping[str, Any], story: Optional[Story] = None) -> None:
        self.robot = Robot(started, story)
        self._slow_every_s, self._slow_due = float(cfg["slow_every_s"]), 0.0
        self._control = {"drive": dict(cfg["drive"]), "centre": self.robot.middle_light(), **self.robot.reach()}
        self._gateway_cfg = load_gateway_config()
        self._rev = 0
        self._sent: Dict[str, Any] = {}

    def picture(self, now: Optional[float] = None) -> Dict[str, Any]:
        """Everything the first time, after that only what is different."""
        moment = time.time() if now is None else now
        out = fast_picture(self.robot, moment)
        out["eyes"], out["modules"], out["control"] = self.robot.eyes(), modules(), self._control
        if moment >= self._slow_due:
            self._slow_due = moment + self._slow_every_s
            out["slow"] = slow_picture(self.robot, out, self._gateway_cfg)
        news = {key: value for key, value in out.items() if key not in self._sent or self._sent[key] != value}
        self._sent.update(news)
        self._rev, events = self.robot.story.since(self._rev)
        return {**news, "story": events} if events else news


__all__ = ["Robot", "StageFeed", "fast_picture", "slow_picture"]
