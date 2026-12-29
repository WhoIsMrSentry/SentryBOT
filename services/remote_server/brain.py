"""Ollama behind the key: the robot talks to it as if it stood in front of it, but cannot load or delete models."""
from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Dict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
import httpx

_READ = frozenset({"tags", "ps", "version"})
_ASK = frozenset({"chat", "generate", "embed", "embeddings", "show"})


async def _until_hung_up(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _passed_on(answer: httpx.Response) -> AsyncIterator[bytes]:
    try:
        async for part in answer.aiter_raw():
            yield part
    finally:
        await answer.aclose()


class Brain:
    def __init__(self, settings: Dict[str, Any]) -> None:
        self._url = settings["ollama_url"].rstrip("/")
        patience = httpx.Timeout(settings["brain"]["answer_timeout_s"], connect=5.0)
        self._ollama = httpx.AsyncClient(base_url=self._url, timeout=patience, limits=httpx.Limits(max_connections=20))
        self.router = APIRouter(tags=["brain"])
        self.router.add_api_route("/api/{act}", self.read, methods=["GET"])
        self.router.add_api_route("/api/{act}", self.ask, methods=["POST"])

    async def close(self) -> None:
        await self._ollama.aclose()

    async def read(self, act: str) -> Response:
        if act not in _READ:
            raise HTTPException(404)
        try:
            answer = await self._ollama.get(f"/api/{act}", timeout=5.0)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"Ollama does not answer: {exc}") from exc
        return Response(answer.content, answer.status_code, media_type=answer.headers.get("content-type"))

    async def ask(self, act: str, request: Request) -> Response:
        if act not in _ASK:
            raise HTTPException(404)
        question = self._ollama.build_request("POST", f"/api/{act}", content=await request.body(),
                                              headers={"Content-Type": "application/json"})
        answering = asyncio.create_task(self._ollama.send(question, stream=True))
        hung_up = asyncio.create_task(_until_hung_up(request))
        # Without this an answer that is not streamed would be written to its end for nobody
        await asyncio.wait({answering, hung_up}, return_when=asyncio.FIRST_COMPLETED)
        if not answering.done():
            answering.cancel()
            return Response(status_code=499)
        hung_up.cancel()
        try:
            answer = answering.result()
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"Ollama does not answer: {exc}") from exc
        return StreamingResponse(_passed_on(answer), answer.status_code, media_type=answer.headers.get("content-type"))

    def health(self) -> Dict[str, Any]:
        try:
            models = httpx.get(f"{self._url}/api/tags", timeout=3.0).json()["models"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            return {"ready": False, "problem": f"Ollama does not answer: {exc}"}
        return {"ready": bool(models), "models": [model["name"] for model in models]}
