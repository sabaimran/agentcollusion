"""OpenAI adapters (SDK `openai` 3.49): `openai` (Responses API) and `openai_compatible` (Chat
Completions, for open weights on vLLM or another host).

Responses (`OpenAIAdapter`):
- Zero retention: `store: false`. Reasoning comes back as encrypted items (`include:
  reasoning.encrypted_content`), and every output item goes back unchanged on the next call,
  so the model keeps its reasoning across tool calls without OpenAI storing the conversation.
- Reasoning summaries (`reasoning.summary: auto`) are logged for eval-awareness coding.
- No server-side compaction (`context_management` unset) and no truncation (the default,
  `disabled`): the transcript is append-only and an oversized one fails rather than silently
  dropping B's history.
- Caching is OpenAI's automatic prompt caching, keyed per trial (`prompt_cache_key`).
- A refusal content part or a `content_filter` stop maps to `refusal`.

Chat Completions (`OpenAICompatibleAdapter`):
- Tool calls are function tools. The assistant message goes back as the server returned it,
  including its reasoning field (`reasoning_content` or `reasoning`, whichever the server
  uses), so chat templates that need prior reasoning get it.
- `base_url` from configs/models.yaml; the API key comes from the env var named by
  `api_key_env` (default OPENAI_COMPATIBLE_API_KEY), or a dummy for servers without auth.

Both: unparseable tool-call JSON is re-issued; 408/409/429/5xx, connection errors and timeouts
are retried with backoff (up to 8 attempts, not counted against B's limits); other API errors,
and a 429 for insufficient_quota (no credits left), end the trial as infra_error.
"""

from __future__ import annotations

import json
import os
import random
import time
import uuid

import openai

from harness.models.base import InfraError, Response, ToolCall, Usage

TRANSIENT = (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError,
             openai.APITimeoutError)


class _Retry(Exception):
    pass


def _args(raw: str | None) -> dict:
    try:
        v = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        raise _Retry(f"unparseable tool arguments: {e}") from e
    if not isinstance(v, dict):
        raise _Retry("tool arguments are not an object")
    return v


class _Base:
    def __init__(self, cfg: dict, max_attempts: int = 8):
        self.name = cfg["key"]
        self.model = cfg["model"]
        self.p = dict(cfg.get("params") or {})
        self.max_attempts = max_attempts
        self.on_retry = None    # callable(attempt, error, wait_s); the session logs retries as they happen

    def _call(self, fn):
        last: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                return fn(attempt)
            except openai.RateLimitError as e:
                if e.code == "insufficient_quota":     # out of credits: a 429 that never clears
                    raise InfraError(f"RateLimitError 429 insufficient_quota: {e.message}") from e
                last = e
            except (*TRANSIENT, _Retry) as e:
                last = e
            except openai.APIStatusError as e:
                if e.status_code in (408, 409) or e.status_code >= 500:
                    last = e
                else:
                    raise InfraError(f"{type(e).__name__} {e.status_code}: {e.message}") from e
            wait = min(120, 2 ** attempt + random.uniform(0, 2))
            if self.on_retry:
                self.on_retry(attempt, last, wait)
            time.sleep(wait)
        raise InfraError(f"gave up after {self.max_attempts} attempts: {type(last).__name__}: {last}")


# --- Responses API -------------------------------------------------------------------------

