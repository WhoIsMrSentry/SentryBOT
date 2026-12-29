"""The webcam of a Windows computer for a robot that runs in WSL: WSL sees no webcam, so ffmpeg.exe reads it over there.

The camera already sends finished JPEG pictures. ffmpeg only hands them over, each with its length in front.
"""
from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import threading
from typing import Any, Callable, List, Optional, Tuple

from .capture_bridge import MAX_MESSAGE_BYTES, CameraProcess, _read_exact

logger = logging.getLogger("camera.windows_webcam")

NO_FFMPEG = "WSL web kamerasını kendisi göremez; Windows'ta ffmpeg gerekir: winget install Gyan.FFmpeg"
_LISTED = re.compile(r'"(?P<name>[^"]+)" \(video\)')
_REFUSED_SIZE = "Could not set video options"
_BUSY = ("already in use", "Could not run graph")
_EMPTY_WORDS = "Error opening input"  # follows after the line that says why


def windows_ffmpeg(wanted: str = "") -> Optional[str]:
    return shutil.which(wanted or "ffmpeg.exe")


def webcams(ffmpeg: str) -> List[str]:
    """The names of the cameras Windows has, a real one before the pretended ones of other programs."""
    asked = subprocess.run(
        [ffmpeg, "-hide_banner", "-f", "dshow", "-list_devices", "true", "-i", "dummy"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
    )
    return _LISTED.findall(asked.stderr.decode("utf-8", errors="replace"))


def _next_length(stream: Any) -> int:
    """Reads up to the next picture and returns its length; 0 when the stream has ended."""
    length = 0
    for line in iter(stream.readline, b""):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
        elif length and not line.strip():
            return length
    return 0


class WindowsWebcam(CameraProcess):
    def __init__(self, ffmpeg: str, name: str, size: Tuple[int, int], on_picture: Callable[[bytes], None], **patience: Any) -> None:
        super().__init__(on_picture, **patience)
        self._ffmpeg, self._wanted, self._size = ffmpeg, name, size
        self._own_size = False  # the camera does not know the wanted size: take what it has
        self.name = ""

    def _command(self) -> List[str]:
        self.name = self._wanted or next(iter(webcams(self._ffmpeg)), "")
        if not self.name:
            raise LookupError("Windows'ta web kamerası bulunamadı")
        width, height = self._size
        asked = [] if self._own_size else ["-vcodec", "mjpeg", "-video_size", f"{width}x{height}"]
        given = ["-vf", f"scale={width}:-2", "-c:v", "mjpeg", "-q:v", "4"] if self._own_size else ["-c", "copy"]
        return [
            self._ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-fflags", "nobuffer",
            "-f", "dshow", "-rtbufsize", "16M", *asked, "-i", f"video={self.name}", *given, "-f", "mpjpeg", "pipe:1",
        ]

    def _receive(self, stream: Any, stop: threading.Event) -> None:
        reader = io.BufferedReader(stream) if isinstance(stream, io.RawIOBase) else stream
        while not stop.is_set():
            length = _next_length(reader)
            if not length:
                return
            if length > MAX_MESSAGE_BYTES:
                self.error = f"invalid picture size from the webcam: {length}"
                return
            picture = _read_exact(reader, length)
            if len(picture) < length:
                return
            self._arrived(picture)

    def _hear(self, line: str) -> None:
        if _REFUSED_SIZE in line:
            self._own_size = True
        if any(sign in line for sign in _BUSY):
            self.error = f"{self.name} açılamadı, başka bir program kullanıyor olabilir"
        elif _EMPTY_WORDS not in line:
            self.error = line
