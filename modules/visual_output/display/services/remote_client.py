from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlencode

import requests

logger = logging.getLogger("display.remote_client")


class RemoteImageGenClient:
    """HTTP client communicating with PC-side `remote_image_server`."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        c = dict(cfg or {})
        self.enabled = bool(c.get("enabled", False))
        self.endpoint = str(c.get("endpoint", "http://whoismrsentry.local:8092") or "").strip().rstrip("/")
        self.auth_token = str(c.get("auth_token", "") or "").strip()
        self.timeout_s = max(2.0, float(c.get("timeout_s", 15.0) or 15.0))
        self.poll_interval_s = max(0.2, float(c.get("poll_interval_s", 1.5) or 1.5))
        self.max_wait_s = max(10.0, float(c.get("max_wait_s", 240.0) or 240.0))
        self._session = requests.Session()

    def _headers(self) -> Dict[str, str]:
        if self.auth_token:
            return {"X-Auth-Token": self.auth_token}
        return {}

    def health(self) -> Dict[str, Any]:
        if not self.enabled or not self.endpoint:
            return {"enabled": self.enabled, "reachable": False, "reason": "disabled_or_unconfigured"}
        try:
            resp = self._session.get(f"{self.endpoint}/healthz", headers=self._headers(), timeout=2.0)
            if resp.status_code == 200:
                body = resp.json() if resp.content else {}
                return {"enabled": True, "reachable": True, "remote": body}
            return {"enabled": True, "reachable": False, "error": f"http_{resp.status_code}"}
        except Exception as exc:
            return {"enabled": True, "reachable": False, "error": str(exc)}

    def submit_generate(
        self,
        *,
        prompt: str,
        aspect_ratio: Optional[str] = None,
        megapixels: Optional[float] = None,
        style: str = "",
        enhance_prompt: Optional[bool] = None,
        seed: Optional[int] = None,
        steps: Optional[int] = None,
        target_width: Optional[int] = None,
        target_height: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not self.enabled or not self.endpoint:
            raise RuntimeError("remote_image_gen is disabled or endpoint is empty")
        payload: Dict[str, Any] = {"prompt": str(prompt or "").strip(), "wait": False}
        if aspect_ratio:
            payload["aspect_ratio"] = aspect_ratio
        if megapixels is not None:
            payload["megapixels"] = float(megapixels)
        if style:
            payload["style"] = style
        if enhance_prompt is not None:
            payload["enhance_prompt"] = bool(enhance_prompt)
        if seed is not None:
            payload["seed"] = int(seed)
        if steps is not None:
            payload["steps"] = int(steps)
        if target_width and target_width > 0:
            payload["target_width"] = int(target_width)
        if target_height and target_height > 0:
            payload["target_height"] = int(target_height)

        resp = self._session.post(
            f"{self.endpoint}/image/generate",
            json=payload,
            headers=self._headers(),
            timeout=self.timeout_s,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"remote image server error ({resp.status_code}): {resp.text[:300]}")
        return dict(resp.json())

    def get_job(self, remote_job_id: str) -> Dict[str, Any]:
        resp = self._session.get(
            f"{self.endpoint}/image/jobs/{remote_job_id}",
            headers=self._headers(),
            timeout=self.timeout_s,
        )
        resp.raise_for_status()
        return dict(resp.json())

    def download_image(
        self,
        remote_job_id: str,
        *,
        max_width: Optional[int] = None,
        max_height: Optional[int] = None,
        image_format: str = "png",
        fit: str = "contain",
    ) -> Tuple[bytes, str]:
        params: Dict[str, Any] = {"format": image_format, "fit": fit}
        if max_width and max_width > 0:
            params["max_width"] = int(max_width)
        if max_height and max_height > 0:
            params["max_height"] = int(max_height)
        qs = urlencode(params)
        resp = self._session.get(
            f"{self.endpoint}/image/jobs/{remote_job_id}/image?{qs}",
            headers=self._headers(),
            timeout=max(30.0, self.timeout_s),
        )
        resp.raise_for_status()
        mime = str(resp.headers.get("content-type") or f"image/{image_format}").split(";", 1)[0].strip()
        return resp.content, mime

    def cancel_job(self, remote_job_id: str) -> Dict[str, Any]:
        try:
            resp = self._session.post(
                f"{self.endpoint}/image/jobs/{remote_job_id}/cancel",
                headers=self._headers(),
                timeout=self.timeout_s,
            )
            if resp.status_code == 200:
                return dict(resp.json())
        except Exception as exc:
            logger.debug("Remote job cancel failed for %s: %s", remote_job_id, exc)
        return {"ok": False}
