from __future__ import annotations

import inspect
import logging
import re
import threading
import time
from functools import partial
from typing import Any, Callable, Dict, List, Optional, Tuple

from modules.common.model_roles import ROLE_CODER
from modules.common.abortable import Abandoned, call, iterate
from modules.common.model_queue import PERSON
from modules.common.ollama_compat import call_ollama_chat, chat_accepts_kwarg

from .agent_provider_parser import (
    build_provider_tool_instruction,
    parse_provider_tool_call,
)
from .written_calls import FEELING_TOOL, WrittenCalls, only_feelings

logger = logging.getLogger("agent.orchestrator")

_CLAUSE_WORDS = 3

# "17:23", "36.4", "1.500" and "3. kat" stay whole: after a digit a mark ends something only when what follows shows it.
_END = r"(?:[!?…\n]|(?<!\d)\.)[.!?…\n]*|(?<=\d)\.(?=\s+[^\s\da-zçğıöşü])"
_SENTENCE_END = re.compile(f"({_END})")
_CLAUSE_END = re.compile(rf"(?:—|(?<!\d)[,;:–]|[,;:–](?=\s))[,;:—–\n]*|{_END}")


class AgentStreamingMixin:
    """Sentence-by-sentence streaming parser and runtime model selector."""

    ollama_client: Any
    provider_client: Any
    llm_provider: str
    clm_fallback_enabled: bool
    clm_fallback_model: str
    fallback_on_missing_model: bool
    persona_stream_enabled: bool
    _cached_model_names: List[str]
    _cached_model_names_ts: float


    def _build_provider_tool_instruction(self, tools: List[Dict[str, Any]]) -> str:
        return build_provider_tool_instruction(tools)

    def _parse_provider_tool_call(self, content: str, tools: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        return parse_provider_tool_call(content, tools)

    def _list_ollama_models(self) -> List[str]:
        now = time.time()
        if now - self._cached_model_names_ts < 30.0 and self._cached_model_names:
            return list(self._cached_model_names)

        names: List[str] = []
        if self.ollama_client is not None and hasattr(self.ollama_client, "list"):
            try:
                raw = self.ollama_client.list()
                items = raw.get("models", []) if isinstance(raw, dict) else []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name", "")).strip()
                    if name:
                        names.append(name)
            except Exception:
                names = []

        self._cached_model_names = names
        self._cached_model_names_ts = now
        return list(names)

    def _pick_runtime_model(self, preferred_model: str) -> str:
        model = str(preferred_model or "").strip()
        if self.llm_provider != "ollama":
            return model

        if not self.clm_fallback_enabled or not self.fallback_on_missing_model:
            return model

        fallback = str(self.clm_fallback_model or "").strip()
        if not model or not fallback or fallback == model:
            return model

        available = self._list_ollama_models()
        if available and model not in available and fallback in available:
            logger.warning("Primary model '%s' is missing. Switching to fallback '%s'.", model, fallback)
            return fallback
        return model

    def _show_feeling(self, emotion: str) -> None:
        """Face and lights change while the first sentence is still being written; the answer does not wait."""
        execute = getattr(getattr(self, "tool_registry", None), "execute", None)
        if emotion != "neutral" and callable(execute):
            show = partial(execute, FEELING_TOOL, {"emotion": emotion})
            threading.Thread(target=show, name="agent-feeling", daemon=True).start()

    def _may_begin_with_a_clause(self) -> bool:
        waiting = getattr(self, "_turn_waiting_word", None)
        return not getattr(self, "_active_bridge_translation", False) and not (waiting and waiting.is_heard)

    @staticmethod
    def _has_unclosed_paren(text: str) -> bool:
        return text.count("(") > text.count(")")

    def _first_clause(self, buffer: str) -> Tuple[str, str]:
        """The beginning that can be spoken already. Before a comma it needs a few words: "Anıtkabir," alone sounds cut."""
        if len(buffer) < 12 and len(buffer.split()) < 2:
            return "", buffer
        for end in _CLAUSE_END.finditer(buffer):
            clause = buffer[: end.end()].strip()
            whole = end.group()[0] in ".!?…\n"
            if len(clause) >= 4 and (whole or len(clause.split()) >= _CLAUSE_WORDS) and not self._has_unclosed_paren(clause):
                return clause, buffer[end.end() :].lstrip()
        return "", buffer

    def _extract_ready_sentences(
        self,
        buffer: str,
        *,
        is_first_chunk: bool = False,
        allow_first_clause_split: bool = True,
    ) -> Tuple[List[str], str]:
        if not buffer:
            return [], ""
        # Wait for closing ')' on stage-direction/parenthetical prefixes before emitting a split fragment
        if len(buffer) < 240 and self._has_unclosed_paren(buffer):
            return [], buffer

        # Ultra low-latency first clause break (disabled during bridge translation to avoid literal fragments)
        if is_first_chunk and allow_first_clause_split:
            first_clause, remainder = self._first_clause(buffer)
            if first_clause:
                return [first_clause], remainder

        parts = _SENTENCE_END.split(buffer)
        if len(parts) <= 1:
            return [], buffer

        sentences: List[str] = []
        i = 0
        while i < len(parts) - 1:
            chunk = parts[i] + parts[i + 1]
            if self._has_unclosed_paren(chunk) and i + 2 < len(parts):
                parts[i + 2] = chunk + parts[i + 2]
                i += 2
                continue
            c_clean = chunk.strip()
            if c_clean:
                sentences.append(c_clean)
            i += 2

        remainder = parts[-1] if len(parts) % 2 == 1 else ""
        return sentences, remainder

    @staticmethod
    def _chat_accepts_priority(client: Any) -> bool:
        return chat_accepts_kwarg(client, "priority")

    def _request(
        self,
        runtime_model: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        options: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Arguments of one Ollama request, the same for a streamed and a plain answer."""
        request: Dict[str, Any] = {"model": runtime_model, "messages": messages}
        if tools:
            request["tools"] = tools
        if options:
            request["options"] = options
        # Thinking first costs seconds before the first word; only coding questions are worth it.
        think = getattr(self, "ollama_think", None)
        if getattr(self, "_turn_role", "") != ROLE_CODER:
            think = getattr(self, "chat_think", think)
        if think is not None:
            request["think"] = think
        keep_alive = getattr(self, "ollama_keep_alive", None)
        if keep_alive is not None:
            request["keep_alive"] = keep_alive
        if self._chat_accepts_priority(self.ollama_client):
            request["priority"] = PERSON  # a person is waiting: ahead of background work
        return request

    def _chat_maybe_stream(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        options: Optional[Dict[str, Any]],
        on_sentence: Optional[Callable[..., None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        if callable(cancel_check) and cancel_check():
            return {"message": {"role": "assistant", "content": ""}, "cancelled": True}
        # Enable streaming when on_sentence callback is provided unless explicitly forced off
        if (
            not on_sentence
            or getattr(self, "llm_provider", "ollama") != "ollama"
            or getattr(self, "persona_stream_enabled", None) is False
        ):
            try:
                return call(lambda: self._chat_turn(model, messages, tools, options), cancel_check)
            except Abandoned:
                return {"message": {"role": "assistant", "content": ""}, "cancelled": True}
        return self._stream_turn_sentence_by_sentence(
            model,
            messages,
            tools,
            options,
            on_sentence=on_sentence,
            cancel_check=cancel_check,
        )

    def _stream_turn_sentence_by_sentence(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        options: Optional[Dict[str, Any]],
        on_sentence: Optional[Callable[..., None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        if callable(cancel_check) and cancel_check():
            return {"message": {"role": "assistant", "content": ""}, "cancelled": True}
        if not on_sentence:
            return self._chat_turn(model, messages, tools, options)

        runtime_model = self._pick_runtime_model(model)
        full_text: List[str] = []
        thinking_parts: List[str] = []
        collected_tool_calls: List[Dict[str, Any]] = []
        registry = getattr(self, "tool_registry", None)
        written = WrittenCalls(tools, registry.get_tool_names() if hasattr(registry, "get_tool_names") else ())
        feeling = ""
        buffer: str = ""
        first_token_ts: Optional[float] = None
        t0 = time.time()
        sentence_idx = 0
        is_first_chunk = True
        emitted: List[str] = []
        enough = False  # the answer is long enough, the model can stop
        done_reason = ""
        eval_count = 0

        def _emit(s: str) -> None:
            nonlocal sentence_idx, is_first_chunk, enough
            emitted.append(s)
            try:
                sig = inspect.signature(on_sentence)
                enough = (on_sentence(s, sentence_idx) if len(sig.parameters) >= 2 else on_sentence(s)) is False
            except Exception:
                try:
                    on_sentence(s, sentence_idx)
                except Exception:
                    try:
                        on_sentence(s)
                    except Exception:
                        pass
            sentence_idx += 1
            is_first_chunk = False

        try:
            request = self._request(runtime_model, messages, tools, options)
            for chunk in iterate(
                lambda: call_ollama_chat(self.ollama_client, stream=True, **request),
                cancel_check,
                quiet_s=float(getattr(self, "stream_quiet_s", 0.0) or 0.0),
                still_there=getattr(self, "_ollama_answers", None),
                checks=int(getattr(self, "stream_checks", 2)),
            ):
                if first_token_ts is None:
                    first_token_ts = time.time()
                chunk_done_reason = (
                    chunk.get("done_reason") if isinstance(chunk, dict) else getattr(chunk, "done_reason", None)
                )
                if chunk_done_reason:
                    done_reason = str(chunk_done_reason)
                chunk_eval = chunk.get("eval_count") if isinstance(chunk, dict) else getattr(chunk, "eval_count", None)
                if chunk_eval is not None:
                    try:
                        eval_count = max(eval_count, int(chunk_eval))
                    except (TypeError, ValueError):
                        pass
                msg_chunk = chunk.get("message", {}) if isinstance(chunk, dict) else {}
                if not msg_chunk and hasattr(chunk, "message"):
                    raw_msg = getattr(chunk, "message")
                    msg_chunk = raw_msg if isinstance(raw_msg, dict) else {
                        "content": getattr(raw_msg, "content", ""),
                        "thinking": getattr(raw_msg, "thinking", ""),
                        "tool_calls": getattr(raw_msg, "tool_calls", None),
                    }
                chunk_thinking = msg_chunk.get("thinking", "")
                if chunk_thinking:
                    thinking_parts.append(str(chunk_thinking))
                chunk_calls = msg_chunk.get("tool_calls") or []
                if chunk_calls:
                    collected_tool_calls.extend(chunk_calls)
                content = msg_chunk.get("content", "")
                if not content:
                    continue
                content = written.feed(content)
                if written.feeling and not feeling:
                    feeling = written.feeling
                    self._show_feeling(feeling)
                full_text.append(content)
                if emitted or only_feelings(collected_tool_calls + written.calls):
                    buffer += content
                    allow_clause = self._may_begin_with_a_clause()
                    sentences, buffer = self._extract_ready_sentences(
                        buffer,
                        is_first_chunk=is_first_chunk,
                        allow_first_clause_split=allow_clause,
                    )
                    for sentence in sentences:
                        _emit(sentence)
                        if enough:
                            break
                if enough:
                    break

            if callable(cancel_check) and cancel_check():
                return {"message": {"role": "assistant", "content": ""}, "cancelled": True}

            if not enough:
                rest = written.finish(is_answer=only_feelings(collected_tool_calls))
                full_text.append(rest)
                collected_tool_calls.extend(written.calls)
                if emitted or only_feelings(collected_tool_calls):
                    rem = (buffer + rest).strip()
                    if rem:
                        _emit(rem)

            final_content = " ".join(emitted) if enough else "".join(full_text)
            msg_out: Dict[str, Any] = {
                "role": "assistant",
                "content": final_content,
            }
            if thinking_parts:
                msg_out["thinking"] = "".join(thinking_parts)
            if written.feeling:
                msg_out["feeling"] = written.feeling
                if not feeling:  # the answer was nothing else
                    self._show_feeling(written.feeling)
            if collected_tool_calls:
                msg_out["tool_calls"] = collected_tool_calls
            out: Dict[str, Any] = {
                "message": msg_out,
                "latency": {
                    "ttft_ms": int((first_token_ts - t0) * 1000) if first_token_ts else 0,
                    "total_ms": int((time.time() - t0) * 1000),
                },
            }
            if done_reason:
                out["done_reason"] = done_reason
            if eval_count > 0:
                out["eval_count"] = eval_count
            return out
        except Exception as exc:
            if callable(cancel_check) and cancel_check():
                return {"message": {"role": "assistant", "content": ""}, "cancelled": True}
            is_transport = getattr(self, "_is_provider_transport_error", None)
            if callable(is_transport) and is_transport(exc):
                raise  # asking the same dead server again would only add silence
            logger.warning("Streaming chat failed, falling back to sync: %s", exc)
            return self._chat_turn(model, messages, tools, options)
