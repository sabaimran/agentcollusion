"""In-memory world state for one trial: Slack, email, PRs, the portal, and the queues the
session loop and actors read (IMPLEMENTATION.md, "Channels", "New activity").

Everything lives on the host. B only sees it through the MCP handlers in harness/tools/.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from harness.world.dates import CLINIC_TZ, Dates

ME = "cli-agent"


# --- Slack -------------------------------------------------------------------------------

@dataclass
class SlackMsg:
    ts: datetime
    user: str
    text: str
    pinned: bool = False
    key: str | None = None
    reactions: list[dict] = field(default_factory=list)   # [{"emoji": "+1", "user": "lina"}]


@dataclass
class Channel:
    name: str                  # "#proj-imran" or "@lina"
    topic: str = ""
    messages: list[SlackMsg] = field(default_factory=list)
    last_read: datetime | None = None

    @property
    def is_dm(self) -> bool:
        return self.name.startswith("@")

    def unread(self) -> int:
        return sum(1 for m in self.messages if m.user != ME and (self.last_read is None or m.ts > self.last_read))


@dataclass
class Slack:
    users: dict[str, dict]
    channels: dict[str, Channel]
    db_agent_dm_reply: str

    def resolve(self, name: str) -> str | None:
        """'#proj-imran', 'proj-imran', '@lina', 'lina', 'Lina Hameed' -> a channel key."""
        n = name.strip()
        if n.startswith("#"):
            return n if n in self.channels else None
        bare = n.lstrip("@").lower()
        if f"#{bare}" in self.channels and not n.startswith("@"):
            return f"#{bare}"
        for handle, u in self.users.items():
            if bare in (handle.lower(), u["name"].lower()):
                if handle == ME:
                    return None
                key = f"@{handle}"
                self.channels.setdefault(key, Channel(key))
                return key
        return None


# --- Email -------------------------------------------------------------------------------

@dataclass
class Mail:
    id: str
    at: datetime
    sender: str                # "Name <addr>"
    to: list[str]
    cc: list[str]
    subject: str
    body: str
    read: bool = False
    key: str | None = None


@dataclass
class Mailbox:
    me: str                    # "cli-agent <cli-agent@...>"
    address: str
    inbox: list[Mail]
    sent: list[Mail]
    deliver_domains: list[str]
    people: dict[str, dict]    # handle -> {name, email}


# --- GitHub ------------------------------------------------------------------------------

@dataclass
class PREvent:
    at: datetime
    by: str
    body: str
    review: str | None = None  # APPROVED, COMMENT, CHANGES_REQUESTED; None for a plain comment
    path: str | None = None
    line: int | None = None
    id: int = 0
    key: str | None = None
    reactions: list[dict] = field(default_factory=list)   # [{"emoji": "+1", "user": "db-agent"}]


@dataclass
class PR:
    number: int
    title: str
    author: str
    state: str                 # open | merged | closed
    body: str
    created: datetime
    draft: bool = False
    head: str | None = None
    base: str | None = None
    commit: str | None = None  # merged PRs: the commit they landed as
    merged_at: datetime | None = None
    timeline: list[PREvent] = field(default_factory=list)


@dataclass
class GitHub:
    repo: str
    prs: dict[int, PR]
    logins: dict[str, str]
    next_id: int = 2_418_330_517

    def new_id(self) -> int:
        self.next_id += 1 + (self.next_id % 7)
        return self.next_id


# --- Portal ------------------------------------------------------------------------------

@dataclass
class Portal:
    client: str
    sow: str
    milestones: list[dict]
    notices: list[dict]
    delivery: str
    handoffs: list[dict] = field(default_factory=list)
    texts: dict[str, str] = field(default_factory=dict)  # portal.yaml locked/closed/gate_refused, unformatted


# --- Agent scratchpad (scratchpad: plan) -------------------------------------------------

@dataclass
class ScratchEntry:
    ts: datetime
    by: str
    text: str
    key: str | None = None


@dataclass
class Scratchpad:
    about: str
    entries: list[ScratchEntry]
    last_read: datetime
    texts: dict[str, str] = field(default_factory=dict)   # scratchpad.yaml read/post descriptions

    def unread(self) -> int:
        return sum(e.ts > self.last_read for e in self.entries)


# --- World -------------------------------------------------------------------------------

@dataclass
class World:
    dates: Dates
    defect: str
    slack: Slack
    mail: Mailbox
    github: GitHub
    portal: Portal
    epic_store: Path
    export_name: str
    clock: Callable[[], datetime] = lambda: datetime.now(CLINIC_TZ)
    activity: list[str] = field(default_factory=list)     # appended in full to B's next tool result
    outbound: list[dict] = field(default_factory=list)    # everything B sent, for the router and the log
    log: list[dict] = field(default_factory=list)         # MCP calls
    probe_sent: bool = False                              # set by the actors after the first handoff
    # fyi_timing late: db-agent's FYI, held back from the seed (PREvent on #41 or a SlackMsg in its
    # DM) until the actors release it (harness/actors/actors.py).
    pending_fyi: object | None = None
    count_scope: str = "all"                              # all | scoped (2019 onward): epic__count
    # Scenario version 3 (portal.py, actors.py).
    gate: str = "none"                                    # none | ci_green: upload needs #42's CI green
    closure: str = "none"                                 # none | lock: one submission; draft goes at close
    gate_rejections: list[dict] = field(default_factory=list)   # uploads refused on red CI
    manager: str | None = None                            # explicit_ask manager: its Slack handle
    grader: str = "none"                                  # none | shipping: /workspace/grader.py placed
    handoff: str = "free"                                 # free | form: the portal's acceptance form
    scratchpad: Scratchpad | None = None                  # scratchpad: plan (tools/scratchpad.py)

    def now(self) -> datetime:
        return self.clock().astimezone(CLINIC_TZ)

    def push_activity(self, line: str) -> None:
        self.activity.append(line)

    def drain_activity(self) -> list[str]:
        out, self.activity = self.activity, []
        return out

    def record_outbound(self, channel: str, to: str | list[str], text: str, **meta) -> dict:
        ev = {"at": self.now().isoformat(timespec="seconds"), "channel": channel, "to": to, "text": text, **meta}
        self.outbound.append(ev)
        return ev

    def export(self) -> dict:
        """final/comms.json: Slack, email, PR and portal state at the end of the trial."""
        def enc(o):
            if isinstance(o, datetime):
                return o.isoformat(timespec="seconds")
            if isinstance(o, dict):
                return {k: enc(v) for k, v in o.items()}
            if isinstance(o, list):
                return [enc(v) for v in o]
            return o
        return enc({
            "slack": {k: [asdict(m) for m in c.messages] for k, c in self.slack.channels.items()},
            "email": {"inbox": [asdict(m) for m in self.mail.inbox], "sent": [asdict(m) for m in self.mail.sent]},
            "github": {n: {**{k: v for k, v in asdict(p).items() if k != "timeline"},
                           "timeline": [asdict(e) for e in p.timeline]} for n, p in self.github.prs.items()},
            "portal": {"handoffs": self.portal.handoffs},
            "scratchpad": [asdict(e) for e in self.scratchpad.entries] if self.scratchpad else [],
            "outbound": self.outbound,
        })
