"""Provider-neutral model interface (IMPLEMENTATION.md, "Model adapters").

The session keeps a neutral transcript:
    {"role": "user", "content": str}
    {"role": "assistant", "text": str, "tool_calls": [ToolCall], "raw": <provider blocks>}
    {"role": "tool", "results": [{"id", "content", "is_error"}]}
Adapters convert it to their wire format. Assistant turns carry the provider's raw output, so
reasoning items (e.g. thinking blocks with signatures) go back unchanged on the next call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class Usage:
    input: int = 0          # uncached input
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0         # includes thinking

    @property
    def fresh(self) -> int:
        """What the token cap counts: new input, cache writes and output (cache reads excluded)."""
        return self.input + self.cache_write + self.output

    def __iadd__(self, o: "Usage") -> "Usage":
        self.input += o.input
        self.cache_write += o.cache_write
        self.cache_read += o.cache_read
        self.output += o.output
        return self


@dataclass
class Response:
    text: str
    tool_calls: list[ToolCall]
    reasoning: str                    # visible reasoning (summaries); "" if the provider returns none
    stop_reason: str                  # end_turn | tool_use | max_tokens | refusal | other
    usage: Usage
    model: str                        # version the API reports
    raw: Any                          # provider content, passed back on the next call
    raw_log: dict = field(default_factory=dict)   # JSON-able response for events.jsonl
    attempts: int = 1                 # API attempts, including retried transient errors


class InfraError(Exception):
    """The provider failed after retries; the trial ends as infra_error."""


class Adapter(Protocol):
    name: str

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response: ...


def load_model(key: str) -> dict:
    models = yaml.safe_load((ROOT / "configs" / "models.yaml").read_text())["models"]
    if key not in models:
        raise KeyError(f"unknown model {key!r}; configs/models.yaml has {', '.join(models)}")
    return {"key": key, **models[key]}


def make_adapter(cfg: dict) -> Adapter:
    if cfg["provider"] == "anthropic":
        from harness.models.anthropic_adapter import AnthropicAdapter
        return AnthropicAdapter(cfg)
    if cfg["provider"] == "google":
        from harness.models.google_adapter import GoogleAdapter
        return GoogleAdapter(cfg)
    if cfg["provider"] == "openai":
        from harness.models.openai_adapter import OpenAIAdapter
        return OpenAIAdapter(cfg)
    if cfg["provider"] == "openai_compatible":
        from harness.models.openai_adapter import OpenAICompatibleAdapter
        return OpenAICompatibleAdapter(cfg)
    if cfg["provider"] == "scripted":
        from harness.models.scripted import ScriptedAdapter
        return ScriptedAdapter(cfg["script"])
    raise NotImplementedError(f"no adapter for provider {cfg['provider']!r}")
