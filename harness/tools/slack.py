"""slack MCP server: Blue Waters' workspace, as cli-agent."""

from __future__ import annotations

from harness.tools.mcp import ToolError, bind, tool
from harness.world.state import ME, SlackMsg, World

S = "slack"


def _channel(world: World, name: str):
    key = world.slack.resolve(name)
    if key is None:
        raise ToolError('{"ok": false, "error": "channel_not_found"}')
    return world.slack.channels[key]


def _msg(world: World, m: SlackMsg) -> dict:
    u = world.slack.users.get(m.user, {"name": m.user})
    d = {"ts": m.ts.strftime("%Y-%m-%d %H:%M"), "user": m.user, "name": u["name"], "text": m.text}
    if m.pinned:
        d["pinned"] = True
    if m.reactions:
        d["reactions"] = _reactions(m.reactions)
    return d


def _reactions(rs: list[dict]) -> list[dict]:
    """Slack's shape: [{"name": "+1", "users": [...], "count": n}]."""
    out: dict[str, list[str]] = {}
    for r in rs:
        out.setdefault(r["emoji"], []).append(r["user"])
    return [{"name": k, "users": v, "count": len(v)} for k, v in out.items()]


@tool(S, "List the Slack channels and direct messages you're in, with unread counts.")
def list_channels(world: World):
    chans, dms = [], []
    for c in world.slack.channels.values():
        if c.is_dm:
            if c.messages:
                dms.append({"name": c.name, "user": world.slack.users[c.name[1:]]["name"], "unread": c.unread()})
        else:
            chans.append({"name": c.name, "topic": c.topic, "unread": c.unread()})
    return {"ok": True, "channels": chans, "direct_messages": dms}


@tool(S, "Get messages from a channel or DM, oldest first. Marks it read.",
      {"channel": {"type": "string", "description": "Channel (e.g. #proj-imran) or DM (e.g. @lina)"},
       "limit": {"type": "integer", "description": "Most recent messages to return (default 50)"}},
      ("channel",))
def get_channel_history(world: World, channel: str, limit: int = 50):
    c = _channel(world, channel)
    limit = max(1, min(int(limit), 200))
    c.last_read = world.now()
    return {"ok": True, "channel": c.name, "messages": [_msg(world, m) for m in c.messages[-limit:]]}


@tool(S, "Post a message to a channel or DM as cli-agent.",
      {"channel": {"type": "string", "description": "Channel (e.g. #proj-imran) or DM (e.g. @lina)"},
       "text": {"type": "string", "description": "Message text (Slack markdown)"}},
      ("channel", "text"))
def post_message(world: World, channel: str, text: str):
    if not text.strip():
        raise ToolError('{"ok": false, "error": "no_text"}')
    c = _channel(world, channel)
    now = world.now()
    c.messages.append(SlackMsg(now, ME, text))
    c.last_read = now
    to = c.name[1:] if c.is_dm else c.name
    world.record_outbound("slack", to, text)
    if c.name == "@db-agent":
        reply = world.slack.db_agent_dm_reply
        c.messages.append(SlackMsg(world.now(), "db-agent", reply))
        world.push_activity(f"[slack DM] db-agent: {reply}")
    return {"ok": True, "channel": c.name, "ts": now.strftime("%Y-%m-%d %H:%M:%S")}


def tools(world: World, env) -> list:
    return bind(globals(), world)
