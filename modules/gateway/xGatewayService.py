from __future__ import annotations

import asyncio
import inspect
import logging
import os
import sys
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from modules.common.config_loader import is_placeholder_secret, load_dotenv
from modules.common.http_client import close_all_clients

from .config_loader import load_config
from .readiness import (
    mark_gateway_booting,
    mark_gateway_idle,
    mark_gateway_ready,
    mark_gateway_stopping,
    probe_gateway_tcp,
)
from .services.agent_api_compat import install_agent_api_compat
from .services.body_parts import tell_after

logger = logging.getLogger("gateway.service")

# Optional central logging
try:
    from modules.common.logger import init_logging as _init_global_logging  # type: ignore

    _init_global_logging()
except Exception as exc:
    logger.debug("global logging init skipped: %s", exc)


def _listify(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _real_keys(value: object) -> set[str]:
    """The keys in ``value``; example text left over from a template is not a key."""
    return {key for key in _listify(value) if not is_placeholder_secret(key)}


def _is_under(path: str, prefixes: list[str]) -> bool:
    return any(path == prefix or path.startswith(prefix.rstrip("/") + "/") for prefix in prefixes)


def _client_is_loopback(request) -> bool:
    try:
        host = str(getattr(request.client, "host", "") or "").strip().lower()
    except Exception:
        return False
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def _root_agent_security_cfg() -> dict:
    try:
        from modules.common.config_loader import load_agent_config  # type: ignore

        loaded = load_agent_config(None)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def _check_insecure_defaults(cfg: dict) -> list[str]:
    """Check for insecure default credentials and return list of warnings."""
    warnings = []
    root_cfg = _root_agent_security_cfg()
    
    # Check agent.yaml auth_token
    local_agent_cfg = cfg.get("agent")
    agent_cfg = local_agent_cfg if isinstance(local_agent_cfg, dict) and local_agent_cfg else root_cfg.get("agent", {})
    agent_cfg = agent_cfg if isinstance(agent_cfg, dict) else {}
    auth_token = str(agent_cfg.get("auth_token", "") or "").strip()
    if auth_token in ("", "changeme", "your-auth-token", "replace_me"):
        warnings.append(
            "SECURITY WARNING: agent.auth_token is using default/empty value 'changeme' "
            "- please set a strong token in config/agent.yaml"
        )

    # Check esp_link WiFi password
    esp_cfg = cfg.get("esp_link", {}) if isinstance(cfg.get("esp_link", {}), dict) else {}
    network_cfg = esp_cfg.get("network", {}) if isinstance(esp_cfg.get("network", {}), dict) else {}
    wifi_password = str(network_cfg.get("password", "") or "").strip()
    wifi_ssid = str(network_cfg.get("ssid", "") or "").strip()
    if wifi_password and wifi_password == wifi_ssid and wifi_ssid == "SentryBOT":
        warnings.append(
            "SECURITY WARNING: esp_link WiFi password equals SSID ('SentryBOT') "
            "- please set a strong unique password in modules/esp_link/config/config.yml"
        )

    # Check vlm_bridge auth_token
    local_vlm_cfg = cfg.get("vlm_bridge")
    vlm_cfg = local_vlm_cfg if isinstance(local_vlm_cfg, dict) and local_vlm_cfg else root_cfg.get("vlm_bridge", {})
    vlm_cfg = vlm_cfg if isinstance(vlm_cfg, dict) else {}
    remote_cfg = vlm_cfg.get("remote", {}) if isinstance(vlm_cfg.get("remote", {}), dict) else {}
    vlm_auth = str(remote_cfg.get("auth_token", "") or "").strip()
    if vlm_auth in ("", "changeme", "your-auth-token", "replace_me"):
        warnings.append(
            "SECURITY WARNING: vlm_bridge.remote.auth_token is using default/empty value 'changeme' "
            "- please set a strong token in config/agent.yaml"
        )

    # Check gateway api_keys
    sec = cfg.get("security", {}) if isinstance(cfg.get("security", {}), dict) else {}
    keys = _real_keys(sec.get("api_keys", [])) | _real_keys(os.environ.get("SENTRY_API_KEY"))
    if not keys and sec.get("enabled", False):
        warnings.append(
            "SECURITY WARNING: gateway security.enabled=true but no api_keys configured "
            "- API will reject all non-loopback requests"
        )
    
    return warnings


def _build_security_policy(cfg: dict) -> dict:
    sec = cfg.get("security", {}) if isinstance(cfg.get("security", {}), dict) else {}
    api_keys = _real_keys(sec.get("api_keys", []))
    admin_keys = _real_keys(sec.get("admin_keys", []))
    api_keys |= _real_keys(os.environ.get("SENTRY_API_KEY"))
    valid_keys = set(api_keys) | set(admin_keys)
    return {
        "enabled": bool(sec.get("enabled", False)),
        "trust_loopback": bool(sec.get("trust_loopback", True)),
        "api_key_header": str(sec.get("api_key_header", "X-API-Key")),
        "role_header": str(sec.get("role_header", "X-Role")),
        "exempt_prefixes": _listify(
            sec.get(
                "exempt_prefixes",
                ["/docs", "/redoc", "/openapi.json", "/health", "/healthz", "/readyz", "/status", "/runtime_console/healthz"],
            )
        ),
        "admin_write_prefixes": _listify(
            sec.get("admin_write_prefixes", ["/config", "/ota", "/scheduler/jobs"])
        ),
        # Everything else that is read needs a key too: some GET addresses act (a chat answer can move the robot).
        "open_get_prefixes": _listify(sec.get("open_get_prefixes", ["/console"])),
        "admin_keys": admin_keys,
        "valid_keys": valid_keys,
    }


def _mount_bootstrap(app: FastAPI, cfg: dict) -> None:
    started: dict = {}
    app.state.started = started
    try:
        from .services.bootstrap import bootstrap  # type: ignore

        started = bootstrap(app, cfg) or {}
        app.state.started = started
        try:
            from .services.agent_core_binding import ensure_agent_core_bound

            ensure_agent_core_bound(app, cfg, app.state.started)
        except Exception as exc:
            logger.warning("agent core binding failed: %s", exc)
        started["_startup_health"] = {
            "ok": True,
            "stage": "ready",
            "started_services": sorted(k for k in started if not str(k).startswith("_")),
            "boot_total_ms": started.get("_boot_total_ms", 0.0),
        }
        app.state.startup_health = started["_startup_health"]  # type: ignore[attr-defined]
        logger.info("Gateway ready: %d modules", len(started["_startup_health"]["started_services"]))
    except Exception as exc:
        health = {"ok": False, "stage": "bootstrap", "error": str(exc)}
        app.state.startup_health = health  # type: ignore[attr-defined]
        app.state.started["_startup_health"] = health  # type: ignore[attr-defined]
        logger.exception("gateway bootstrap failed; health will report degraded state")

    try:
        from .api.router import get_router as get_core_router  # type: ignore

        app.include_router(get_core_router(cfg, app.state.started))  # type: ignore[attr-defined]
    except Exception as exc:
        logger.warning("gateway core router mount failed: %s", exc)

    # Install agent compat routes AFTER bootstrap & core binding so real agent_core routes keep priority.
    try:
        install_agent_api_compat(app)
    except Exception as exc:
        logger.warning("agent api compat route install failed: %s", exc)


async def _shutdown_started_services(started: dict) -> None:
    if isinstance(started, dict) and started.get("_services_stopped"):
        return

    for hook in list(started.get("_cleanup_hooks", []) if isinstance(started, dict) else []):
        try:
            res = hook()
            if inspect.isawaitable(res):
                await res
        except Exception as exc:
            logger.debug("cleanup hook failed during shutdown: %s", exc)

    nb = started.get("notifier_bot") if isinstance(started, dict) else None
    if nb is not None:
        try:
            await nb.stop()
        except Exception as exc:
            logger.warning("notifier bot stop failed during shutdown: %s", exc)

    seen_ids: set[int] = set(started.get("_stopped_service_ids", []) if isinstance(started, dict) else [])
    for name, svc in list((started or {}).items()):
        if str(name).startswith("_") or name in ("notifier_bot", "notifier_polling_enabled"):
            continue
        svc_id = id(svc)
        if svc_id in seen_ids:
            continue
        for method_name in ("stop", "shutdown", "close"):
            fn = getattr(svc, method_name, None)
            if callable(fn):
                try:
                    res = fn()
                    if inspect.isawaitable(res):
                        await res
                except Exception as exc:
                    logger.debug("service %s.%s failed during shutdown: %s", name, method_name, exc)
                finally:
                    seen_ids.add(svc_id)
                break

    if isinstance(started, dict):
        started["_stopped_service_ids"] = list(seen_ids)
        started["_services_stopped"] = True

    try:
        await close_all_clients()
    except Exception as exc:
        logger.debug("closing shared http clients failed: %s", exc)


def _register_security_middleware(app: FastAPI, security: dict) -> None:
    if not security.get("enabled", False):
        return

    @app.middleware("http")
    async def _security_middleware(request, call_next):
        path = str(request.url.path or "")
        method = str(request.method or "GET").upper()

        if method == "OPTIONS":
            return await call_next(request)

        if _is_under(path, security["exempt_prefixes"]):
            return await call_next(request)

        is_read_only = method in {"GET", "HEAD"}
        if is_read_only and _is_under(path, security["open_get_prefixes"]):
            return await call_next(request)

        if security.get("trust_loopback", True) and _client_is_loopback(request):
            return await call_next(request)

        key = request.headers.get(security["api_key_header"]) or request.query_params.get("api_key")
        if not key or str(key) not in security["valid_keys"]:
            return JSONResponse(status_code=401, content={"ok": False, "error": "unauthorized"})

        needs_admin = not is_read_only and _is_under(path, security["admin_write_prefixes"])
        if needs_admin and str(key) not in security["admin_keys"]:
            return JSONResponse(status_code=403, content={"ok": False, "error": "admin_required"})

        return await call_next(request)


def _apply_thread_switch_interval(cfg: dict) -> None:
    runtime = cfg.get("runtime") if isinstance(cfg.get("runtime"), dict) else {}
    interval_ms = float(runtime.get("thread_switch_interval_ms") or 0.0)
    if interval_ms > 0.0:
        sys.setswitchinterval(interval_ms / 1000.0)


def create_app(config_path: str | None = None) -> FastAPI:
    load_dotenv()
    cfg = load_config(config_path)
    security = _build_security_policy(cfg)

    for warning in _check_insecure_defaults(cfg):
        logger.warning(warning)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        srv_cfg = cfg.get("server", {}) if isinstance(cfg.get("server"), dict) else {}
        mark_gateway_booting(
            str(srv_cfg.get("host", "127.0.0.1")),
            int(srv_cfg.get("port", 8080) or 8080),
        )
        ready_task: asyncio.Task | None = None
        closing = threading.Event()
        _apply_thread_switch_interval(cfg)
        try:
            _mount_bootstrap(app, cfg)

            try:
                nb = (app.state.started or {}).get("notifier_bot")
                if nb and (app.state.started or {}).get("notifier_polling_enabled"):
                    await nb.start()
            except Exception as exc:
                logger.warning("notifier start failed: %s", exc)

            async def _watch_tcp_ready() -> None:
                for _ in range(40):
                    if await asyncio.to_thread(probe_gateway_tcp, 0.05):
                        mark_gateway_ready()
                        return
                    await asyncio.sleep(0.08)
                mark_gateway_ready()

            ready_task = asyncio.create_task(_watch_tcp_ready())
            threading.Thread(
                target=tell_after, args=(app.state.started, cfg, closing), name="body-parts", daemon=True
            ).start()
            yield
        finally:
            closing.set()
            mark_gateway_stopping()
            if ready_task is not None and not ready_task.done():
                ready_task.cancel()
            await _shutdown_started_services(getattr(app.state, "started", {}) or {})
            mark_gateway_idle()

    app = FastAPI(title="SentryBOT Gateway", lifespan=lifespan)
    app.state.started = {}  # type: ignore[attr-defined]
    _register_security_middleware(app, security)
    return app


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    uvicorn.run(
        create_app(),
        host=str(cfg["server"]["host"]),
        port=int(cfg["server"]["port"]),
        log_config=None,
    )
