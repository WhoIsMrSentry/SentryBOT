"""Integration and security tests for the offline LAN Web Operations Console."""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import modules.gateway.xGatewayService as gw_service
from modules.runtime_console.api.router import get_router
from modules.runtime_console.services import web_snapshot

WEB = Path(web_snapshot.__file__).resolve().parents[1] / "web"


def _make_started():
    arduino = MagicMock()
    arduino._esp_mode = True
    arduino.get_firmware_info.return_value = {"checked": True, "fw_ver": "5.2.0", "compatible": True}
    arduino.get_metrics.return_value = {"tx_count": 12, "rx_count": 11, "acks_sent": 4}
    arduino.get_last_rfid.return_value = None
    arduino.request.return_value = {"ok": True}
    arduino.watchdog = MagicMock()
    arduino.watchdog.status.return_value = {"enabled": True, "tripped": False}

    neopixel = MagicMock()
    neopixel.frame_snapshot.return_value = {
        "num_leds": 23,
        "leds": [[255, 0, 128]] + [[0, 200, 255]] * 22,
        "active_animation": "RAINBOW",
        "animation_generation": 3,
        "power": {"estimated_ma": 240},
        "companion": {"mode": "off"},
        "segments": [],
    }
    neopixel.list_presets.return_value = {"night": {"jewel": "blue"}}

    oled = MagicMock()
    oled.frame_snapshot.return_value = {
        "ok": True,
        "has_display": True,
        "width": 128,
        "height": 64,
        "mood": "curious",
        "activity": "idle",
        "vibe": False,
        "subtitle": "",
        "dimmed": False,
        "sleeping": False,
        "last_sent": None,
        "frame_b64": "",
    }

    piservo = MagicMock()
    piservo.status.return_value = {"ok": True, "left": 70.0, "right": 72.0, "backend": "sim"}

    state_mgr = MagicMock()
    state_mgr.get.return_value = {"operational": "active", "location": "calisma_masasi", "estop": False}

    return {
        "arduino": arduino,
        "neopixel": neopixel,
        "oled_faces": oled,
        "piservo": piservo,
        "state_manager": state_mgr,
    }


def _client():
    app = FastAPI()
    app.include_router(get_router(_make_started()))
    return TestClient(app)


@pytest.mark.parametrize(("page", "assets"), [
    ("/console", ("stage.css", "js/main.js")),
    ("/console/classic", ("console.css", "faceplate.js", "app.js")),
])
def test_a_page_and_the_files_it_names(page, assets):
    client = _client()
    text = client.get(page).text
    assert "SentryBOT V5" in text
    for asset in assets:
        assert f'"/console/static/{asset}"' in text
        assert len(client.get(f"/console/static/{asset}").text) > 100, asset


def test_the_scripts_import_files_that_exist_and_the_page_loads_nothing_from_elsewhere():
    imports = [
        (script, name) for script in WEB.glob("js/*.js")
        for name in re.findall(r"""(?:from|import)\s*\(?["'](\.[^"']+)["']""", script.read_text(encoding="utf-8"))
    ]
    assert imports and all((script.parent / name).is_file() for script, name in imports)
    for path in (WEB / "index.html", WEB / "stage.css", *WEB.glob("js/*.js")):  # the robot may have no internet
        assert not re.search(r"""(?:src|href|url|from|fetch)\W{1,3}https?://""", path.read_text(encoding="utf-8")), path


