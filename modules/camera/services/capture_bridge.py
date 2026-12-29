"""A camera in a process of its own, started again when it dies or falls silent: on a Pi the system's own Python
(bridge_worker.py), in WSL a Windows program (windows_webcam.py)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from .bridge_worker import HEADER, NOT_INSTALLED, PICTURE

logger = logging.getLogger("camera.bridge")
MAX_MESSAGE_BYTES = 16 * 1024 * 1024
_WORKER = Path(__file__).with_name("bridge_worker.py")


def _read_exact(stream: Any, size: int) -> bytes:
    """Read ``size`` bytes, fewer only when the stream ends."""
    buf = bytearray()
    while len(buf) < size:
        chunk = stream.read(size - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


class CameraProcess:
    """What every such camera needs: patience, an end, and a new start. The rest is in the two kinds below and beside."""

    def __init__(
        self,
        on_picture: Callable[[bytes], None],
        *,
        restart_waits_s: Sequence[float] = (1, 2, 5, 15, 30),
        silence_s: float = 10.0,
        first_picture_s: float = 180.0,
    ) -> None:
        self._on_picture = on_picture
        self._waits = tuple(restart_waits_s) or (5.0,)
        self._silence_s, self._first_picture_s = float(silence_s), float(first_picture_s)
        self._proc: Optional[subprocess.Popen] = None
        self._patience_ends = 0.0
        self._pictures = 0
        self.restarts = 0
        self.error = ""

    def _command(self) -> List[str]:
        raise NotImplementedError

    def _receive(self, stream: Any, stop: threading.Event) -> None:
        raise NotImplementedError

    def _hear(self, line: str) -> None:
        """One line the process wrote about its troubles."""
        raise NotImplementedError

    def _arrived(self, picture: bytes) -> None:
        self._patience_ends = time.monotonic() + self._silence_s
        self._pictures += 1
        self.error = ""
        self._on_picture(picture)

    def run(self, stop: threading.Event) -> None:
        """Until `stop`, or until it is clear that the camera packages are not installed."""
        failures = 0
        while not stop.is_set():
            before = self._pictures
            try:
                code = self._one_life(stop)
            except (LookupError, OSError, subprocess.SubprocessError) as exc:
                code, self.error = None, str(exc)
            if stop.is_set():
                return
            logger.warning("camera bridge ended (code %s): %s", code, self.error or "no reason given")
            self.error = self.error or f"camera bridge ended (code {code})"
            if code == NOT_INSTALLED:
                return
            failures = 0 if self._pictures > before else failures + 1
            if stop.wait(self._waits[min(failures, len(self._waits) - 1)]):
                return
            self.restarts += 1

    def close(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _one_life(self, stop: threading.Event) -> Optional[int]:
        command = self._command()
        self._patience_ends = time.monotonic() + self._first_picture_s
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as proc:
            self._proc = proc
            helpers = [
                threading.Thread(target=work, args=(proc,), name="camera-bridge", daemon=True)
                for work in (self._listen_for_errors, self._watch)
            ]
            for helper in helpers:
                helper.start()
            try:
                self._receive(proc.stdout, stop)
                if not stop.is_set():
                    self._let_it_end(proc)
            finally:
                self.close()
                for helper in helpers:  # also its last words belong to this life
                    helper.join(timeout=1.5)
        return proc.returncode

    @staticmethod
    def _let_it_end(proc: subprocess.Popen) -> None:
        """Its stream ends a moment before it does; ended by us, it could not say why."""
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            logger.debug("the camera process goes on without its stream")

    def _watch(self, proc: subprocess.Popen) -> None:
        while proc.poll() is None:
            if time.monotonic() > self._patience_ends:
                self.error = "the camera sends no pictures"
                proc.kill()
                return
            time.sleep(min(1.0, self._silence_s / 4))

    def _listen_for_errors(self, proc: subprocess.Popen) -> None:
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", errors="replace").strip()
            if line:
                logger.debug("camera process: %s", line)
                self._hear(line)


class CameraBridge(CameraProcess):
    """The camera of a Pi, in the Python where apt puts its packages."""

    def __init__(
        self,
        python: str,
        settings: Dict[str, Any],
        on_picture: Callable[[bytes], None],
        on_message: Callable[[Dict[str, Any]], None],
        **patience: Any,
    ) -> None:
        super().__init__(on_picture, **patience)
        self._python, self._settings, self._on_message = python, settings, on_message

    def _command(self) -> List[str]:
        return [self._python, str(_WORKER), json.dumps(self._settings)]

    def _receive(self, stream: Any, stop: threading.Event) -> None:
        while not stop.is_set():
            header = _read_exact(stream, HEADER.size)
            if len(header) < HEADER.size:
                return
            kind, length = HEADER.unpack(header)
            if length > MAX_MESSAGE_BYTES:
                self.error = f"invalid message size from the camera bridge: {length}"
                return
            data = _read_exact(stream, length)
            if len(data) < length:
                return
            if kind == PICTURE:
                self._arrived(data)
            else:
                self._on_message(json.loads(data))

    def _hear(self, line: str) -> None:
        if line.startswith("ERROR"):
            self.error = line
