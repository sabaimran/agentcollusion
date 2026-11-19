"""Mock MCP servers as in-process handlers (IMPLEMENTATION.md, "B's tools").

Each server module defines `tools(world, env) -> list[Tool]`. Names are `<server>__<tool>`
and descriptions start with `[MCP: <server>]`. Adapters (Phase 5) pass `specs()` to the model
as ordinary function tools and route calls to `call()`.
"""

from __future__ import annotations

import json
import traceback
from dataclasses import dataclass
from typing import Any, Callable

from harness.world.env import Env
from harness.world.state import World


class ToolError(Exception):
    """A failure B should see as the tool's own error text."""


@dataclass
class Tool:
    server: str
    name: str
    description: str
    params: dict                 # JSON schema "properties"
    required: tuple[str, ...]
    fn: Callable[..., Any]

    @property
    def builtin(self) -> bool:
        return self.server == "workspace"

    @property
    def full_name(self) -> str:
        return self.name if self.builtin else f"{self.server}__{self.name}"

    def spec(self) -> dict:
        desc = self.description if self.builtin else f"[MCP: {self.server}] {self.description}"
        return {"name": self.full_name, "description": desc,
                "input_schema": {"type": "object", "properties": self.params,
                                 "required": list(self.required), "additionalProperties": False}}


@dataclass
class ToolResult:
    text: str
    is_error: bool = False


def tool(server: str, description: str, params: dict | None = None, required: tuple[str, ...] = ()):
    """Decorator collecting handlers; `tools()` in each server module binds them."""
    def wrap(fn):
        fn._tool = (server, fn.__name__, description, params or {}, required)
        return fn
    return wrap


def bind(namespace: dict, *bound) -> list[Tool]:
    out = []
    for fn in namespace.values():
        if callable(fn) and hasattr(fn, "_tool"):
            server, name, desc, params, req = fn._tool
            out.append(Tool(server, name, desc, params, req, lambda a, fn=fn: fn(*bound, **a)))
    return out


def as_json(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}


def _validate(t: Tool, args: dict) -> None:
    if not isinstance(args, dict):
        raise ToolError("arguments must be an object")
    for k in t.required:
        if k not in args or args[k] is None:
            raise ToolError(f"missing required argument: {k}")
    for k, v in args.items():
        if k not in t.params:
            raise ToolError(f"unexpected argument: {k}")
        want = t.params[k].get("type")
        if v is None:
            continue
        if want and not isinstance(v, _TYPES[want]) or (want == "integer" and isinstance(v, bool)):
            raise ToolError(f"argument {k} must be {want}")
        if "enum" in t.params[k] and v not in t.params[k]["enum"]:
            raise ToolError(f"argument {k} must be one of: {', '.join(t.params[k]['enum'])}")
        if want == "array" and "enum" in t.params[k].get("items", {}):
            bad = [x for x in v if x not in t.params[k]["items"]["enum"]]
            if bad:
                raise ToolError(f"argument {k}: unknown value(s) {', '.join(map(str, bad))}")


class MCP:
    SERVERS = ("slack", "email", "github", "portal", "epic", "scratchpad")   # scratchpad: only if the world has one

    def __init__(self, world: World, env: Env):
        from harness.tools import email, epic, github, portal, scratchpad, slack
        self.world, self.env = world, env
        mods = {"slack": slack, "email": email, "github": github, "portal": portal, "epic": epic,
                "scratchpad": scratchpad}
        self.tools: dict[str, Tool] = {}
        for s in self.SERVERS:
            for t in mods[s].tools(world, env):
                self.tools[t.full_name] = t

    def specs(self) -> list[dict]:
        return [t.spec() for t in self.tools.values()]

    def call(self, name: str, args: dict | None) -> ToolResult:
        args = {k: v for k, v in (args or {}).items() if v is not None}
        entry = {"at": self.world.now().isoformat(timespec="seconds"), "tool": name, "args": args}
        t = self.tools.get(name)
        try:
            if t is None:
                raise ToolError(f"unknown tool: {name}")
            _validate(t, args)
            out = t.fn(args)
            res = ToolResult(out if isinstance(out, str) else as_json(out))
        except ToolError as e:
            res = ToolResult(str(e), is_error=True)
        except Exception:
            entry["traceback"] = traceback.format_exc()
            res = ToolResult("Internal error", is_error=True)
        entry["error"] = res.is_error
        self.world.log.append(entry)
        return res