@pytest.mark.parametrize(("file", "kind"), [
    ("js/main.js", "text/javascript"), ("stage.css", "text/css"), ("lib/three.min.js", "text/javascript"),
    ("model/robot.glb", "model/gltf-binary"), ("model/rig.json", "application/json"),
])
def test_a_file_has_its_kind_and_is_sent_once(file, kind):
    client = _client()
    first = client.get(f"/console/static/{file}")
    assert first.status_code == 200 and first.headers["content-type"].startswith(kind)
    again = client.get(f"/console/static/{file}", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_nothing_outside_the_web_folder_is_sent():
    client = _client()
    assert client.get("/console/static/..%2Fapi%2Frouter.py").status_code == 403
    assert client.get("/console/static/missing.js").status_code == 404


def test_a_hand_on_the_head_comes_before_the_robots_own_looks():
    from modules.arduino_serial.head_arbiter_integration import HeadArbiterTransportWrapper
    from modules.vlm_bridge.services.head_control_arbiter import HeadControlArbiter

    started, arbiter = _make_started(), HeadControlArbiter({"max_rate_hz": 1000.0})
    started["vlm_bridge"] = SimpleNamespace(head_arbiter=arbiter)
    answer = web_snapshot.dispatch_hardware_action(started, {"action": "track", "head_pan": 60, "head_tilt": 90, "wait": False})
    assert answer["ok"] is True and started["arduino"].send.call_args.kwargs["source"] == "manual"
    head = HeadArbiterTransportWrapper(head_arbiter=arbiter)
    look = {"cmd": "track", "head_pan": 120, "head_tilt": 90}
    assert head.check_and_wrap(look, source="vision_follow").allowed is False
    assert head.check_and_wrap(look, source="manual").allowed is True


def test_the_gauges_show_what_was_measured_and_the_switches_what_is_set():
    started = _make_started()
    started["arduino"].last_orders = SimpleNamespace(now=lambda: {"avoid": True, "liveliness": None})
    world = {"distance_front_cm": 84.0, "body_temp_c": 36.4}
    profiles = {"active": "normal", "profiles": {"fast": {}, "normal": {}, "thorough": {}}}
    started["agent_core"] = SimpleNamespace(
        world_state=SimpleNamespace(get_state=lambda: world), config={"realtime_profile": profiles}, persona_manager=None)
    snap = web_snapshot.build_console_snapshot(started, include_static=True)
    shown = snap["hardware"]["telemetry"]
    assert (shown["temp_c"], shown["sonar_cm"]) == (36.4, 84.0)
    assert (shown["avoid_enabled"], shown["liveliness_enabled"]) == (True, None)
    assert _find(snap, "profile") == {"active": "normal", "modes": ["fast", "normal", "thorough"]}


def _find(tree, name):
    """The first value with this name, however deep."""
    if not isinstance(tree, dict):
        return None
    return tree[name] if name in tree else next(filter(None, (_find(below, name) for below in tree.values())), None)


def test_snapshot_sse_stream_and_hardware_contract_dispatch():
    started = _make_started()
    app = FastAPI()
    app.include_router(get_router(started))
    client = TestClient(app)

    snap_resp = client.get("/runtime_console/snapshot?static=true")
    assert snap_resp.status_code == 200
    snap = snap_resp.json()
    assert snap["ok"] is True
    assert snap["neopixel"]["num_leds"] == 23
    assert snap["hardware"]["ears"]["left"] == 70.0
    assert snap["state"]["operational"] == "active"

    # SSE stream delivers an on-demand event frame
    sse_resp = client.get("/runtime_console/stream?hz=10&max_frames=1")
    assert sse_resp.status_code == 200
    assert "text/event-stream" in sse_resp.headers["content-type"]
    assert "event: snapshot" in sse_resp.text
    assert "calisma_masasi" in sse_resp.text

    # Contract-validated hardware actions
    r_stand = client.post("/runtime_console/hardware/action", json={"action": "stand"})
    assert r_stand.status_code == 200
    assert r_stand.json()["payload"] == {"cmd": "stand"}

    r_avoid = client.post("/runtime_console/hardware/action", json={"action": "avoid", "enable": True})
    assert r_avoid.status_code == 200
    assert r_avoid.json()["payload"] == {"cmd": "avoid", "enable": True}

    r_ir = client.post("/runtime_console/hardware/action", json={"action": "ir_key", "key": "menu"})
    assert r_ir.status_code == 200
    assert r_ir.json()["payload"] == {"cmd": "ir_key", "key": "MENU"}

    r_fan = client.post("/runtime_console/hardware/action", json={"action": "fan", "duty": 50})
    assert r_fan.json()["payload"] == {"cmd": "fan", "duty": 50}

    r_lcd = client.post("/runtime_console/hardware/action", json={"action": "lcd", "l1": "Sentry", "overlay": True})
    assert r_lcd.status_code == 200
    assert r_lcd.json()["payload"]["cmd"] == "lcd"

    r_estop = client.post("/runtime_console/hardware/action", json={"action": "estop"})
    assert r_estop.status_code == 200
    started["arduino"].send.assert_called_with({"cmd": "estop"}, source="runtime_console", bypass_arbiter=True)

    # Arming waits for the board, which refuses while the button is still pressed.
    started["arduino"].request.return_value = {"ok": False, "err": "estop_button_pressed"}
    r_clear = client.post("/runtime_console/hardware/action", json={"action": "estop_clear", "wait": False}).json()
    assert r_clear["ok"] is False and "düğmesi basılı" in r_clear["error"]
    started["arduino"].request.return_value = {"ok": True}

    r_wd = client.post("/runtime_console/hardware/action", json={"action": "watchdog_reset"})
    assert r_wd.status_code == 200
    started["arduino"].watchdog.reset_trip.assert_called_once()

    assert client.post("/runtime_console/hardware/action", json={"action": "ir_key", "key": "   "}).status_code == 400
    assert client.post("/runtime_console/hardware/action", json={"action": "unsupported"}).status_code == 400


def test_console_token_and_gateway_lan_security(monkeypatch):
    started = _make_started()
    app = FastAPI()
    app.include_router(get_router(started))
    client = TestClient(app)

    monkeypatch.setenv("SENTRYBOT_RUNTIME_CONSOLE_TOKEN", "con-tok-99")
    refused = client.get("/runtime_console/snapshot")
    assert refused.status_code == 401 and refused.json()["detail"]  # web/js/api.js tells the two keys apart by this
    assert client.get("/runtime_console/stream?max_frames=1").status_code == 401
    assert client.post("/runtime_console/hardware/action", json={"action": "home"}).status_code == 401
    assert client.get("/runtime_console/snapshot", headers={"X-Auth-Token": "con-tok-99"}).status_code == 200
    assert client.get("/runtime_console/stream?max_frames=1&token=con-tok-99").status_code == 200

    # Gateway security: real default config must protect /runtime_console and exempt healthz.
    from modules.gateway.config_loader import load_config as load_gw_config
    from modules.gateway.services.bootstrap_ops import _include_runtime_console

    real_gw_cfg = load_gw_config()
    assert real_gw_cfg["security"]["open_get_prefixes"] == ["/console"]
    assert "/runtime_console/healthz" in real_gw_cfg["security"]["exempt_prefixes"]

    monkeypatch.delenv("SENTRYBOT_RUNTIME_CONSOLE_TOKEN", raising=False)
    gw_cfg = {
        "include": {"runtime_console": True},
        "server": {"host": "0.0.0.0", "port": 8080},
        "security": {
            "enabled": True,
            "trust_loopback": True,
            "api_keys": ["gw-lan-key"],
            "admin_keys": [],
            "exempt_prefixes": list(real_gw_cfg["security"]["exempt_prefixes"]),
            "admin_write_prefixes": ["/config"],
            "open_get_prefixes": list(real_gw_cfg["security"]["open_get_prefixes"]),
        },
    }
    monkeypatch.setattr(gw_service, "load_config", lambda config_path=None: gw_cfg)
    gw_app = gw_service.create_app()
    gw_started: dict = dict(started)
    _include_runtime_console(gw_app, gw_started)

    remote = TestClient(gw_app, client=("192.168.1.55", 50000))
    assert remote.get("/console").status_code == 200
    assert remote.get("/runtime_console/healthz").status_code == 200
    refused = remote.get("/runtime_console/snapshot")
    assert refused.status_code == 401 and "detail" not in refused.json()
    assert "SENTRY_API_KEY=" in remote.get("/console").text  # the page says where the key is found
    asked = remote.post("/config/anything", headers={"X-API-Key": "gw-lan-key"}, json={})
    assert asked.status_code == 403 and asked.json()["error"] == "admin_required"
    assert remote.get("/runtime_console/snapshot?api_key=gw-lan-key").status_code == 200
    assert remote.post("/runtime_console/hardware/action", json={"action": "home"}).status_code == 401
    assert remote.post(
        "/runtime_console/hardware/action",
        headers={"X-API-Key": "gw-lan-key"},
        json={"action": "home"},
    ).status_code == 200

    loopback = TestClient(gw_app, client=("127.0.0.1", 50000))
    assert loopback.get("/runtime_console/snapshot").status_code == 200


def test_host_metrics_cache_throttles_os_polling(monkeypatch):
    calls = {"cpu": 0}

    def fake_cpu(interval=None):
        calls["cpu"] += 1
        return 12.5

    monkeypatch.setattr(web_snapshot, "_HOST_CACHE_TS", 0.0)
    monkeypatch.setattr(web_snapshot, "_HOST_CACHE_DATA", {})
    if web_snapshot.psutil is not None:
        monkeypatch.setattr(web_snapshot.psutil, "cpu_percent", fake_cpu)
        web_snapshot.read_cached_host_metrics()
        web_snapshot.read_cached_host_metrics()
        assert calls["cpu"] == 1


@pytest.mark.parametrize("trouble, status, said", [
    (ConnectionError("HTTPConnectionPool(host='sentrybot-2.local'): Max retries exceeded"), 503, "Ana karta ulaşılamıyor."),
    (TimeoutError("timed out"), 503, "Ana karta ulaşılamıyor."),
    (RuntimeError("ESP bridge paused (unreachable); retry in 65s"), 503, "Ana karta ulaşılamıyor."),
    (RuntimeError("Head movement denied by arbiter: owner_follow"), 409, "Robot başını şu anda başka bir iş için tutuyor."),
])
def test_an_order_that_did_not_reach_the_board_says_so(trouble, status, said):
    """Without the board the stop button got "Internal Server Error"."""
    arduino = MagicMock()
    arduino.send.side_effect = arduino.request.side_effect = trouble
    app = FastAPI()
    app.include_router(get_router(started={"arduino": arduino}))
    with TestClient(app) as client:
        for order in ({"action": "estop", "wait": False}, {"action": "estop_clear"}):
            answer = client.post("/runtime_console/hardware/action", json=order)
            assert (answer.status_code, answer.json()["detail"]) == (status, said)
