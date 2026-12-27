from __future__ import annotations

import os as _sentrybot_agent_turn_os

def _sentrybot_agent_turn_target_model() -> str:
    from modules.common.model_roles import DEFAULT_CHAT_MODEL

    return (
        _sentrybot_agent_turn_os.environ.get("SENTRYBOT_OLLAMA_MODEL")
        or _sentrybot_agent_turn_os.environ.get("SENTRYBOT_MODEL")
        or _sentrybot_agent_turn_os.environ.get("SENTRYBOT_LLM_MODEL")
        or DEFAULT_CHAT_MODEL
    ).strip()

def _sentrybot_normalize_agent_turn_model(model) -> str:
    target = _sentrybot_agent_turn_target_model()
    value = str(model or "").strip()

    if (
        not value
        or value == "qwen2.5:3b"
        or value == "qwen2.5"
        or value == "qwen2.5:latest"
        or value.startswith("qwen2.5:")
    ):
        return target

    return value



import json
import logging
import re
import threading
from functools import partial
from typing import Any, Callable, Dict, List, Optional, Tuple

from .look_first import ASK_TOOL, LOOKING_TOOLS, SEEN_ALREADY
from .agent_streaming import AgentStreamingMixin
from .agent_subagents import AgentSubagentsMixin
from .empty_promises import correction, empty_promise
from .introductions import may_introduce_somebody
from .tool_picker import FIND_TOOL, NOTHING_TO_ADD, schema_name
from .turn_speech import TurnSpeech
from .written_calls import FEELING_TOOL, only_feelings, read_answer
from modules.common.abortable import Abandoned, call as call_abortable
from modules.common.ollama_compat import call_ollama_chat

logger = logging.getLogger("agent.orchestrator")

_GEMMA_RAW_TOOL_CALL_RE = re.compile(r"^\s*[a-z_][a-z0-9_]*\{[^{}]*\}\s*$", re.IGNORECASE | re.DOTALL)


def _extract_usable_reply(text: Any) -> str:
    """Return non-empty spoken text after removing leaked control tags or raw tool calls."""
    raw = str(text or "").strip()
    if not raw or _GEMMA_RAW_TOOL_CALL_RE.match(raw):
        return ""
    try:
        from modules.ai_provider.services.tags import strip_speech_control_artifacts

        cleaned = strip_speech_control_artifacts(raw)
    except Exception:
        cleaned = raw
    cleaned = cleaned.strip()
    if not cleaned or _GEMMA_RAW_TOOL_CALL_RE.match(cleaned):
        return ""
    return cleaned


