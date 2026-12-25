from __future__ import annotations

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from .api import get_router
from .config_loader import load_config
from .services.capture import CameraCapture, FramePublisher
from .services.from_config import capture_config, imx500_config
from .services.imx500_runner import Imx500Runner
from .services.onsensor_bus import get_default_bus

logger = logging.getLogger("camera.service")


def create_app(config_path: str | None = None) -> FastAPI:
    cfg = load_config(config_path)
    enabled = bool(cfg.get("enabled", True))
    bus = get_default_bus()
    runner = Imx500Runner(imx500_config(cfg), bus=bus)
    if enabled:
        runner.prepare()
    cam_cfg = capture_config(cfg, runner.cfg, runner.camera_num)
    capture = CameraCapture(cam_cfg, FramePublisher())
    if enabled:
        capture.start()
        runner.attach_camera(capture.picam, capture)
        runner.start()
    else:
        logger.info("camera disabled")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        try:
            runner.stop()
        except Exception as exc:
            logger.debug("IMX500 runner stop during shutdown: %s", exc)
        try:
            capture.stop()
        except Exception as exc:
            logger.debug("CameraCapture stop during shutdown: %s", exc)

    app = FastAPI(title="Camera Service", lifespan=lifespan)
    app.include_router(
        get_router(
            capture,
            cam_cfg.target_fps,
            enabled=enabled,
            imx500_runner=runner,
            onsensor_bus=bus,
        )
    )
    return app


if __name__ == "__main__":
    import uvicorn

    configuration = load_config()
    uvicorn.run(
        create_app(),
        host=str(configuration.get("server", {}).get("host", "127.0.0.1")),
        port=int(configuration.get("server", {}).get("port", 8000)),
    )
