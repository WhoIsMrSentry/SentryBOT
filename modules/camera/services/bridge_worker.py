"""The camera in the system's own Python, where apt puts picamera2. Started by capture_bridge.py.

  python3 bridge_worker.py '{"size": [1280, 720], ...}'

Sends pictures and what the AI camera recognised over stdout: one byte for the kind, four for the length, the data.
Its folder is the import path, so it uses its neighbours without the robot's packages.
"""
from __future__ import annotations

import json
import os
import struct
import sys
from typing import Any, BinaryIO, Dict, Optional

HEADER = struct.Struct(">cI")
PICTURE, MESSAGE = b"P", b"M"
NOT_INSTALLED, NO_CAMERA = 3, 4  # exit codes: the first stays wrong until somebody installs something
_out: BinaryIO


def _keep_stdout_to_ourselves() -> None:
    """The camera libraries also print to stdout; from here on that goes to stderr."""
    global _out
    _out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)


def _send(kind: bytes, data: bytes) -> None:
    _out.write(HEADER.pack(kind, len(data)) + data)
    _out.flush()


def _tell(**message: Any) -> None:
    _send(MESSAGE, json.dumps(message).encode("utf-8"))


def _failed(code: int, exc: Exception) -> int:
    print(f"ERROR {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    return code


def _ai_camera(settings: Optional[Dict[str, Any]]) -> Optional[Any]:
    """The reader of the AI camera, or None: then this is an ordinary camera and only pictures are sent."""
    if not settings:
        return None
    from imx500_reader import IMX500_AVAILABLE, IMX500_IMPORT_ERROR, Imx500Config, Imx500Reader

    try:
        if not IMX500_AVAILABLE:
            raise RuntimeError(IMX500_IMPORT_ERROR)
        reader = Imx500Reader(Imx500Config(**settings))
        reader.open_device()
    except Exception as exc:
        _tell(imx500_error=f"{type(exc).__name__}: {exc}")
        return None
    _tell(imx500_error="", camera_num=reader.camera_num)
    return reader


def _open(settings: Dict[str, Any], reader: Optional[Any]) -> Any:
    from picamera2 import Picamera2

    camera = Picamera2(reader.camera_num if reader else int(settings["camera_num"]))
    camera.configure(camera.create_video_configuration(
        main={"size": tuple(settings["size"]), "format": settings["pixel_format"]},
        controls={"FrameRate": float(settings["fps"])},
        buffer_count=6,
        queue=True,
    ))
    camera.start()
    if reader:
        reader._picam = camera
    return camera


def _one_picture(camera: Any, reader: Optional[Any], settings: Dict[str, Any]) -> None:
    from frame_tools import from_picamera, to_jpeg

    request = camera.capture_request()
    try:
        frame = request.make_array("main")
        metadata = dict(request.get_metadata() or {}) if reader else {}
    finally:
        request.release()
    found = reader.read(metadata) if reader else None
    if found is not None:
        _tell(found=found)
    _send(PICTURE, to_jpeg(from_picamera(frame, settings["pixel_format"], settings["flip"]), settings["jpeg_quality"]))


def main() -> int:
    settings = json.loads(sys.argv[1])
    _keep_stdout_to_ourselves()
    try:
        import cv2  # noqa: F401
        import picamera2  # noqa: F401
    except ImportError as exc:
        return _failed(NOT_INSTALLED, exc)
    try:
        reader = _ai_camera(settings.get("imx500"))
        camera = _open(settings, reader)
    except Exception as exc:
        return _failed(NO_CAMERA, exc)
    try:
        while True:
            _one_picture(camera, reader, settings)
    except (BrokenPipeError, KeyboardInterrupt):  # the robot has ended
        return 0
    except Exception as exc:
        return _failed(NO_CAMERA, exc)
    finally:
        camera.close()


if __name__ == "__main__":
    raise SystemExit(main())
