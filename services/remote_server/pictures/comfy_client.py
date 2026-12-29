from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlencode

import requests

from .config import RuntimeConfig

logger = logging.getLogger("remote_server.comfy_client")


class ComfyUIClient:
    """Thin HTTP client for ComfyUI's prompt, history, view, interrupt, and free endpoints."""

    def __init__(self, cfg: RuntimeConfig) -> None:
        self.cfg = cfg
        self.base_url = str(cfg.comfy_url or "http://127.0.0.1:8188").rstrip("/")
        self._session = requests.Session()

    def health(self) -> Dict[str, Any]:
        try:
            resp = self._session.get(f"{self.base_url}/system_stats", timeout=1.5)
            if resp.status_code == 200:
                stats = resp.json() if resp.content else {}
                return {
                    "reachable": True,
                    "url": self.base_url,
                    "system": stats.get("system", {}),
                    "devices": stats.get("devices", []),
                }
            return {"reachable": False, "url": self.base_url, "error": f"http_{resp.status_code}"}
        except Exception as exc:
            return {"reachable": False, "url": self.base_url, "error": str(exc)}

    def queue_prompt(self, prompt_graph: Dict[str, Any], *, client_id: str, prompt_id: str) -> str:
        payload = {"prompt": prompt_graph, "client_id": client_id, "prompt_id": prompt_id}
        resp = self._session.post(
            f"{self.base_url}/prompt",
            json=payload,
            timeout=float(self.cfg.comfy_timeout_s),
        )
        if resp.status_code != 200:
            detail = resp.text[:400] if resp.text else f"HTTP {resp.status_code}"
            raise RuntimeError(f"ComfyUI /prompt rejected ({resp.status_code}): {detail}")
        data = resp.json()
        node_errors = data.get("node_errors")
        if isinstance(node_errors, dict) and node_errors:
            raise RuntimeError(f"ComfyUI node validation errors: {node_errors}")
        return str(data.get("prompt_id") or prompt_id)

    def get_history_entry(self, prompt_id: str) -> Optional[Dict[str, Any]]:
        resp = self._session.get(
            f"{self.base_url}/history/{prompt_id}",
            timeout=float(self.cfg.comfy_timeout_s),
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if isinstance(data, dict) and isinstance(data.get(prompt_id), dict):
            return data[prompt_id]
        return None

    def get_queue_state(self) -> Dict[str, Any]:
        resp = self._session.get(
            f"{self.base_url}/queue",
            timeout=float(self.cfg.comfy_timeout_s),
        )
        if resp.status_code != 200:
            return {}
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def download_image(self, filename: str, subfolder: str = "", folder_type: str = "output") -> bytes:
        qs = urlencode({"filename": filename, "subfolder": subfolder, "type": folder_type})
        resp = self._session.get(
            f"{self.base_url}/view?{qs}",
            timeout=max(15.0, float(self.cfg.comfy_timeout_s)),
        )
        resp.raise_for_status()
        return resp.content

    def interrupt(self, prompt_id: str = "") -> bool:
        body: Dict[str, Any] = {"prompt_id": prompt_id} if prompt_id else {}
        try:
            resp = self._session.post(f"{self.base_url}/interrupt", json=body, timeout=3.0)
            if prompt_id:
                self._session.post(f"{self.base_url}/queue", json={"delete": [prompt_id]}, timeout=3.0)
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("ComfyUI interrupt failed: %s", exc)
            return False

    def free_memory(self, *, unload_models: bool = True, free_memory: bool = True) -> bool:
        try:
            resp = self._session.post(
                f"{self.base_url}/free",
                json={"unload_models": bool(unload_models), "free_memory": bool(free_memory)},
                timeout=5.0,
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("ComfyUI /free failed: %s", exc)
            return False

    def wait_for_images(
        self,
        prompt_id: str,
        *,
        cancel_check: Optional[Callable[[], bool]] = None,
        progress_cb: Optional[Callable[[float, str], None]] = None,
    ) -> list[Dict[str, Any]]:
        """Poll ComfyUI history/queue until outputs arrive, timeout hits, or cancellation."""
        deadline = time.monotonic() + float(self.cfg.comfy_job_timeout_s)
        poll_s = float(self.cfg.comfy_poll_interval_s)
        started = time.monotonic()

        while time.monotonic() < deadline:
            if callable(cancel_check) and cancel_check():
                self.interrupt(prompt_id)
                raise RuntimeError("cancelled")

            entry = self.get_history_entry(prompt_id)
            if entry is not None:
                status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
                status_str = str(status.get("status_str") or "").lower()
                if status_str == "error":
                    raise RuntimeError(f"ComfyUI execution error: {status.get('messages') or status}")
                outputs = entry.get("outputs") if isinstance(entry.get("outputs"), dict) else {}
                images = self._extract_images_from_outputs(outputs)
                if images:
                    if callable(progress_cb):
                        progress_cb(0.95, "downloading")
                    return images
                if status.get("completed"):
                    raise RuntimeError("ComfyUI completed without output images")

            if callable(progress_cb):
                stage, pct = self._estimate_progress(prompt_id, started)
                progress_cb(pct, stage)
            time.sleep(poll_s)

        self.interrupt(prompt_id)
        raise TimeoutError(f"ComfyUI timed out after {self.cfg.comfy_job_timeout_s:.0f}s")

    def _estimate_progress(self, prompt_id: str, started: float) -> tuple[str, float]:
        elapsed = max(0.0, time.monotonic() - started)
        try:
            q = self.get_queue_state()
            running = q.get("queue_running") or []
            pending = q.get("queue_pending") or []
            is_running = any(isinstance(row, (list, tuple)) and len(row) > 1 and row[1] == prompt_id for row in running)
            is_pending = any(isinstance(row, (list, tuple)) and len(row) > 1 and row[1] == prompt_id for row in pending)
            if is_pending and not is_running:
                return "queued_in_comfy", 0.2
        except Exception:
            pass
        # MiniMax H3 typically takes 50-75s at 4MP; smoothly cap estimate at 0.90 until output arrives.
        est = min(0.90, 0.25 + (elapsed / 75.0) * 0.65)
        return "generating", round(est, 2)

    def _extract_images_from_outputs(self, outputs: Dict[str, Any]) -> list[Dict[str, Any]]:
        collected: list[Dict[str, Any]] = []
        for node_out in outputs.values():
            if not isinstance(node_out, dict):
                continue
            for item in node_out.get("images") or []:
                if not isinstance(item, dict) or not item.get("filename"):
                    continue
                raw = self.download_image(
                    str(item["filename"]),
                    str(item.get("subfolder") or ""),
                    str(item.get("type") or "output"),
                )
                collected.append(
                    {
                        "filename": str(item["filename"]),
                        "subfolder": str(item.get("subfolder") or ""),
                        "bytes": raw,
                    }
                )
        return collected
