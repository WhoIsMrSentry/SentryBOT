from __future__ import annotations

import importlib
import logging
from typing import Any, Dict

from fastapi import FastAPI

from .bootstrap_config import (
    _merge_with_agent_section,
    _register_runtime_keys,
    _should_autostart_services,
)

logger = logging.getLogger("gateway.bootstrap.ops")

_CRITICAL_MODULES = frozenset(
    {"arduino", "camera", "autonomy", "agent_core", "speech", "wakeword", "speak", "ollama"}
)

_IMPORT_MODULES: list[tuple[str, str]] = [
    ("telemetry", "system_control.telemetry"),
    ("diagnostics", "system_control.diagnostics"),
]


def _include_social_db(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.cognitive_memory.config_loader import load_config as load_social_cfg  # type: ignore
    from modules.cognitive_memory.db import SocialDB, reset_default, set_default  # type: ignore

    scfg = _merge_with_agent_section(load_social_cfg(None), "social_db")
    db = SocialDB(
        path=str(scfg.get("path", "data/social.sqlite3")),
        wal=bool(scfg.get("wal", True)),
        cache_size_kb=int(scfg.get("cache_size_kb", 4096)),
        busy_timeout_ms=int(scfg.get("busy_timeout_ms", 5000)),
        auto_migrate=bool(scfg.get("auto_migrate", True)),
        things_keep_days=float(scfg.get("things_keep_days", 90.0)),
    )
    set_default(db)
    started["social_db"] = db
    hooks = started.setdefault("_cleanup_hooks", [])
    if isinstance(hooks, list):
        hooks.append(reset_default)
    logger.info("module social_db mounted (path=%s)", db.path)


def _include_logs(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.common.logger import get_router as get_logs_router  # type: ignore

    logs_router = get_logs_router()
    if logs_router is not None:
        app.include_router(logs_router)
        started["logs"] = {"kind": "router", "mounted": True, "ok": True}
        logger.info("module logs mounted")


def _include_notifier(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.system_control.notifier.config_loader import load_config as load_not_cfg  # type: ignore
    from modules.system_control.notifier.api.router import get_router as get_notifier_router  # type: ignore
    from modules.system_control.notifier.services.telegram_bot import build_telegram_bot  # type: ignore

    ncfg = _merge_with_agent_section(load_not_cfg(None), "notifier")
    bot = build_telegram_bot(ncfg)
    app.include_router(get_notifier_router(ncfg, bot))
    polling_enabled = bool(ncfg.get("telegram", {}).get("polling", {}).get("enabled", False))
    started["notifier"] = {
        "kind": "service",
        "mounted": True,
        "polling_enabled": polling_enabled,
        "has_bot": bot is not None,
        "ok": True,
    }
    if bot is not None:
        # Single ownership: gateway lifespan starts polling (if enabled) and
        # always closes TelegramBot + senders cleanly on shutdown.
        started["notifier_bot"] = bot
    started["notifier_polling_enabled"] = polling_enabled
    if bot and polling_enabled:
        logger.info("module notifier mounted (polling owned by gateway lifespan)")
    else:
        logger.info("module notifier mounted")


def _include_runtime_console(app: FastAPI, started: Dict[str, object]) -> None:
    from modules.runtime_console.api.router import get_router as get_console_router  # type: ignore
    from modules.runtime_console.config_loader import load_config as load_console_cfg  # type: ignore
    from modules.runtime_console.services.moments import Moments  # type: ignore

    moments = Moments(started, load_console_cfg()["stage"]["moments"])
    moments.start()
    app.include_router(get_console_router(started, moments=moments))
    started["runtime_console"] = {"kind": "router", "mounted": True, "ok": True}
    logger.info("module runtime_console mounted")


def _mount_import_module(app: FastAPI, name: str, cfg: Dict[str, Any]) -> None:
    router_mod = importlib.import_module(f"modules.{name}.api.router")
    config_mod = importlib.import_module(f"modules.{name}.config_loader")
    app.include_router(
        router_mod.get_router(
            _merge_with_agent_section(
                config_mod.load_config(None),
                name,
            )
        )
    )


def _mount_state_manager(app: FastAPI, started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    from modules.system_control.state_manager.api.router import get_router
    from modules.system_control.state_manager.config_loader import load_config as load_sm_cfg
    from modules.system_control.state_manager.services.store import StateStore

    cfg_sm = _merge_with_agent_section(load_sm_cfg(None), "state_manager")
    store = StateStore(
        defaults=cfg_sm.get("defaults", {}),
        persistence=cfg_sm.get("persistence", {}),
        pubsub=cfg_sm.get("pubsub", {}),
    )
    started["state_manager"] = store
    app.include_router(get_router(store))


def _mount_scheduler(app: FastAPI, started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    from modules.common.url_utils import resolve_gateway_base_url
    from modules.system_control.scheduler.api.router import get_router
    from modules.system_control.scheduler.config_loader import load_config as load_sc_cfg
    from modules.system_control.scheduler.services.reminders import attach
    from modules.system_control.scheduler.services.runner import Scheduler
    from modules.system_control.scheduler.services.watches import attach_watches

    cfg_sc = _merge_with_agent_section(load_sc_cfg(None), "scheduler")
    # this robot's own address first: a written one sent the hourly check to another robot on the same computer
    gw_base = resolve_gateway_base_url(cfg, started=started)
    # Hand in-process services to job handlers when already mounted;
    # handlers fall back to gateway HTTP for anything missing.
    services = {
        k: started[k]
        for k in ("speak", "interactions", "diagnostics", "state_manager", "arduino")
        if started.get(k) is not None
    }
    sched = Scheduler(
        jobs=cfg_sc.get("jobs", []),
        gateway_base_url=gw_base,
        services=services,
        persist_path=cfg_sc.get("persistence_path"),
    )
    reminders = attach(sched, cfg_sc, services)
    watches = attach_watches(reminders, cfg_sc)
    if _should_autostart_services():
        sched.start()
    else:
        logger.info("scheduler auto-start skipped (autostart disabled)")
    started["scheduler"] = sched
    app.include_router(get_router(cfg_sc, sched, reminders, watches))


def _mount_config_center(app: FastAPI, started: Dict[str, object], cfg: Dict[str, Any]) -> None:
    from modules.system_control.config_center.config_loader import load_config as load_cc_cfg
    from modules.system_control.config_center.api.router import get_router as get_cc_router
    from modules.system_control.config_center.services import RuntimeConfigRegistry, set_default_registry

    cc_cfg = _merge_with_agent_section(load_cc_cfg(None), "config_center")
    registry = RuntimeConfigRegistry()
    set_default_registry(registry)
    _register_runtime_keys(registry, started)
    started["runtime_registry"] = registry
    app.include_router(get_cc_router(cc_cfg, registry=registry))
