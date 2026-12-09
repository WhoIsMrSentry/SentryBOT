from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.agent_core.services.memory import EpisodicMemory
from modules.agent_core.services.safety_filter import ActionSafetyFilter
from modules.agent_core.services.slam import TopologicalMap
from modules.agent_core.services.system1_rules import classify
from modules.agent_core.services.tools import ToolRegistry
from modules.agent_core.services.tools.tool_schemas import get_all_tool_definitions
from modules.agent_core.services.tri_layer import TriLayerRouter, build_subagent_profiles
from modules.agent_core.services.world_state import WorldState


def test_display_tools_registered_in_schemas_and_registry() -> None:
    names = [d["function"]["name"] for d in get_all_tool_definitions()]
    assert "generate_display_image" in names
    assert "get_display_status" in names

    reg = ToolRegistry(
        MagicMock(),
        EpisodicMemory(":memory:"),
        TopologicalMap.__new__(TopologicalMap),
        WorldState(),
        ActionSafetyFilter(),
    )
    try:
        assert "generate_display_image" in reg.tools
        assert "get_display_status" in reg.tools
    finally:
        reg.close()


def test_display_tools_execute_via_gateway_http(monkeypatch) -> None:
    reg = ToolRegistry(
        MagicMock(),
        EpisodicMemory(":memory:"),
        TopologicalMap.__new__(TopologicalMap),
        WorldState(),
        ActionSafetyFilter(),
    )
    try:
        monkeypatch.setattr(
            reg._http,
            "post",
            MagicMock(
                return_value=SimpleNamespace(
                    status_code=200,
                    content=b"{}",
                    json=lambda: {"ok": True, "job": {"job_id": "abc123", "status": "queued"}},
                )
            ),
        )
        out = reg.execute("generate_display_image", {"prompt": "fırtınada siberpunk kale", "aspect_ratio": "16:9"})
        assert "abc123" in out
        assert "asynchronously" in out

        monkeypatch.setattr(
            reg._http,
            "get",
            MagicMock(
                return_value=SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "ok": True,
                        "job": {"job_id": "abc123", "status": "generating", "stage": "generating", "progress": 0.5},
                    },
                )
            ),
        )
        st = reg.execute("get_display_status", {"job_id": "abc123"})
        assert "progress=50%" in st
        assert "generating" in st
    finally:
        reg.close()


def test_tri_layer_routes_draw_requests_without_breaking_camera_queries() -> None:
    profiles = build_subagent_profiles()
    assert "display" in profiles
    assert {"generate_display_image", "get_display_status"} <= set(profiles["display"].allowed_tools)

    router = TriLayerRouter(profiles=profiles, max_subagents=2, default_modules=("autonomy", "agent_core"))
    routed_draw = router.route("bana yağmurlu bir siberpunk İstanbul görseli oluştur ve ekranda göster")
    assert "display" in routed_draw

    # Existing camera queries must continue routing to camera/vlm_bridge, not display.
    cam_dec = classify("şuan ekranda ne görüyorsun")
    assert cam_dec is not None
    assert cam_dec.target_module == "camera"
    assert cam_dec.suggested_tool == "ask_vlm_about_scene"
