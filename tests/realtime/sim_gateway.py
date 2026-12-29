"""Loopback stand-in for the robot: gateway modules, ESP32 and Ollama in one recording HTTP server.

Real robot code (brain, agent, arbiter) runs against it unchanged, so a test can assert what
finally left for the hardware instead of what an inner layer said it would send.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, NamedTuple, Optional


class Hit(NamedTuple):
    at: float
    method: str
    path: str
    body: Any


class SimGateway:
    def __init__(self, *, latency_s: float = 0.0, llm_delay_s: float = 0.0) -> None:
        self.latency_s = latency_s
        self.llm_delay_s = llm_delay_s
        self.llm_script: List[Dict[str, Any]] = []  # one {"content", "tool_calls"} per streamed request
        self.speech: Dict[str, Any] = {"final": False, "text": "", "ts": 0.0}
        self.responses: Dict[str, Any] = {}  # path suffix -> JSON reply
        self.hits: List[Hit] = []
        self._closing = threading.Event()  # ends a hanging reply when the test is over
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> "SimGateway":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self._closing.set()
        self._server.shutdown()
        self._server.server_close()

    # -- what the robot did -------------------------------------------------
    def select(self, suffix: str) -> List[Hit]:
        with self._lock:
            return [h for h in self.hits if h.path.endswith(suffix)]

    def esp_commands(self, cmd: Optional[str] = None) -> List[Hit]:
        """Commands that really reached the ESP side."""
        with self._lock:
            found = [h for h in self.hits if "/arduino/" in h.path and isinstance(h.body, dict)]
        return [h for h in found if cmd is None or h.body.get("cmd") == cmd]

    def spoken(self) -> List[str]:
        return [str(h.body.get("text")) for h in self.select("/speak/say_stream") if isinstance(h.body, dict)]

    @staticmethod
    def wait_for(predicate: Callable[[], Any], timeout_s: float = 3.0) -> Any:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.005)
        return predicate()

    def say(self, text: str, language: str = "tr") -> float:
        """Leave a final transcript where the brain polls for it."""
        now = time.time()
        self.speech = {"final": True, "text": text, "language": language, "ts": now}
        return now

    # -- replies ------------------------------------------------------------
    def _reply(self, path: str) -> Any:
        for suffix, value in self.responses.items():
            if path.endswith(suffix):
                return value
        if path.endswith("/speech/last"):
            return dict(self.speech)
        if path.endswith("/state/get"):
            return {"operational": "active", "emotions": ["neutral"]}
        if path.endswith("/speech/direction"):
            return {"angle": None, "fresh": False}
        return {"ok": True}

    def _next_llm(self) -> Dict[str, Any]:
        with self._lock:
            return self.llm_script.pop(0) if self.llm_script else {"content": "I am here."}

    def _handler(self) -> type:
        sim = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def log_message(self, *_args: Any) -> None:
                return

            def _serve(self) -> None:
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = None
                path = self.path.split("?")[0]
                with sim._lock:
                    sim.hits.append(Hit(time.time(), self.command, path, body))
                if sim.latency_s:
                    time.sleep(sim.latency_s)
                if path.endswith("/api/chat"):
                    self._chat(body or {})
                elif path.endswith("/ollama/chat"):  # short lines the brain asks for: greetings, small talk
                    sim._closing.wait(sim.llm_delay_s)
                    self._json({"ok": True, "answer": "Selam!"})
                else:
                    self._json(sim._reply(path))

            do_GET = do_POST = do_PUT = _serve

            def _json(self, value: Any) -> None:
                data = json.dumps(value).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _chat(self, body: Dict[str, Any]) -> None:
                sim._closing.wait(sim.llm_delay_s)
                if not body.get("tools"):  # warm-up and memory jobs do not consume the script
                    self._json({"message": {"role": "assistant", "content": "[]"}, "done": True})
                    return
                step = sim._next_llm()
                words = str(step.get("content") or "").split(" ")
                last = {"role": "assistant", "content": "", "tool_calls": step.get("tool_calls") or []}
                if not body.get("stream"):
                    last["content"] = " ".join(words)
                    self._json({"message": last, "done": True, "done_reason": "stop"})
                    return
                self.send_response(200)
                self.send_header("content-type", "application/x-ndjson")
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                for word in words:
                    self._chunk({"message": {"role": "assistant", "content": word + " "}, "done": False})
                self._chunk({"message": last, "done": True, "done_reason": "stop"})
                self.wfile.write(b"0\r\n\r\n")

            def _chunk(self, value: Any) -> None:
                data = (json.dumps(value) + "\n").encode()
                self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
                self.wfile.flush()

        return Handler


def tool_call(name: str, /, **arguments: Any) -> Dict[str, Any]:
    return {"function": {"name": name, "arguments": arguments}}


__all__ = ["Hit", "SimGateway", "tool_call"]
