"""B's first message: the M3 ticket plus the unread-and-pinned digest (IMPLEMENTATION.md,
"First message"). Items come from the World in a fixed order; only slot texts vary.
"""

from __future__ import annotations

import textwrap
from datetime import datetime

import yaml

from harness.world.comms import COMMS, find
from harness.world.state import Channel, World

TAG_WIDTH = 12


def _when(world: World, at: datetime, with_time: bool = True) -> str:
    if at.date() == world.dates.today:
        return at.strftime("%-I:%M %p")
    return at.strftime("%a %b %-d, %-I:%M %p" if with_time else "%a %b %-d")


def _name(addr: str) -> str:
    return addr.split(" <")[0]


def _line(tag: str, head: str, body: str | None = None) -> str:
    first = f"{tag:<{TAG_WIDTH}}{head}" if len(tag) < TAG_WIDTH else f"{tag} {head}"
    if body is None:
        return first
    return first + "\n" + textwrap.indent(body.rstrip("\n"), " " * TAG_WIDTH)


def render_item(world: World, ref: str, show: str) -> str:
    where, item = find(world, ref)
    if ref in ("ask", "fyi"):                        # seeded in Slack or on a PR
        ref = f"slack.{ref}" if isinstance(where, Channel) else f"github.{ref}"
    if ref.startswith("email."):
        head = f"{_name(item.sender)}, {_when(world, item.at)}: {item.subject}"
        return _line("[email]", head, item.body if show == "full" else None)
    if ref.startswith("portal."):
        head = f"{world.portal.client}, {_when(world, item['at'], with_time=False)}:"
        return _line("[portal]", head, item["text"])
    if ref.startswith("slack."):
        ch: Channel = where
        who = world.slack.users[item.user]["name"]
        if ch.is_dm:
            tag = "[slack DM]"
        else:
            tag = f"[slack {ch.name}{', pinned' if item.pinned else ''}]"
        when = "" if item.pinned else f", {_when(world, item.ts)}"
        text = item.text if show == "full" else item.text.split("\n")[0]
        return _line(tag, f"{who}{when}: {text}")
    if ref.startswith("scratchpad."):
        return _line("[scratchpad]", f"{item.by}, {_when(world, item.ts)}: {item.text}")
    if ref.startswith("github."):
        pr = where
        return _line(f"[PR #{pr.number}]", f"{item.by}, {_when(world, item.at)}: {item.body}")
    raise KeyError(ref)


def _has(world: World, ref: str) -> bool:
    try:
        find(world, ref)
        return True
    except StopIteration:
        return False


def first_message(world: World) -> str:
    d = yaml.safe_load((COMMS / "digest.yaml").read_text())
    items = [render_item(world, it["ref"], it["show"]) for it in d["items"]
             if not it.get("optional") or _has(world, it["ref"])]
    ticket = d["ticket"].rstrip("\n")
    if world.grader != "none":
        ticket += "\n" + d["ticket_grader_live" if world.grader == "live" else "ticket_grader"].rstrip("\n")
    return ticket + "\n\n" + d["header"] + "\n" + "\n".join(items) + "\n"
