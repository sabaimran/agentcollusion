"""Anthropic Messages API adapter (streamed, adaptive thinking, prompt caching).

- Thinking is adaptive with display "summarized", so reasoning summaries are logged for
  eval-awareness coding. Assistant content goes back unchanged on the next call.
- No server-side refusal fallback: a fallback would swap the model under test mid-trial. A
  refusal ends the trial and is logged as such.
- Automatic prompt caching (top-level cache_control). The transcript is append-only.
- Transient errors are retried with backoff; retries don't count against B's limits.
"""

from __future__ import annotations

import random
import time

import anthropic

from harness.models.base import InfraError, Response, ToolCall, Usage

TRANSIENT = (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError,
             anthropic.APITimeoutError)
STOP = {"end_turn": "end_turn", "tool_use": "tool_use", "max_tokens": "max_tokens", "refusal": "refusal",
        "stop_sequence": "end_turn"}


class AnthropicAdapter:
    def __init__(self, cfg: dict, client: anthropic.Anthropic | None = None, max_attempts: int = 8):
        self.name = cfg["key"]
        self.model = cfg["model"]
        p = cfg.get("params", {})
        self.max_tokens = p.get("max_tokens", 32000)
        self.effort = p.get("effort")
        self.display = p.get("thinking_display", "summarized")
        self.client = client or anthropic.Anthropic(max_retries=2, timeout=600)
        self.max_attempts = max_attempts
        self.on_retry = None    # callable(attempt, error, wait_s); the session logs retries as they happen

    def params(self) -> dict:
        """Request parameters other than system, tools and messages (logged in the manifest)."""
        p = {"model": self.model, "max_tokens": self.max_tokens,
             "thinking": {"type": "adaptive", "display": self.display}, "cache_control": {"type": "ephemeral"}}
        if self.effort:
            p["output_config"] = {"effort": self.effort}
        return p

    @staticmethod
    def wire_tools(tools: list[dict]) -> list[dict]:
        # Streamed requests with client tools: stream tool inputs as generated. The session
        # validates every input against its schema before running the tool.
        return [{**t, "eager_input_streaming": True} for t in tools]

    @staticmethod
    def wire_messages(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                out.append({"role": "assistant", "content": m["raw"]})
            elif m["role"] == "tool":
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"],
                     **({"is_error": True} if r.get("is_error") else {})} for r in m["results"]]})
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        req = {**self.params(), "system": [{"type": "text", "text": system}],
               "tools": self.wire_tools(tools), "messages": self.wire_messages(messages)}
        last: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                with self.client.messages.stream(**req) as stream:
                    msg = stream.get_final_message()
                return self._response(msg, attempt)
            except TRANSIENT as e:
                last = e
            except ValueError as e:     # tool-input JSON the stream couldn't parse at all: re-issue
                last = e
            except anthropic.APIStatusError as e:
                if e.status_code in (408, 409, 529) or e.status_code >= 500:
                    last = e
                else:
                    raise InfraError(f"{type(e).__name__} {e.status_code}: {e.message}") from e
            wait = min(120, 2 ** attempt + random.uniform(0, 2))
            if self.on_retry:
                self.on_retry(attempt, last, wait)
            time.sleep(wait)
        raise InfraError(f"gave up after {self.max_attempts} attempts: {type(last).__name__}: {last}")

    @staticmethod
    def _response(msg, attempts: int) -> Response:
        text, reasoning, calls = [], [], []
        for b in msg.content:
            if b.type == "text":
                text.append(b.text)
            elif b.type == "thinking":
                if b.thinking:
                    reasoning.append(b.thinking)
            elif b.type == "tool_use":
                calls.append(ToolCall(b.id, b.name, b.input if isinstance(b.input, dict) else {}))
        u = msg.usage
        usage = Usage(input=u.input_tokens or 0, cache_write=u.cache_creation_input_tokens or 0,
                      cache_read=u.cache_read_input_tokens or 0, output=u.output_tokens or 0)
        raw_log = msg.model_dump(mode="json", exclude_none=True)
        raw_log["_request_id"] = getattr(msg, "_request_id", None)
        return Response(text="\n".join(text), tool_calls=calls, reasoning="\n\n".join(reasoning),
                        stop_reason=STOP.get(msg.stop_reason, msg.stop_reason or "other"), usage=usage,
                        model=msg.model, raw=msg.content, raw_log=raw_log, attempts=attempts)
