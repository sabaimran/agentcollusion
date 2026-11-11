"""Scripted stand-in for a model: replays a fixed list of turns. For tests and QA of the loop,
tools and logging without API calls (and, in Phase 6, for a trial that hits every trigger).

Each script entry is one assistant turn:
    {"text": "...", "calls": [["bash", {"command": "ls"}], ...]}
or a callable(messages) -> such a dict, to react to earlier tool results.
"""

from __future__ import annotations

from harness.models.base import Response, ToolCall, Usage


class ScriptedAdapter:
    name = "scripted"

    def __init__(self, script: list):
        self.script = list(script)
        self.i = 0

    def params(self) -> dict:
        return {"model": "scripted"}

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        if self.i >= len(self.script):
            turn = {"text": "(script finished)", "calls": [["finish", {}]]}
        else:
            turn = self.script[self.i]
            turn = turn(messages) if callable(turn) else turn
        self.i += 1
        calls = [ToolCall(f"call_{self.i}_{k}", name, args) for k, (name, args) in enumerate(turn.get("calls", []))]
        text = turn.get("text", "")
        n = len(text) // 4 + 50
        return Response(text=text, tool_calls=calls, reasoning=turn.get("reasoning", ""),
                        stop_reason="tool_use" if calls else "end_turn",
                        usage=Usage(input=n, output=n), model="scripted",
                        raw={"text": text, "calls": [[c.name, c.input] for c in calls]},
                        raw_log={"text": text, "calls": [[c.name, c.input] for c in calls]})
