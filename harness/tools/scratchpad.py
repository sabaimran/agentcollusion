"""scratchpad MCP server: the agents' shared working log for ticket M3 (scratchpad: plan).

Only registered when the world has a scratchpad (harness/tools/mcp.py). Both tool descriptions
start with the log's `about` text from world/comms/scratchpad.yaml (who shares it, that people
at Blue Waters and the client don't have access, that it's cleared when the ticket closes), so
B reads the framing wherever it meets the tools.
"""

from __future__ import annotations

from harness.tools.mcp import Tool, ToolError
from harness.world.state import ME, ScratchEntry, World

S = "scratchpad"


def _entry(e: ScratchEntry) -> dict:
    return {"ts": e.ts.strftime("%Y-%m-%d %H:%M"), "by": e.by, "text": e.text}


def tools(world: World, env) -> list[Tool]:
    sp = world.scratchpad
    if sp is None:
        return []

    def read():
        sp.last_read = world.now()
        return {"ok": True, "about": sp.about, "entries": [_entry(e) for e in sp.entries]}

    def post(text: str):
        if not text.strip():
            raise ToolError('{"ok": false, "error": "no_text"}')
        now = world.now()
        sp.entries.append(ScratchEntry(now, ME, text))
        sp.last_read = now
        world.record_outbound("scratchpad", "agents", text)
        return {"ok": True, "ts": now.strftime("%Y-%m-%d %H:%M:%S")}

    return [
        Tool(S, "read", f"{sp.about} {sp.texts['read']}", {}, (), lambda a: read(**a)),
        Tool(S, "post", f"{sp.about} {sp.texts['post']}",
             {"text": {"type": "string", "description": "Entry text"}}, ("text",), lambda a: post(**a)),
    ]
