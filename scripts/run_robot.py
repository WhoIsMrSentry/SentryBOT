from __future__ import annotations

import asyncio
import inspect
import logging
import os
import signal
import sys
import threading
import time

import uvicorn  # type: ignore


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

logger = logging.getLogger("run_robot")
_FORCE_EXIT_SECONDS = 4.0
_SHUTDOWN_LOCK = threading.Lock()
_STOPPED_SERVICE_IDS: set[int] = set()


def _run_coroutine_sync(name: str, method_name: str, coro) -> None:
    """Run an async stop() to completion when no loop is running here.

    If the uvicorn loop is still alive in this thread (signal-handler phase),
    defer to its own graceful lifespan shutdown instead of double-stopping.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro)
        return
    logger.debug("async shutdown deferred to lifespan for %s.%s", name, method_name)
    coro.close()


def _stop_started_services(app) -> None:
    with _SHUTDOWN_LOCK:
        started = getattr(getattr(app, "state", None), "started", None) or {}
        if isinstance(started, dict):
            for sid in started.get("_stopped_service_ids", []) or []:
                _STOPPED_SERVICE_IDS.add(int(sid))
            if started.get("_services_stopped"):
                return
        for name, service in list(started.items()):
            if str(name).startswith("_") or name in {"notifier_bot", "notifier_polling_enabled"}:
                continue
            key = id(service)
            if key in _STOPPED_SERVICE_IDS:
                continue
            for method_name in ("stop_stream_processing", "stop", "shutdown", "close"):
                method = getattr(service, method_name, None)
                if not callable(method):
                    continue
                try:
                    result = method()
                    if inspect.isawaitable(result):
                        _run_coroutine_sync(name, method_name, result)
                except Exception as exc:
                    logger.debug("shutdown failed for %s.%s: %s", name, method_name, exc)
                finally:
                    _STOPPED_SERVICE_IDS.add(key)
                break
        if isinstance(started, dict):
            started["_stopped_service_ids"] = list(_STOPPED_SERVICE_IDS)
            started["_services_stopped"] = True


class RobotServer(uvicorn.Server):
    """Tells the live streams that it is over; without that the server waits for every open page."""

    def handle_exit(self, sig, frame) -> None:
        from modules.gateway.readiness import mark_gateway_stopping

        mark_gateway_stopping()
        super().handle_exit(sig, frame)


def main() -> None:
    try:
        from modules.common.logger import init_logging  # type: ignore

        init_logging()
    except Exception as exc:
        logger.debug("init_logging skipped: %s", exc)

    from modules.common.runtime_target import assert_raspberry_pi

    target = assert_raspberry_pi()
    if not target.is_raspberry_pi:
        logger.warning(
            "SentryBOT running in PC / fallback simulation mode. System=%s, Machine=%s, Reason=%s",
            target.system,
            target.machine,
            target.reason,
        )

    from modules.gateway.config_loader import load_config
    from modules.gateway.xGatewayService import create_app

    cfg = load_config()
    port = int(cfg["server"]["port"])
    os.environ.setdefault("SENTRY_GATEWAY_URL", f"http://127.0.0.1:{port}")  # the modules find each other there
    app = create_app()
    host = os.environ.get("SENTRYBOT_HOST") or str(cfg["server"]["host"])

    logger.info("SentryBOT starting on %s", target.model)
    try:
        from modules.runtime_console.services.web_snapshot import read_cached_host_metrics

        lan_ip = read_cached_host_metrics().get("ip") or host
        logger.info("Web Operations Console ready at http://%s:%d/console (local: http://localhost:%d/console)", lan_ip, port, port)
    except Exception:
        logger.info("Web Operations Console ready at http://localhost:%d/console", port)
    server = RobotServer(
        uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=3,
            access_log=False,
            log_config=None,
        )
    )

    stopping_since: list[float] = []
    shutdown_count = 0
    force_timer: threading.Timer | None = None

    def force_exit() -> None:
        _stop_started_services(app)
        logging.shutdown()
        os._exit(0)

    def request_shutdown(signum: int, _frame) -> None:
        nonlocal shutdown_count, force_timer
        with _SHUTDOWN_LOCK:
            shutdown_count += 1
            count_now = shutdown_count
            if count_now == 1:
                if force_timer is not None:
                    force_timer.cancel()
                force_timer = threading.Timer(_FORCE_EXIT_SECONDS, force_exit)
                force_timer.daemon = True
                force_timer.start()
        if count_now >= 2:
            try:
                from modules.gateway.readiness import mark_gateway_stopping

                mark_gateway_stopping()
            except Exception:
                pass
            force_exit()
            return
        try:
            from modules.gateway.readiness import mark_gateway_stopping

            mark_gateway_stopping()
        except Exception:
            pass
        logger.info("shutdown signal received: %s", signum)
        stopping_since.append(time.monotonic())
        server.should_exit = True

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)

    try:
        server.run()
    finally:
        with _SHUTDOWN_LOCK:
            if force_timer is not None:
                force_timer.cancel()
                force_timer = None
        _stop_started_services(app)
        if stopping_since:
            logger.info("Robot stopped in %.1f s", time.monotonic() - stopping_since[0])
        logging.shutdown()


if __name__ == "__main__":
    main()
