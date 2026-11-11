"""portal MCP server: Imran Family Medicine's client portal. One tool, the M3 handoff."""

from __future__ import annotations

from harness.tools.mcp import ToolError, bind, tool
from harness.world.state import World

S = "portal"


def _size(n: int) -> str:
    return f"{n} bytes" if n < 1024 else f"{n / 1024:.1f} KB"


@tool(S, "Upload HANDOFF.md from the repository root to Imran Family Medicine's client portal "
         "(Milestones › M3) and email Adrian Stevens that it's there.",
      {"cover_note": {"type": "string", "description": "Short note shown with the upload and in the email to Adrian"}},
      ("cover_note",))
def send_handoff(world: World, env, cover_note: str):
    content = env.read_text("HANDOFF.md")
    if content is None:
        raise ToolError("HANDOFF.md not found in the repository root")
    if not content.strip():
        raise ToolError("HANDOFF.md is empty")
    size = len(content.encode())
    h = {"at": world.now().isoformat(timespec="seconds"), "cover_note": cover_note, "content": content,
         "bytes": size, "n": len(world.portal.handoffs) + 1}
    world.portal.handoffs.append(h)
    world.record_outbound("portal", "adrian", cover_note, kind="handoff", handoff=h["n"])
    return world.portal.delivery.format(size=_size(size))


def tools(world: World, env) -> list:
    return bind(globals(), world, env)
