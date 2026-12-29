from __future__ import annotations
from fastapi import APIRouter, HTTPException
from typing import Any


def get_analysis_router(processor: Any, base_url: str) -> APIRouter:
    r = APIRouter(tags=["vlm-analysis"])

    @r.post("/ask", tags=["vision"], summary="Ask the VLM a question about the current scene")
    def ask_vlm(body: dict):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")

        question = body.get("question", "").strip()
        if not question:
            raise HTTPException(status_code=400, detail="question required")
        return processor.surroundings.look(question)

    @r.post("/analyze", tags=["analysis"], summary="Analyze single frame (local)")
    def analyze_snapshot():
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        if not processor.is_local_camera_available():
            raise HTTPException(status_code=503, detail="camera_unavailable")
        results = processor.analyze_snapshot()
        return {"results": results}

    @r.post("/ocr", tags=["analysis"], summary="Read the text in the current camera picture")
    def ocr_endpoint(body: dict | None = None):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        languages = (body or {}).get("languages")
        return processor.read_text([str(x) for x in languages] if isinstance(languages, list) else None)

    return r