class AgentTurnMixin(AgentStreamingMixin, AgentSubagentsMixin):
    """Multi-turn LLM and tool execution logic for AgentOrchestrator."""

    ollama_client: Any
    provider_client: Any
    provider_name: str
    llm_provider: str
    clm_fallback_enabled: bool
    clm_fallback_model: str
    fallback_on_missing_model: bool
    fallback_on_error: bool
    ollama_think: Any
    ollama_keep_alive: Any
    temperature: float
    num_ctx: int
    chat_num_predict: int
    max_steps: int
    subagent_max_steps: int
    subagent_workers: int
    persona_system_prompt: str
    persona_num_predict: int
    persona_stream_enabled: bool
    chat_history: List[Dict[str, Any]]
    subagent_profiles: Dict[str, Any]
    last_routed_subagents: List[str]
    tool_registry: Any
    router: Any
    progress_manager: Any
    _cached_model_names: List[str]
    _cached_model_names_ts: float

    def _chat_via_provider(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        options: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if self.provider_client is None:
            raise RuntimeError(f"Provider client not initialized for {self.llm_provider}")

        provider_messages: List[Dict[str, str]] = []
        for msg in messages:
            role = str(msg.get("role", "user"))
            content = str(msg.get("content", ""))
            if role == "assistant" and not content.strip() and msg.get("tool_calls"):
                try:
                    calls = [
                        {
                            "tool": t.get("function", {}).get("name", ""),
                            "arguments": t.get("function", {}).get("arguments", {}),
                        }
                        for t in msg.get("tool_calls", [])
                    ]
                    content = f"[tool_call] {json.dumps(calls, ensure_ascii=False)}"
                except Exception:
                    content = "[tool_call]"
            elif role == "tool":
                tool_name = str(msg.get("name", "")).strip()
                content = f"[tool_result {tool_name}] {content}"
                role = "user"
            provider_messages.append({"role": role, "content": content})

        tool_list = tools or []
        if tool_list and provider_messages:
            tool_instruction = self._build_provider_tool_instruction(tool_list)
            if tool_instruction:
                has_system = False
                for item in provider_messages:
                    if item.get("role") == "system":
                        item["content"] = f"{item.get('content', '')}\n\n{tool_instruction}".strip()
                        has_system = True
                        break
                if not has_system:
                    provider_messages.insert(0, {"role": "system", "content": tool_instruction})

        res = self.provider_client.chat(
            messages=provider_messages,
            model=model or self.provider_client.model,
            options=options,
        )
        text = str(res.get("text", "")).strip()
        parsed_call = self._parse_provider_tool_call(text, tool_list) if tool_list else None
        if parsed_call:
            return {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": parsed_call["name"],
                                "arguments": parsed_call["arguments"],
                            }
                        }
                    ],
                }
            }
        return {"message": {"role": "assistant", "content": text}}

    def _chat_turn(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        options: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        model = _sentrybot_normalize_agent_turn_model(model)
        if self.llm_provider != "ollama":
            try:
                return self._chat_via_provider(model, messages, tools, options)
            except Exception as exc:
                if not self.fallback_on_error:
                    raise
                logger.warning("Primary provider %s failed (%s), falling back to Ollama", self.llm_provider, exc)

        runtime_model = self._pick_runtime_model(model)
        kwargs = self._request(runtime_model, messages, tools, options)
        try:
            return call_ollama_chat(self.ollama_client, **kwargs)
        except Exception as exc:
            fallback = str(self.clm_fallback_model or "").strip()
            if (
                self.clm_fallback_enabled
                and self.fallback_on_error
                and fallback
                and runtime_model != fallback
            ):
                logger.warning("Ollama call failed with '%s' (%s). Retrying with fallback '%s'.", runtime_model, exc, fallback)
                kwargs["model"] = fallback
                return call_ollama_chat(self.ollama_client, **kwargs)
            raise

    def _look_before_answering(
        self, messages: List[Dict[str, Any]], executed: List[Dict[str, Any]], asked: bool,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        """Somebody asks what is in view: look now, the model then answers from what is there."""
        eyes = getattr(self, "look_first", None)
        if eyes is None:
            return
        eyes.looked = False
        words = getattr(self, "_turn_words", ("", ""))[0]
        if not asked or not eyes.is_wanted(words, getattr(self, "_last_system1_fast_path_decision", None)):
            return
        turn_thread = threading.get_ident()
        try:
            seen, _, _ = call_abortable(partial(self._use_tool, ASK_TOOL, {"question": words}, None, [], 0), cancel_check)
        except Abandoned:
            return
        finally:
            if cancel_check is not None:
                self._active_turn_thread_id = turn_thread
        eyes.looked = True
        messages += eyes.as_called(words, str(seen))
        executed.append({"tool": ASK_TOOL, "args": {"question": words}, "result": seen})

    def _offer_tools(self, every_tool: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        eyes = getattr(self, "look_first", None)
        has_looked = eyes is not None and eyes.looked
        if has_looked:
            every_tool = eyes.without_looking(every_tool)
        picker = getattr(self, "tool_picker", None)
        if picker is None:
            return every_tool
        words, translation = getattr(self, "_turn_words", ("", ""))
        hint = getattr(getattr(self, "_last_system1_fast_path_decision", None), "suggested_tool", None)
        hints = [str(hint)] if hint and not has_looked else []
        if may_introduce_somebody(words, getattr(self.tool_registry, "heard_before", "")):
            hints.append("remember_person")
        return picker.pick(words, every_tool, hints=hints, translation=translation)

    def _use_tool(
        self, name: str, args: Dict[str, Any], recovery: Any, tool_names: List[str], step: int
    ) -> Tuple[Any, Dict[str, Any], bool]:
        """Run one tool: (result, recovery details, stop the turn). The thread it runs in belongs to the turn."""
        if getattr(self, "_active_turn_token", ""):
            self._active_turn_thread_id = threading.get_ident()
        if name in LOOKING_TOOLS and getattr(getattr(self, "look_first", None), "looked", False):
            return SEEN_ALREADY, {}, False
        decision = getattr(self, "_last_system1_fast_path_decision", None)
        out = self.tool_registry.execute(name, args, system1_hint=getattr(decision, "suggested_tool", None))
        if recovery is None:
            return out, {}, False
        try:
            out, meta, stop = recovery.handle(
                name, args, out, execute_fn=self.tool_registry.execute, available_tools=tool_names, iteration=step
            )
            return out, meta or {}, stop
        except Exception as exc:
            logger.debug("native tool recovery skipped: %s", exc)
            return out, {}, False

    def _run_native_history_loop(
        self,
        active_model: str,
        messages: List[Dict[str, Any]],
        actions_out: Optional[List[Dict[str, Any]]] = None,
        num_predict: Optional[int] = None,
        on_sentence: Optional[Callable[[str, int], None]] = None,
        max_steps: int = 4,
        trace_id: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Tuple[str, int]:
        def _as_dict(value: Any) -> Dict[str, Any]:
            if isinstance(value, dict):
                return value
            if hasattr(value, "model_dump"):
                try:
                    dumped = value.model_dump()
                    return dumped if isinstance(dumped, dict) else {}
                except Exception:
                    return {}
            if hasattr(value, "dict"):
                try:
                    dumped = value.dict()
                    return dumped if isinstance(dumped, dict) else {}
                except Exception:
                    return {}
            try:
                dumped = dict(value)
                return dumped if isinstance(dumped, dict) else {}
            except Exception:
                return {}

        def _normalize_args(raw_args: Any) -> Dict[str, Any]:
            if isinstance(raw_args, dict):
                return raw_args
            if isinstance(raw_args, str):
                raw_args = raw_args.strip()
                if not raw_args:
                    return {}
                try:
                    parsed = json.loads(raw_args)
                    return parsed if isinstance(parsed, dict) else {}
                except Exception:
                    logger.warning("Could not parse tool arguments as JSON: %s", raw_args[:200])
                    return {}
            return {}

        def _normalize_tool_calls(raw_calls: Any) -> List[Dict[str, Any]]:
            if not raw_calls:
                return []
            normalized: List[Dict[str, Any]] = []
            for raw_call in raw_calls:
                call = _as_dict(raw_call)
                function = _as_dict(call.get("function", {}))
                if not function and hasattr(raw_call, "function"):
                    function = _as_dict(getattr(raw_call, "function"))
                name = str(function.get("name", "") or call.get("name", "")).strip()
                args = _normalize_args(function.get("arguments", call.get("arguments", {})))
                if not name:
                    continue
                normalized.append({"function": {"name": name, "arguments": args}})
            return normalized

        every_tool = self.tool_registry.get_tool_schema()
        tools = self._offer_tools(every_tool)
        options: Dict[str, Any] = {
            "temperature": self.temperature,
            "num_predict": num_predict or self.chat_num_predict,
            "num_ctx": self.num_ctx,
        }
        executed = actions_out if actions_out is not None else []
        step_count = 0
        final_content = ""
        last_nonempty_content = ""
        last_res_dict: Dict[str, Any] = {}
        last_msg: Dict[str, Any] = {}
        recovery_handler = None
        if hasattr(self, "_native_tool_recovery_factory"):
            try:
                recovery_handler = self._native_tool_recovery_factory(
                    goal_id=str(trace_id or "native_turn")
                )
            except Exception:
                recovery_handler = None
        available_tool_names = (
            self.tool_registry.get_tool_names() if hasattr(self.tool_registry, "get_tool_names") else []
        )

        speech = self._turn_speech(on_sentence, executed)

        while step_count < max_steps:
            if callable(cancel_check) and cancel_check():
                return "", step_count
            step_count += 1
            step_on_sentence = speech.for_step()
            try:
                res = self._chat_maybe_stream(
                    active_model,
                    messages,
                    tools,
                    options,
                    on_sentence=step_on_sentence,
                    cancel_check=cancel_check,
                )
            except TypeError:
                res = self._chat_maybe_stream(
                    active_model,
                    messages,
                    tools,
                    options,
                    on_sentence=step_on_sentence,
                )
            res_dict = _as_dict(res)
            if res_dict.get("cancelled") or (callable(cancel_check) and cancel_check()):
                return "", step_count
            msg = _as_dict(res_dict.get("message", {}))
            if not msg and hasattr(res, "message"):
                msg = _as_dict(getattr(res, "message"))
            last_res_dict = res_dict
            last_msg = msg
            content = str(msg.get("content", "") or "")
            tool_calls = _normalize_tool_calls(msg.get("tool_calls", []))
            # a streamed answer has nothing left to find
            content, written = read_answer(content, tools, only_feelings(tool_calls), available_tool_names)
            tool_calls += written.calls
            if written.feeling:
                self._show_feeling(written.feeling)
            feeling = str(msg.get("feeling") or written.feeling)
            if feeling:
                executed.append({"tool": FEELING_TOOL, "args": {"emotion": feeling}, "result": "shown"})
            if _extract_usable_reply(content):
                last_nonempty_content = content

            assistant_msg: Dict[str, Any] = {"role": "assistant", "content": content}
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            messages.append(assistant_msg)

            if not tool_calls:
                final_content = content if _extract_usable_reply(content) else last_nonempty_content
                promise = empty_promise(final_content, executed, speech.asked) if speech.checks else ""
                if not promise:
                    break
                logger.info("The model said it did something without doing it, asking again: %s", promise)
                speech.checks = False
                max_steps += 1
                last_nonempty_content = ""
                messages.append({"role": "user", "content": correction(promise, executed, speech.asked)})
                continue

            stop_loop = False
            for call in tool_calls:
                if callable(cancel_check) and cancel_check():
                    return "", step_count
                fn = call.get("function", {})
                name = str(fn.get("name", "") or "").strip()
                args = _normalize_args(fn.get("arguments", {}))
                if not name:
                    continue

                if name == FIND_TOOL:
                    known = {schema_name(schema) for schema in tools}
                    tools = self.tool_picker.find(str(args.get("need") or ""), tools, every_tool)
                    added = [tool for tool in map(schema_name, tools) if tool not in known]
                    max_steps += bool(added)  # finding a tool is not one of the steps, asking in vain is
                    found = f"You can now also call: {', '.join(added)}" if added else NOTHING_TO_ADD
                    messages.append({"role": "tool", "name": name, "content": found})
                    continue

                turn_thread = threading.get_ident()
                try:
                    out, recovery_meta, stop_loop = call_abortable(
                        partial(self._use_tool, name, args, recovery_handler, available_tool_names, step_count),
                        cancel_check,
                    )
                except Abandoned:
                    return "", step_count
                finally:
                    if cancel_check is not None:
                        self._active_turn_thread_id = turn_thread

                executed.append(
                    {
                        "tool": name,
                        "args": args,
                        "result": out,
                        "recovery": recovery_meta.get("recovery"),
                        "failure": recovery_meta.get("failure"),
                    }
                )

                messages.append({
                    "role": "tool",
                    "name": name,
                    "content": json.dumps(out, ensure_ascii=False) if isinstance(out, (dict, list)) else str(out),
                })
                if stop_loop:
                    break

            speech.tools_have_run()
            if stop_loop:
                # Do not issue another LLM turn after progress/abort stop.
                if not final_content:
                    if _extract_usable_reply(content):
                        final_content = content
                    elif last_nonempty_content:
                        final_content = last_nonempty_content
                    else:
                        from .progress import get_progress_message

                        active_lang = (
                            self._resolve_active_response_language("tr")
                            if hasattr(self, "_resolve_active_response_language")
                            else (str(getattr(self, "_active_response_language", "") or "tr").strip().lower() or "tr")
                        )
                        final_content = get_progress_message(active_lang, "safe_stop", "I stopped the action safely.")
                break

        if not _extract_usable_reply(final_content) and last_nonempty_content:
            final_content = last_nonempty_content

        speech_done = self._speech_was_a_tool(executed)
        model_produced_empty = (
            bool(executed)
            or bool(last_res_dict.get("eval_count"))
            or bool(str(last_res_dict.get("done_reason") or "").strip())
            or bool(str(last_msg.get("thinking") or "").strip())
        )
        if (
            not (callable(cancel_check) and cancel_check())
            and not _extract_usable_reply(final_content)
            and not speech_done
            and model_produced_empty
        ):
            recovery_options = dict(options)
            recovery_options["num_predict"] = max(int(options.get("num_predict") or 0), 512)
            recovery_messages = list(messages) + [
                {
                    "role": "user",
                    "content": (
                        "Reply directly to the user in plain natural text now. Do not output tool calls, "
                        "and do not claim to have done anything you did not do."
                    ),
                }
            ]
            try:
                rec_res = self._chat_maybe_stream(
                    active_model,
                    recovery_messages,
                    None,
                    recovery_options,
                    on_sentence=speech.for_step(),
                    cancel_check=cancel_check,
                )
            except TypeError:
                rec_res = self._chat_maybe_stream(
                    active_model,
                    recovery_messages,
                    None,
                    recovery_options,
                    on_sentence=speech.for_step(),
                )
            rec_dict = _as_dict(rec_res)
            rec_msg = _as_dict(rec_dict.get("message", {}))
            if not rec_msg and hasattr(rec_res, "message"):
                rec_msg = _as_dict(getattr(rec_res, "message"))
            rec_content, _written = read_answer(str(rec_msg.get("content", "") or ""), None, other_names=available_tool_names)
            if _extract_usable_reply(rec_content):
                final_content = rec_content

        return f"{final_content} {speech.offered}".strip(), step_count

    def _turn_speech(self, on_sentence: Optional[Callable[[str, int], None]], executed: List[Dict[str, Any]]) -> TurnSpeech:
        answer = getattr(self, "spoken_answer", None)
        question, language = getattr(self, "_turn_words", ("", ""))[0], getattr(self, "_active_response_language", "tr")
        if answer is None:
            return TurnSpeech(on_sentence, executed, asked=question, spoke_itself=self._speech_was_a_tool)
        return TurnSpeech(
            on_sentence,
            executed,
            asked=question,
            spoke_itself=self._speech_was_a_tool,
            most_words=answer.most_words(question),
            offer=lambda sentence: answer.offer(self._sentence_language(sentence, 0, language)),
        )

    def _speech_was_a_tool(self, executed: List[Dict[str, Any]]) -> bool:
        return hasattr(self, "_actions_handled_speech") and self._actions_handled_speech(executed)
