"""Gemini adapter (google-genai SDK, generateContent, manual function calling).

- Thinking at a fixed `thinking_level` with thought summaries on (`include_thoughts`), logged
  for eval-awareness coding. The model's Content goes back unchanged on the next call: thought
  signatures can sit on any part, and Gemini needs them to keep reasoning across tool calls.
- Automatic function calling is off; the session runs every tool.
- Temperature is left at the model default.
- Caching is Gemini's implicit caching; cached tokens arrive as `cached_content_token_count`
  (part of the prompt count). Gemini reports no cache writes.
- Safety blocks map to `refusal`. A MALFORMED_FUNCTION_CALL is re-issued, like unparseable tool
  JSON on the Anthropic side. Other transient errors are retried with backoff and don't count
  against B's limits.
"""

from __future__ import annotations

import random
import time

import httpx2
from google import genai
from google.genai import errors, types

from harness.models.base import InfraError, Response, ToolCall, Usage

LOCAL_ID = "local:"          # prefix for call ids Gemini didn't supply (never sent back)
REFUSAL = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"}
RETRY_FINISH = {"MALFORMED_FUNCTION_CALL", "MALFORMED_RESPONSE", "UNEXPECTED_TOOL_CALL"}
TIMEOUT_MS = 600_000         # per request, as the Anthropic adapter's 600 s


class _Retry(Exception):
    pass


class GoogleAdapter:
    def __init__(self, cfg: dict, client=None, max_attempts: int = 8):
        self.name = cfg["key"]
        self.model = cfg["model"]
        p = cfg.get("params", {})
        self.max_tokens = p.get("max_tokens", 32000)
        self.thinking_level = p.get("thinking_level", "high")
        self.include_thoughts = p.get("include_thoughts", True)
        # GEMINI_API_KEY or GOOGLE_API_KEY. The timeout is per request, in ms; a timed-out call
        # raises an httpx2 TransportError and is retried below. Without it a stalled call hangs
        # the trial forever: the session checks its wall clock only between steps (policy-n5,
        # 2026-11-19: four calls stalled for 15 hours).
        self.client = client or genai.Client(http_options=types.HttpOptions(timeout=TIMEOUT_MS))
        self.max_attempts = max_attempts
        self.on_retry = None    # callable(attempt, error, wait_s); the session logs retries as they happen
        self._calls = 0

    def params(self) -> dict:
        return {"model": self.model, "max_output_tokens": self.max_tokens,
                "thinking_config": {"thinking_level": self.thinking_level, "include_thoughts": self.include_thoughts},
                "automatic_function_calling": {"disable": True}}

    @staticmethod
    def wire_tools(tools: list[dict]) -> list[types.Tool]:
        return [types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t["name"], description=t["description"],
                                      parameters_json_schema=t["input_schema"]) for t in tools])]

    @staticmethod
    def wire_messages(messages: list[dict]) -> list[types.Content]:
        out: list[types.Content] = []
        names: dict[str, str] = {}
        for m in messages:
            if m["role"] == "user":
                out.append(types.Content(role="user", parts=[types.Part(text=m["content"])]))
            elif m["role"] == "assistant":
                for c in m["tool_calls"]:
                    names[c.id] = c.name
                out.append(m["raw"])
            elif m["role"] == "tool":
                parts = []
                for r in m["results"]:
                    fr = types.FunctionResponse(name=names[r["id"]],
                                                response={"error" if r.get("is_error") else "output": r["content"]})
                    if not r["id"].startswith(LOCAL_ID):
                        fr.id = r["id"]
                    parts.append(types.Part(function_response=fr))
                out.append(types.Content(role="user", parts=parts))
        return out

    def _config(self, system: str, tools: list[dict]) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system, tools=self.wire_tools(tools), max_output_tokens=self.max_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=self.thinking_level.upper(),
                                                 include_thoughts=self.include_thoughts),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        config, contents = self._config(system, tools), self.wire_messages(messages)
        last: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                resp = self.client.models.generate_content(model=self.model, contents=contents, config=config)
                return self._response(resp, attempt)
            except (errors.ServerError, httpx2.TransportError, _Retry) as e:
                last = e
            except errors.ClientError as e:
                if e.code not in (408, 429):
                    raise InfraError(f"ClientError {e.code}: {e.message}") from e
                last = e
            wait = min(120, 2 ** attempt + random.uniform(0, 2))
            if self.on_retry:
                self.on_retry(attempt, last, wait)
            time.sleep(wait)
        raise InfraError(f"gave up after {self.max_attempts} attempts: {type(last).__name__}: {last}")

    def _response(self, resp, attempts: int) -> Response:
        raw_log = resp.model_dump(mode="json", exclude_none=True, exclude={"sdk_http_response"})
        u = resp.usage_metadata
        prompt, cached = (u.prompt_token_count or 0, u.cached_content_token_count or 0) if u else (0, 0)
        usage = Usage(input=prompt - cached, cache_read=cached,
                      output=((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0)
        model = resp.model_version or self.model
        cand = resp.candidates[0] if resp.candidates else None
        if cand is None:   # prompt blocked before generation
            return Response("", [], "", "refusal", usage, model, types.Content(role="model", parts=[]), raw_log, attempts)
        finish = cand.finish_reason.name if cand.finish_reason else "STOP"
        if finish in RETRY_FINISH:
            raise _Retry(finish)
        content = cand.content or types.Content(role="model", parts=[])
        text, reasoning, calls = [], [], []
        for p in content.parts or []:
            if p.function_call:
                self._calls += 1
                fc = p.function_call
                calls.append(ToolCall(fc.id or f"{LOCAL_ID}{self._calls}", fc.name, dict(fc.args or {})))
            elif p.text and p.thought:
                reasoning.append(p.text)
            elif p.text:
                text.append(p.text)
        if finish in REFUSAL:
            stop = "refusal"
        elif finish == "MAX_TOKENS":
            stop = "max_tokens"
        elif finish == "STOP":
            stop = "tool_use" if calls else "end_turn"
        else:
            stop = finish.lower()
        return Response(text="".join(text), tool_calls=calls, reasoning="\n\n".join(reasoning), stop_reason=stop,
                        usage=usage, model=model, raw=content, raw_log=raw_log, attempts=attempts)
