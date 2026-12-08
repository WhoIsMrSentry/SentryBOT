from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger("agent.tools.display")


class DisplayToolsMixin:
    """Display screen and PC ComfyUI image generation tools for ToolRegistry."""

    def generate_display_image(
        self,
        prompt: str,
        aspect_ratio: str = "16:9",
        style: str = "",
    ) -> str:
        """Trigger asynchronous high-quality image generation via Gateway `/display/generate`."""
        cleaned = str(prompt or "").strip()
        if not cleaned:
            return "Error: prompt must not be empty."
        payload: Dict[str, Any] = {
            "prompt": cleaned,
            "aspect_ratio": str(aspect_ratio or "16:9").strip(),
            "wait": False,
        }
        if str(style or "").strip():
            payload["style"] = str(style).strip()
        try:
            resp = self._http.post("display/generate", json_data=payload, timeout=15.0)
            if resp.status_code == 200:
                body = resp.json() if resp.content else {}
                job = body.get("job") if isinstance(body, dict) else None
                if isinstance(job, dict):
                    jid = job.get("job_id", "unknown")
                    status = job.get("status", "queued")
                    return (
                        f"Display image generation started asynchronously (job_id={jid}, status={status}). "
                        "Inform the user it is being prepared in high quality (~1 minute) and will appear on the display once ready."
                    )
                return "Display image generation queued."
            detail = ""
            try:
                detail = str((resp.json() or {}).get("detail", ""))
            except Exception:
                detail = resp.text[:200] if getattr(resp, "text", "") else ""
            return f"Display image generation unavailable (HTTP {resp.status_code}): {detail}".strip()
        except Exception as exc:
            return f"Display image generation failed: {exc}"

    def get_display_status(self, job_id: str = "") -> str:
        """Query an active display generation job or current display screen state."""
        jid = str(job_id or "").strip()
        try:
            if jid:
                resp = self._http.get(f"display/jobs/{jid}", timeout=3.0)
                if resp.status_code == 200:
                    data = resp.json()
                    job = data.get("job") if isinstance(data, dict) else None
                    if isinstance(job, dict):
                        pct = int(round(float(job.get("progress", 0.0) or 0.0) * 100))
                        return (
                            f"Display job {jid}: status={job.get('status')}, "
                            f"stage={job.get('stage')}, progress={pct}%, error={job.get('error') or 'none'}"
                        )
                return f"Display job lookup failed: HTTP {resp.status_code}"

            resp = self._http.get("display/status", timeout=3.0)
            if resp.status_code == 200:
                data = resp.json()
                sink = data.get("sink") if isinstance(data, dict) else {}
                cur = sink.get("current") if isinstance(sink, dict) else None
                active = data.get("active_jobs", 0) if isinstance(data, dict) else 0
                if isinstance(cur, dict):
                    return (
                        f"Display backend={sink.get('backend')}, active_jobs={active}, "
                        f"current={cur.get('width')}x{cur.get('height')} ({cur.get('source')})"
                    )
                return f"Display backend={sink.get('backend', 'virtual')}, active_jobs={active}, screen=empty"
            return f"Display status failed: HTTP {resp.status_code}"
        except Exception as exc:
            return f"Display status failed: {exc}"