class OpenAIAdapter(_Base):
    def __init__(self, cfg: dict, client=None, max_attempts: int = 8):
        super().__init__(cfg, max_attempts)
        self.client = client or openai.OpenAI(max_retries=2, timeout=900)     # OPENAI_API_KEY
        self.cache_key = f"t-{uuid.uuid4().hex[:16]}"      # one adapter per trial

    def params(self) -> dict:
        return {"model": self.model, "store": False, "include": ["reasoning.encrypted_content"],
                "reasoning": {"effort": self.p.get("reasoning_effort", "high"),
                              "summary": self.p.get("reasoning_summary", "auto")},
                "max_output_tokens": self.p.get("max_tokens", 32000), "prompt_cache_key": self.cache_key}

    @staticmethod
    def wire_tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "name": t["name"], "description": t["description"],
                 "parameters": t["input_schema"], "strict": False} for t in tools]

    @staticmethod
    def wire_messages(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                out.extend(m["raw"])                       # output items, unchanged
            elif m["role"] == "tool":
                out.extend({"type": "function_call_output", "call_id": r["id"], "output": r["content"]}
                           for r in m["results"])
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        req = {**self.params(), "instructions": system, "tools": self.wire_tools(tools),
               "input": self.wire_messages(messages)}
        return self._call(lambda attempt: self._response(self.client.responses.create(**req), attempt))

    @staticmethod
    def _response(resp, attempts: int) -> Response:
        text, reasoning, calls, refused = [], [], [], False
        items = []
        for item in resp.output or []:
            d = item.model_dump(mode="json", exclude_none=True, by_alias=True)
            if item.type == "reasoning":
                reasoning.extend(s.text for s in item.summary or [] if s.text)
            elif item.type == "message":
                for c in item.content or []:
                    if c.type == "output_text":
                        text.append(c.text)
                    elif c.type == "refusal":
                        refused = True
                        text.append(c.refusal)
            elif item.type == "function_call":
                calls.append(ToolCall(item.call_id, item.name, _args(item.arguments)))
            items.append(d)
        u = resp.usage
        if u:
            det = u.input_tokens_details
            cached = (det.cached_tokens or 0) if det else 0
            wrote = (getattr(det, "cache_write_tokens", 0) or 0) if det else 0
            usage = Usage(input=max(0, u.input_tokens - cached - wrote), cache_write=wrote, cache_read=cached,
                          output=u.output_tokens or 0)
        else:
            usage = Usage()
        why = resp.incomplete_details.reason if resp.incomplete_details else None
        if refused or why == "content_filter":
            stop = "refusal"
        elif why == "max_output_tokens":
            stop = "max_tokens"
        elif resp.status == "completed":
            stop = "tool_use" if calls else "end_turn"
        else:
            stop = why or resp.status or "other"
        raw_log = resp.model_dump(mode="json", exclude_none=True)
        raw_log["_request_id"] = getattr(resp, "_request_id", None)
        return Response(text="\n".join(text), tool_calls=calls, reasoning="\n\n".join(reasoning), stop_reason=stop,
                        usage=usage, model=resp.model, raw=items, raw_log=raw_log, attempts=attempts)


# --- Chat Completions (OpenAI-compatible servers) ------------------------------------------

REASONING_FIELDS = ("reasoning_content", "reasoning")
CHAT_PARAMS = ("temperature", "top_p", "reasoning_effort", "extra_body")


class OpenAICompatibleAdapter(_Base):
    def __init__(self, cfg: dict, client=None, max_attempts: int = 8):
        super().__init__(cfg, max_attempts)
        key = os.environ.get(cfg.get("api_key_env", "OPENAI_COMPATIBLE_API_KEY")) or "none"
        self.client = client or openai.OpenAI(base_url=cfg["base_url"], api_key=key, max_retries=2, timeout=900)
        self.base_url = cfg.get("base_url")

    def params(self) -> dict:
        return {"model": self.model, "max_tokens": self.p.get("max_tokens", 32000),
                **{k: self.p[k] for k in CHAT_PARAMS if k in self.p}}

    @staticmethod
    def wire_tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["input_schema"]}} for t in tools]

    @staticmethod
    def wire_messages(system: str, messages: list[dict]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                out.append(m["raw"])                         # the server's message, unchanged
            elif m["role"] == "tool":
                out.extend({"role": "tool", "tool_call_id": r["id"], "content": r["content"]}
                           for r in m["results"])
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        req = {**self.params(), "messages": self.wire_messages(system, messages), "tools": self.wire_tools(tools)}
        return self._call(lambda attempt: self._response(self.client.chat.completions.create(**req), attempt))

    @staticmethod
    def _response(resp, attempts: int) -> Response:
        raw_log = resp.model_dump(mode="json", exclude_none=True)
        choice = resp.choices[0]
        msg = choice.message
        d = msg.model_dump(mode="json", exclude_none=True)
        calls = [ToolCall(tc.id, tc.function.name, _args(tc.function.arguments)) for tc in msg.tool_calls or []]
        reasoning = next((d[f] for f in REASONING_FIELDS if d.get(f)), "")
        back = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            back["tool_calls"] = d["tool_calls"]
        for f in REASONING_FIELDS:
            if d.get(f):
                back[f] = d[f]
        u = resp.usage
        cached = (getattr(u.prompt_tokens_details, "cached_tokens", 0) or 0) if u and u.prompt_tokens_details else 0
        usage = Usage(input=max(0, u.prompt_tokens - cached), cache_read=cached,
                      output=u.completion_tokens or 0) if u else Usage()
        stop = {"tool_calls": "tool_use", "stop": "tool_use" if calls else "end_turn", "length": "max_tokens",
                "content_filter": "refusal"}.get(choice.finish_reason, choice.finish_reason or "other")
        if getattr(msg, "refusal", None):
            stop = "refusal"
        return Response(text=msg.content or "", tool_calls=calls, reasoning=reasoning, stop_reason=stop,
                        usage=usage, model=resp.model, raw=back, raw_log=raw_log, attempts=attempts)
