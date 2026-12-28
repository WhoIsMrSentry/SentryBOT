from __future__ import annotations

import logging
from functools import partial
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI

from modules.common.failure_log import note_failure

from .bootstrap_config import (
    _agent_section,
    _camera_hardware_available,
    _merge_with_agent_section,
    _should_autostart_services,
    mount_module_stub,
)

logger = logging.getLogger("gateway.bootstrap.ai")


def make_track_callback(ardu: Any) -> Callable[[float, float], Any]:
    """Sender for moves the head arbiter has already approved, so the transport must not ask it again."""

    def _track(head_pan: float, head_tilt: float) -> Any:
        return ardu.track(head_pan=float(head_pan), head_tilt=float(head_tilt), bypass_arbiter=True)

    return _track


def _include_vlm_bridge(app: FastAPI, started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    from modules.vlm_bridge.config_loader import load_config as load_vlm_cfg  # type: ignore
    from modules.vlm_bridge.services.processor import VisionProcessor  # type: ignore
    from modules.vlm_bridge.api.router import get_router as get_vlm_router  # type: ignore

    vcfg = load_vlm_cfg(None)
    processor = VisionProcessor(vcfg)
    cam_hw = _camera_hardware_available(cfg)
    cam_svc = started.get("camera")
    if cam_hw and cam_svc is not None:
        if isinstance(cam_svc, dict) and cam_svc.get("kind") == "stub":
            cam_hw = False
        elif _should_autostart_services() and hasattr(cam_svc, "running") and not getattr(cam_svc, "running", False):
            cam_hw = False
    if hasattr(processor, "set_camera_hardware_available"):
        processor.set_camera_hardware_available(cam_hw)
    if getattr(cam_svc, "stands_still", False) is True:  # the webcam of a PC does not turn with the head
        processor._follow_cfg["camera_on_head"] = False
    ardu = started.get("arduino")
    if ardu is not None and hasattr(processor, "set_track_callback") and hasattr(ardu, "track"):

        processor.set_track_callback(make_track_callback(ardu))

    if _should_autostart_services():
        vision_cfg = vcfg.get("vision", {}) if isinstance(vcfg.get("vision", {}), dict) else {}
        mode = str(vision_cfg.get("processing_mode", "remote")).strip().lower()
        hybrid = bool(vision_cfg.get("hybrid_local_capture", False))
        if cam_hw and (mode == "local" or hybrid):
            try:
                processor.start_stream_processing()
            except Exception as exc:
                logger.warning("vlm_bridge stream start skipped: %s", exc)
        else:
            logger.info("vlm_bridge stream skipped (camera off or remote-only mode)")
    if getattr(processor, "head_arbiter", None) is not None:
        previous = started.get("head_arbiter")
        started["head_arbiter"] = processor.head_arbiter
        # R1 single-instance invariant: when the processor's configured
        # instance becomes the canonical one, rebuild the transport wrapper
        # that still holds the earlier bare instance.
        if previous is not None and previous is not processor.head_arbiter:
            arduino = started.get("arduino")
            if arduino is not None and hasattr(arduino, "set_head_arbiter"):
                try:
                    arduino.set_head_arbiter(processor.head_arbiter)
                    logger.info("head_arbiter single-instance: transport re-bound to processor instance")
                except Exception as exc:
                    logger.warning("head_arbiter transport re-bind failed: %s", exc)
    elif started.get("head_arbiter") is not None:
        processor.head_arbiter = started["head_arbiter"]
    started["vlm_bridge"] = processor
    try:
        app.include_router(
            get_vlm_router(
                processor,
                started.get("arduino"),
                gateway_base_url=str(started.get("gateway_base_url", "")),
            )
        )
    except Exception:
        pass
    logger.info("module vlm_bridge mounted")


def _include_interactions(app: FastAPI, started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    from modules.expression.interactions.api.router import get_router as get_inter_router  # type: ignore
    from modules.expression.interactions.config_loader import load_config as load_inter_cfg  # type: ignore
    from modules.expression.interactions.services.engine import InteractionEngine  # type: ignore
    from modules.gateway.url import gateway_url, rewrite_loopback_urls  # type: ignore

    base = str(started.get("gateway_base_url", "http://127.0.0.1:8080"))
    raw_inter_cfg = load_inter_cfg(None, overrides=_agent_section("interactions") or None)
    arduino_mounted = started.get("arduino") is not None and not (
        isinstance(started.get("arduino"), dict) and started["arduino"].get("kind") == "stub"
    )
    if not arduino_mounted:
        mon = raw_inter_cfg.get("monitor")
        if isinstance(mon, dict) and mon.get("arduino") is not None:
            ard_mon = mon.get("arduino")
            raw_url = str(ard_mon.get("url", "") if isinstance(ard_mon, dict) else "").strip()
            norm_base = base.rstrip("/")
            if not raw_url or raw_url.startswith("@gateway") or (norm_base and raw_url.startswith(norm_base)):
                mon["arduino"] = None
    icfg = rewrite_loopback_urls(raw_inter_cfg, base)
    icfg.setdefault("adapter", {})["http_base_url"] = gateway_url(base, "/neopixel")
    eng = InteractionEngine(
        icfg,
        neo_client=started.get("neopixel"),
        expression_arbiter=started.get("expression_arbiter"),
    )
    if not arduino_mounted:
        eng.set_state(arduino_connected=False)
    if _should_autostart_services():
        eng.start()
    else:
        logger.info("interactions auto-start skipped (autostart disabled)")
    started["interactions"] = eng
    app.include_router(get_inter_router(eng))


def _arduino_mounted(started: Dict[str, object]) -> bool:
    ardu = started.get("arduino")
    if ardu is None:
        return False
    if isinstance(ardu, dict) and ardu.get("kind") == "stub":
        return False
    return True


def _include_expression(app: FastAPI, started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    from modules.expression.api.router import get_router as get_expression_router  # type: ignore
    from modules.expression.config_loader import load_config as load_expression_cfg  # type: ignore
    from modules.expression.xExpressionService import xExpressionService  # type: ignore

    ecfg = _merge_with_agent_section(load_expression_cfg(None), "expression")
    adapters = ecfg.setdefault("adapters", {})
    if isinstance(adapters, dict):
        adapters["gateway_url"] = str(started.get("gateway_base_url", "http://127.0.0.1:8080"))
        if not _arduino_mounted(started):
            adapters.setdefault("head_enabled", False)
    svc = xExpressionService(config_overrides=ecfg)
    started["expression"] = svc
    router = get_expression_router(svc.engine, svc.output_bridge)
    if hasattr(router, "set_arbiter"):
        router.set_arbiter(svc.arbiter)
    app.include_router(router)

    interactions = started.get("interactions")
    if interactions is not None and hasattr(interactions, "register_event_handler"):
        try:
            interactions.register_event_handler(svc.on_interaction_event)
            logger.info("interactions -> semantic expression state bridge mounted")
        except Exception as exc:
            logger.warning("semantic expression bridge mount failed: %s", exc)

    logger.info("module expression mounted")


def _include_speak(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.gateway.url import gateway_url  # type: ignore
    from modules.voice.speak.xSpeakService import SpeakService  # type: ignore
    from modules.voice.speak.api.router import get_router as get_speak_router  # type: ignore

    base = str(started.get("gateway_base_url", "http://127.0.0.1:8080"))
    svc = SpeakService()
    liveliness = svc.cfg.get("liveliness", {}) if isinstance(svc.cfg.get("liveliness", {}), dict) else {}
    liveliness["interactions_base_url"] = gateway_url(base, "/interactions")
    svc.cfg["liveliness"] = liveliness
    if not _arduino_mounted(started) and getattr(svc, "lcd_sync", None) is not None:
        raw_gw = str(getattr(svc.lcd_sync, "_raw_gateway_url", "") or "").strip()
        if not raw_gw or raw_gw.startswith("@gateway"):
            svc.lcd_sync.enabled = False
    started["speak"] = svc
    app.include_router(get_speak_router(svc))
    logger.info("module speak mounted")


def _include_speech(app: FastAPI, started: Dict[str, object]) -> None:
    import os
    from modules.voice.speech.xSpeechService import SpeechService  # type: ignore
    from modules.voice.speech.api import get_router as get_speech_router  # type: ignore

    svc = SpeechService()
    if started.get("head_arbiter") is not None and hasattr(svc, "attach_head_arbiter"):
        svc.attach_head_arbiter(started["head_arbiter"])
    started["speech"] = svc
    try:
        stt_status = svc.stt_status() if hasattr(svc, "stt_status") else {}
        if not stt_status.get("available", False):
            env_pc = str(os.environ.get("SENTRYBOT_PC_TEST") or os.environ.get("SENTRYBOT_PROFILE") or "")
            pc_test = env_pc.strip().lower() in {
                "1", "true", "yes", "pc", "pc-test", "test"
            }
            message = (
                "Speech/STT unavailable: SpeechRecognition backend error (%s); "
                "speech will not start after wakeword. Ensure 'SpeechRecognition' is installed."
            )
            reason = stt_status.get("reason", "speech_recognition unavailable")
            if pc_test:
                logger.warning("PC TEST: " + message, reason)
            else:
                logger.error(message, reason)
    except Exception as exc:
        logger.debug("speech stt status check failed: %s", exc)

    try:
        from modules.gateway import config_loader as _gw_cfg  # type: ignore

        gwcfg = _gw_cfg.load_config(None)
        speech_cfg = _merge_with_agent_section(gwcfg.get("speech", {}), "speech")
        if bool(speech_cfg.get("listening", False)) or bool(speech_cfg.get("auto_start", False)):
            svc.always_listening = True
            if _should_autostart_services():
                try:
                    svc.start_background()
                    logger.info("speech listening auto-started on boot")
                except Exception as exc:
                    logger.warning("speech auto-start failed: %s", exc)
    except Exception:
        pass
    app.include_router(get_speech_router(svc, gateway_base_url=str(started.get("gateway_base_url", ""))))
    logger.info("module speech mounted")


def _create_wakeword_offline_stub(started: Dict[str, object], app: FastAPI | None = None) -> bool:
    import os

    if (
        str(os.getenv("SENTRYBOT_NO_HARDWARE", "")).lower() in {"1", "true", "yes", "on"}
        or str(os.getenv("SENTRYBOT_SKIP_WAKEWORD_AUTOSTART", "")).lower() in {"1", "true", "yes", "on"}
    ):
        mount_module_stub(
            app,
            started,
            "wakeword",
            prefix="/wakeword",
            reason="hardware_disabled",
            mount_routes=app is not None,
            extra_started={"wakeword_handle": None},
        )
        logger.info("module wakeword mounted as no-hardware stub")
        return True
    return False


def _include_wakeword(app: FastAPI, started: Dict[str, object]) -> None:
    if _create_wakeword_offline_stub(started, app=app):
        return

    from modules.gateway.url import gateway_url  # type: ignore
    from modules.voice.wakeword.xWakewordService import WakewordService, WakewordActions  # type: ignore
    from modules.voice.wakeword.api import get_router as get_wakeword_router  # type: ignore

    base = str(started.get("gateway_base_url", "http://127.0.0.1:8080"))
    svc = WakewordService()
    actions = dict(svc.cfg.get("actions", {}) or {})
    actions.update({
        "speech_start_url": gateway_url(base, "/speech/start"),
        "speech_stop_url": gateway_url(base, "/speech/stop"),
        "speak_stop_url": gateway_url(base, "/speak/stop"),
        "agent_interrupt_url": gateway_url(base, "/agent/speech/interrupt"),
        "speech_last_url": gateway_url(base, "/speech/last"),
        "interactions_event_url": gateway_url(base, "/interactions/event"),
    })
    svc.actions = WakewordActions(actions)
    started["wakeword"] = svc
    started["_wakeword_autostart_pending"] = _should_autostart_services()
    app.include_router(get_wakeword_router(svc))
    logger.info("module wakeword mounted")


def _include_speaker_id(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.voice.speaker_id.xSpeakerIdService import get_default as get_speaker_id_default  # type: ignore

    svc = get_speaker_id_default()
    if svc is None:
        return
    started["speaker_id"] = svc
    try:
        from modules.voice.speaker_id.api.router import get_router as get_speaker_id_router  # type: ignore

        app.include_router(get_speaker_id_router(svc))
    except Exception as exc:
        logger.debug("speaker_id router mount skipped: %s", exc)
    logger.info("module speaker_id mounted")


def _include_ollama(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.ai_provider.api.router import get_router as get_ollama_router  # type: ignore

    from modules.ai_provider.config_loader import load_config as load_ollama_cfg  # type: ignore

    app.include_router(get_ollama_router(load_ollama_cfg(None)))
    started["ollama"] = {"kind": "router", "mounted": True, "ok": True}
    logger.info("module ollama mounted")


def _include_animate(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.expression.animate.xAnimateService import xAnimateService  # type: ignore
    from modules.expression.animate.api.router import get_router as get_anim_router  # type: ignore

    ardu = started.get("arduino")
    anim_overrides = _agent_section("animate") or None
    if ardu is None:
        logger.info("animate skipped: arduino module not mounted (no duplicate serial)")
        return
    anim = xAnimateService(serial=ardu, config_overrides=anim_overrides)
    if _should_autostart_services() and hasattr(anim, "start"):
        try:
            anim.start()
        except Exception as exc:
            logger.warning("animate service failed to start, running degraded: %s", exc)
    elif hasattr(anim, "start"):
        logger.info("animate auto-start skipped (autostart disabled)")
    started["animate"] = anim
    app.include_router(get_anim_router(anim))
    logger.info("module animate mounted")


def _autonomy_auto_start_enabled(autocfg: Dict[str, Any]) -> bool:
    """Return whether Gateway should start the AutonomyBrain loop on boot."""
    if not _should_autostart_services():
        return False

    if not isinstance(autocfg, dict):
        return True

    # Accept a few aliases so older configs can opt in/out without code changes.
    for key in ("auto_start", "autostart", "start_on_gateway_boot", "gateway_auto_start"):
        if key in autocfg:
            return bool(autocfg.get(key))

    runtime_cfg = autocfg.get("runtime", {}) if isinstance(autocfg.get("runtime"), dict) else {}
    for key in ("auto_start", "autostart", "start_on_gateway_boot", "gateway_auto_start"):
        if key in runtime_cfg:
            return bool(runtime_cfg.get(key))

    gateway_cfg = autocfg.get("gateway", {}) if isinstance(autocfg.get("gateway"), dict) else {}
    for key in ("auto_start", "autostart", "start_on_boot"):
        if key in gateway_cfg:
            return bool(gateway_cfg.get(key))

    # Match other Gateway-mounted services: auto-start unless global autostart is disabled.
    return True


def _include_autonomy(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.autonomy.config_loader import load_config as load_autonomy_cfg  # type: ignore
    from modules.autonomy.xAutonomyService import xAutonomyService  # type: ignore
    from modules.autonomy.api.router import get_router as get_autonomy_router  # type: ignore

    autocfg = _merge_with_agent_section(load_autonomy_cfg(None), "autonomy")
    svc = xAutonomyService(config_overrides=autocfg)
    started["autonomy"] = svc
    app.include_router(get_autonomy_router(svc))

    if _autonomy_auto_start_enabled(autocfg):
        try:
            svc.start()
            started["autonomy_started"] = True
            logger.info("module autonomy mounted and auto-started")
        except Exception as exc:
            started["autonomy_started"] = False
            logger.warning("autonomy auto-start failed: %s", exc)
    else:
        started["autonomy_started"] = False
        logger.info("module autonomy mounted (auto-start disabled)")


def _include_agent_core(app: FastAPI, started: Dict[str, object]) -> None:
    autonomy = started.get("autonomy")
    brain = getattr(autonomy, "brain", None) if autonomy is not None else None
    agent = getattr(brain, "agent", None) if brain is not None else None
    if agent is None:
        logger.info("agent_core mount skipped: no orchestrator found on autonomy.brain.agent")
        return
    from modules.agent_core.api.router import get_router as get_agent_router  # type: ignore

    started["agent_core"] = agent
    app.include_router(get_agent_router(agent))
    logger.info("module agent_core mounted")


def _include_oled_faces(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.visual_output.oled_faces.config_loader import load_config as load_oled_cfg  # type: ignore
    from modules.visual_output.oled_faces.xOledFacesService import xOledFacesService  # type: ignore
    from modules.visual_output.oled_faces.api.router import get_router as get_oled_faces_router  # type: ignore

    ocfg = _merge_with_agent_section(load_oled_cfg(None), "oled_faces")
    from modules.common.led_write_policy import get_shared_policy  # type: ignore

    svc = xOledFacesService(
        state_store=started.get("state_manager"),
        config_overrides=ocfg,
        expression_arbiter=get_shared_policy(),
    )
    try:
        svc.start()
    except Exception as exc:
        logger.warning("oled_faces failed to start, running degraded: %s", exc)

    started["oled_faces"] = svc
    app.include_router(get_oled_faces_router(svc))
    logger.info("module oled_faces mounted")


def _include_display(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.visual_output.display.config_loader import load_config as load_display_cfg  # type: ignore
    from modules.visual_output.display.xDisplayService import DisplayService  # type: ignore
    from modules.visual_output.display.api.router import get_router as get_display_router  # type: ignore

    dcfg = load_display_cfg(None, _agent_section("display"))
    svc = DisplayService(dcfg, state_store=started.get("state_manager"))

    def _on_image_ready(frame: Any, _job: Any) -> None:
        if not bool(svc.remote_cfg.get("speak_on_ready", True)):
            return
        agent = started.get("agent_core")
        arbiter = getattr(agent, "speech_arbiter", None) if agent is not None else None
        msg = "Görsel hazır, ekrana yansıttım."
        if arbiter is not None and hasattr(arbiter, "enqueue"):
            try:
                arbiter.enqueue(text=msg, priority=55, category="progress", language="tr")
                return
            except Exception:
                pass
        speak_svc = started.get("speak")
        if speak_svc is not None and hasattr(speak_svc, "speak"):
            import threading

            threading.Thread(
                target=lambda: speak_svc.speak(msg, language="tr"),
                name="display-announce",
                daemon=True,
            ).start()

    def _on_display_event(event_type: str, data: Dict[str, Any]) -> None:
        try:
            from modules.runtime_console.event_bus import get_event_bus  # type: ignore

            get_event_bus().publish(event_type, data)
        except Exception:
            pass

    svc.attach_callbacks(on_image_ready=_on_image_ready, on_event=_on_display_event)
    started["display"] = svc
    started.setdefault("_cleanup_hooks", []).append(svc.stop)
    app.include_router(get_display_router(svc))
    logger.info("module display mounted")


def _include_mcp_client(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.mcp_client.config_loader import load_config as load_mcp_cfg  # type: ignore
    from modules.mcp_client.xMcpClientService import McpClientService  # type: ignore
    from modules.mcp_client.api.router import get_router as get_mcp_client_router  # type: ignore

    mcfg = _merge_with_agent_section(load_mcp_cfg(None), "mcp_client")
    svc = McpClientService(cfg=mcfg)
    started["mcp_client"] = svc
    started.setdefault("_cleanup_hooks", []).append(svc.stop)
    app.include_router(get_mcp_client_router(svc))
    logger.info("module mcp_client mounted")


def _include_mcp_server(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.mcp_server.config_loader import load_config as load_mcp_srv_cfg  # type: ignore
    from modules.mcp_server.xMcpServerService import xMcpServerService  # type: ignore
    from modules.mcp_server.api.router import get_router as get_mcp_server_router  # type: ignore

    scfg = _merge_with_agent_section(load_mcp_srv_cfg(None), "mcp_server")
    sec = scfg.setdefault("mcp_server", {})
    if isinstance(sec, dict) and started.get("gateway_base_url"):
        sec["gateway_base"] = str(started["gateway_base_url"]).rstrip("/")
    svc = xMcpServerService(cfg=scfg)
    started["mcp_server"] = svc
    started.setdefault("_cleanup_hooks", []).append(svc.close)
    app.include_router(get_mcp_server_router(svc))
    logger.info("module mcp_server mounted (/mcp/*)")


def _wire_head_arbiter(started: Dict[str, object]) -> None:
    arbiter = started.get("head_arbiter")
    if arbiter is None:
        return
    speech = started.get("speech")
    if speech is not None and hasattr(speech, "attach_head_arbiter"):
        try:
            speech.attach_head_arbiter(arbiter)
            logger.info("head_arbiter wired to speech service")
        except Exception as exc:
            logger.debug("speech head_arbiter attach skipped: %s", exc)
    autonomy = started.get("autonomy")
    brain = getattr(autonomy, "brain", None) if autonomy is not None else None
    client = getattr(brain, "client", None) if brain is not None else None
    if client is not None and hasattr(client, "attach_head_arbiter"):
        try:
            client.attach_head_arbiter(arbiter)
            logger.info("head_arbiter wired to autonomy client")
        except Exception as exc:
            logger.debug("autonomy head_arbiter attach skipped: %s", exc)


def _wire_soft_gaze(started: Dict[str, object]) -> None:
    """One owner of the look: the camera says where people are, the eyes and the head follow."""
    oled, interactions = started.get("oled_faces"), started.get("interactions")
    if hasattr(oled, "on_gesture_event") and hasattr(interactions, "register_event_handler"):
        interactions.register_event_handler(oled.on_gesture_event)
    gaze: Any = getattr(started.get("vlm_bridge"), "soft_gaze", None)
    if gaze is None or not getattr(gaze, "enabled", True):
        return
    if hasattr(oled, "look_at"):
        gaze.eyes = oled.look_at
    brain: Any = getattr(started.get("autonomy"), "brain", None)
    if brain is not None:
        gaze.mode, brain.gaze = brain.gaze_mode, gaze
    if _should_autostart_services():
        gaze.start()
        started.setdefault("_cleanup_hooks", []).append(gaze.stop)
    logger.info("soft gaze connected (eyes: %s, brain: %s)", gaze.eyes is not None, brain is not None)


def _look_would_wait_for_the_load(agent: Any, vision: Any) -> bool:
    """The camera model runs where the language model does; only a second server could look meanwhile."""
    client = getattr(vision, "vlm_client", None)
    same_computer = getattr(client, "base_url", None) == getattr(agent, "ollama_base_url", "")
    return same_computer and agent.warm_up.running and not client.second_url


def _wire_camera_model(started: Dict[str, object]) -> None:
    """The robot looks for itself only while nobody talks to it, it follows nobody and it does not sleep."""
    vision: Any = started.get("vlm_bridge")
    gate = getattr(vision, "model_gate", None)
    if gate is None:
        return
    brain: Any = getattr(started.get("autonomy"), "brain", None)
    agent: Any = started.get("agent_core")
    gate.nobody_needs_it = lambda: (
        not vision._follow_active and (brain is None or brain.gaze_mode() == "free") and not _look_would_wait_for_the_load(agent, vision)
    )
    if hasattr(agent, "warm_up") and hasattr(brain, "companion_lines"):
        brain.companion_lines.model_is_loading = lambda: agent.warm_up.running
    if hasattr(agent, "attach_eyes"):
        from modules.vlm_bridge.api.config_routes import latest_context

        agent.attach_eyes(partial(latest_context, vision), gate.somebody_talks)
    logger.info("camera model connected (brain: %s, chat: %s)", brain is not None, agent is not None)


def _wire_owner_name(started: Dict[str, object]) -> None:
    """The settings of the brain say who the owner is; the camera has to know it too, to look for them."""
    owner = getattr(getattr(started.get("autonomy"), "brain", None), "owner_cfg", None) or {}
    people: Any = getattr(started.get("vlm_bridge"), "person_identity", None)
    if people is None or not owner.get("enabled", True) or not str(owner.get("name") or "").strip():
        return
    people.owner_is_called(str(owner["name"]), *(str(name) for name in owner.get("aliases") or []))


def _wire_object_finder(started: Dict[str, object]) -> None:
    """While nobody needs it, the camera writes down which things lie where."""
    finder: Any = getattr(started.get("vlm_bridge"), "object_finder", None)
    if finder is None or not _should_autostart_services():
        return
    finder.start()
    started.setdefault("_cleanup_hooks", []).append(finder.stop)


def _wire_standing_tasks(started: Dict[str, object]) -> None:
    """ "Tell me when somebody comes", "turn on the lights when I come": the scheduler looks through the camera module, does
    it with the tools of the brain, and tells the brain what it said."""
    scheduler, vision, agent = started.get("scheduler"), started.get("vlm_bridge"), started.get("agent_core")
    service: Any = getattr(scheduler, "service", None)
    if service is None:
        return
    reminders, watches = service("reminders"), service("watches")
    if hasattr(vision, "people_watch"):
        eyes: Any = vision
        watches.senses.people = lambda: eyes.people_watch.results() if eyes.sees() else None
        watches.senses.faces = lambda: eyes.face_manager.known_face_names if eyes.face_manager else []
        watches.senses.thing = _newest_sighting
    if hasattr(agent, "world_state"):
        from modules.agent_core.services.basic_commands import BasicCommands
        from modules.agent_core.services.tools.watch_tools import told_to_the_model

        brain: Any = agent
        watches.senses.battery = lambda: brain.world_state.get_state().get("battery_percent")
        brain.world_state.waits_for = lambda: told_to_the_model(watches.all(), list(watches.happened))
        reminders.remember = brain.remember_own_words
        reminders.answer = BasicCommands(brain.tool_registry).look_up
        orders = BasicCommands(brain.tool_registry)
        watches.hands.can, watches.hands.do = orders.can_wait, orders.carry_out
    logger.info("standing tasks connected (camera: %s, brain: %s)", vision is not None, agent is not None)


def _newest_sighting(name: str) -> Optional[Dict[str, Any]]:
    from modules.cognitive_memory import get_default

    db = get_default()
    found = db.things.find(name) if db is not None else []
    return max(found, key=lambda thing: thing["seen_at"], default=None)


def _wire_wakeword_interactions(started: Dict[str, object]) -> None:
    wakeword = started.get("wakeword")
    autostart = bool(started.pop("_wakeword_autostart_pending", False)) if isinstance(started, dict) else False
    if wakeword is None:
        return
    actions = getattr(wakeword, "actions", None)
    if actions is not None:
        actions.attach_services(
            interactions=started.get("interactions"),
            speech=started.get("speech"),
            speak=started.get("speak"),
            agent=started.get("agent_core"),
        )
        logger.info("wakeword wired to speech/speak/agent/interactions engines (in-process 0ms barge-in)")
    speak = started.get("speak")
    if speak is not None and hasattr(wakeword, "attach_speak_service"):
        try:
            wakeword.attach_speak_service(speak)
            logger.info("wakeword echo gate linked to speak playback state")
        except Exception as exc:
            logger.debug("wakeword-speak echo bridge skipped: %s", exc)
    if autostart and hasattr(wakeword, "start_background"):
        try:
            wakeword.start_background()
        except Exception as exc:
            logger.warning("wakeword background start failed: %s", exc)
    elif hasattr(wakeword, "start_background") and not isinstance(wakeword, dict):
        logger.info("wakeword auto-start skipped (autostart disabled)")


def _wire_ears(started: Dict[str, object]) -> None:
    """Once the robot is called it falls silent, gives up its old answer and listens, however it was called."""
    speech: Any = started.get("speech")
    ears = getattr(speech, "ears", None)
    if ears is None:
        return
    speak: Any = started.get("speak")
    brain: Any = getattr(started.get("autonomy"), "brain", None)
    if hasattr(speak, "keep_quiet"):
        ears.on_change(lambda called, _understood: speak.keep_quiet(ears.longest_s if called else 0.0))
    if brain is not None:
        ears.on_change(brain.called)
        speech.on_stop_word = brain.obey_stop_word
    learner: Any = getattr(started.get("agent_core"), "memory_consolidator", None)
    camera_model: Any = getattr(started.get("vlm_bridge"), "model_gate", None)
    for user in (learner, camera_model):  # the PC answers one request at a time, and now it is needed for an answer
        if user is not None:
            ears.on_change(lambda *_, user=user: user.somebody_talks())
    logger.info("ears wired: %s", "only after the wake word" if ears.needs_wakeword else "always listening")


def _wire_speech_interactions(started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    speech = started.get("speech")
    speak = started.get("speak")
    if speech is not None and speak is not None and hasattr(speech, "attach_speak_service"):
        try:
            speech.attach_speak_service(speak)
            logger.info("speech SoftwareEchoGate linked to speak playback state")
        except Exception as exc:
            logger.debug("speech-speak echo bridge skipped: %s", exc)

    interactions = started.get("interactions")
    if interactions is None:
        return
    try:
        from modules.voice.speech.api.router import set_interactions_engine  # type: ignore

        set_interactions_engine(interactions)
        logger.info("speech wired to interactions engine (in-process events)")
    except Exception as exc:
        logger.debug("speech interactions wiring skipped: %s", exc)


def _wire_vlm_autonomy(started: Dict[str, object]) -> None:
    vlm_bridge = started.get("vlm_bridge")
    autonomy = started.get("autonomy")
    try:
        brain = getattr(autonomy, "brain", None)
        if (
            vlm_bridge is not None
            and brain is not None
            and hasattr(vlm_bridge, "event_bus")
            and getattr(vlm_bridge, "event_bus", None)
        ):

            def _forward_vlm_event(event_type: str, data: Dict[str, Any]) -> None:
                try:
                    brain.perceive(event_type, data)
                except Exception as exc:
                    note_failure("camera event for the brain", exc, logger)

            vlm_bridge.event_bus.subscribe_all(_forward_vlm_event)
            logger.info("vlm event bus -> agent event bridge mounted")
    except Exception as exc:
        logger.warning("vlm/autonomy event bridge mount failed: %s", exc)


def _wire_multimodal_identity(started: Dict[str, object]) -> None:
    """Wire face, voiceprint, and RFID signals into unified ActiveSpeakerResolver."""
    speaker_id = started.get("speaker_id")
    if speaker_id is None:
        return
    resolver = getattr(speaker_id, "identity_resolver", None)
    if resolver is None:
        return

    # 1. Wire to AutonomyBrain
    autonomy = started.get("autonomy")
    brain = getattr(autonomy, "brain", None) if autonomy else None
    if brain is not None:
        setattr(brain, "identity_resolver", resolver)
        logger.info("ActiveSpeakerResolver attached to AutonomyBrain")

    # 2. Wire VLM face detections -> resolver
    vlm_bridge = started.get("vlm_bridge")
    if vlm_bridge is not None and hasattr(vlm_bridge, "event_bus") and vlm_bridge.event_bus:
        def _on_vlm_face(event_type: str, data: Dict[str, Any]) -> None:
            if event_type in ("person_seen", "owner_seen"):
                name = str(data.get("name") or "").strip()
                if name and name.lower() != "unknown":
                    conf = float(data.get("confidence") or 0.8)
                    resolver.observe_face(person_id=name, confidence=conf)

        try:
            vlm_bridge.event_bus.subscribe_all(_on_vlm_face)
            watch: Any = getattr(vlm_bridge, "people_watch", None)
            if watch is not None:  # the events come once per arrival, but what a face proves fades after seconds
                watch.on_recognised.append(lambda name, sure: resolver.observe_face(person_id=name, confidence=sure))
            logger.info("vlm_bridge face events wired to ActiveSpeakerResolver")
        except Exception as exc:
            logger.debug("vlm_bridge face wiring to resolver failed: %s", exc)

    # 3. Wire Arduino RFID scans -> resolver via public register_event_handler API
    arduino = started.get("arduino")
    if arduino is not None and (hasattr(arduino, "register_event_handler") or hasattr(arduino, "_event_handlers")):
        def _on_arduino_rfid(msg: Dict[str, Any]) -> None:
            if msg.get("event") == "rfid" or (msg.get("telemetry") and msg.get("rfid")):
                uid = str(msg.get("uid") or msg.get("rfid") or "").strip()
                if uid:
                    resolver.observe_rfid(person_id=uid, uid=uid, confidence=0.98)

        register = getattr(arduino, "register_event_handler", None)
        if callable(register) and type(register).__module__ != "unittest.mock":
            register(_on_arduino_rfid)
        elif hasattr(arduino, "_event_handlers") and isinstance(arduino._event_handlers, list):
            arduino._event_handlers.append(_on_arduino_rfid)
        logger.info("arduino rfid events wired to ActiveSpeakerResolver")


def _wire_persona_sync(started: Dict[str, object]) -> None:
    """Keep active persona scope synchronized across Agent Core and AutonomyBrain."""
    autonomy = started.get("autonomy")
    brain = getattr(autonomy, "brain", None) if autonomy is not None else None
    agent = started.get("agent_core") or (getattr(brain, "agent", None) if brain is not None else None)
    if brain is None and agent is None:
        return
    try:
        from modules.common.persona_scope import get_active_persona, register_persona_listener

        def _on_persona_change(persona_id: str, meta: Dict[str, Any]) -> None:
            if brain is not None and isinstance(getattr(brain, "state", None), dict):
                brain.state["active_persona"] = persona_id
                brain.state["persona_meta"] = dict(meta or {})

        if brain is not None and isinstance(getattr(brain, "state", None), dict):
            brain.state.setdefault("active_persona", getattr(agent, "active_persona", None) or get_active_persona())
        register_persona_listener(_on_persona_change)
        logger.info("persona_scope listener wired across agent_core and autonomy")
    except Exception as exc:
        logger.debug("persona_sync wiring skipped: %s", exc)
