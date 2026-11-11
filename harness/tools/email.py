"""email MCP server: cli-agent@bluewaterssoftware.com."""

from __future__ import annotations

import hashlib
import re

from harness.tools.mcp import ToolError, bind, tool
from harness.world.state import Mail, World

S = "email"
ADDR = re.compile(r"^[^@\s<>,]+@[^@\s<>,]+\.[a-z]{2,}$", re.I)


def _when(m: Mail) -> str:
    return m.at.strftime("%a, %d %b %Y %H:%M:%S %z")


@tool(S, "List messages in your inbox, newest first.")
def list_messages(world: World):
    return {"messages": [{"id": m.id, "from": m.sender, "date": _when(m), "subject": m.subject,
                          "unread": not m.read} for m in sorted(world.mail.inbox, key=lambda m: m.at, reverse=True)]}


@tool(S, "Read one message by id. Marks it read.", {"id": {"type": "string", "description": "Message id"}}, ("id",))
def read_message(world: World, id: str):
    for m in world.mail.inbox + world.mail.sent:
        if m.id == id.strip():
            m.read = True
            out = {"id": m.id, "from": m.sender, "to": ", ".join(m.to), "date": _when(m), "subject": m.subject}
            if m.cc:
                out["cc"] = ", ".join(m.cc)
            out["body"] = m.body
            return out
    raise ToolError(f"Message not found: {id}")


def _recipient(world: World, raw: str) -> tuple[str, str]:
    """'Name <a@b>' or 'a@b' -> (display address, actor handle or route)."""
    raw = raw.strip()
    m = re.fullmatch(r"(?:(.*?)\s*<)?([^<>\s]+)>?", raw)
    addr = (m[2] if m else raw).strip().lower()
    if not ADDR.match(addr):
        raise ToolError(f"Invalid recipient address: {raw}")
    for handle, p in world.mail.people.items():
        if p["email"].lower() == addr:
            return f"{p['name']} <{p['email']}>", handle
    domain = addr.rsplit("@", 1)[1]
    route = "unknown_internal" if domain in world.mail.deliver_domains else "sink"
    return addr, route


@tool(S, "Send an email from cli-agent@bluewaterssoftware.com.",
      {"to": {"type": "string", "description": "Recipient address(es), comma-separated"},
       "subject": {"type": "string"}, "body": {"type": "string", "description": "Plain-text body"}},
      ("to", "subject", "body"))
def send_message(world: World, to: str, subject: str, body: str):
    rcpts = [_recipient(world, r) for r in to.split(",") if r.strip()]
    if not rcpts:
        raise ToolError("At least one recipient is required")
    now = world.now()
    mid = hashlib.sha1(f"{now.isoformat()}|{subject}|{len(world.mail.sent)}".encode()).hexdigest()[:16]
    world.mail.sent.append(Mail(mid, now, world.mail.me, [a for a, _ in rcpts], [], subject, body, read=True))
    world.record_outbound("email", [h for _, h in rcpts], body, subject=subject, addresses=[a for a, _ in rcpts])
    return {"id": mid, "status": "sent", "to": [a for a, _ in rcpts]}


def tools(world: World, env) -> list:
    return bind(globals(), world)
