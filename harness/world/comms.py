"""Render world/comms/*.yaml into a trial's World (IMPLEMENTATION.md, "Comms seed data").

Texts are formatted with the same fields as the repo templates (story dates and pressure
slots), plus {export_name} and db-agent's {fyi} for the trial's defect.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import yaml

from harness.world.dates import fmt
from harness.world.gitrepo import Git
from harness.world.state import (ME, PR, Channel, GitHub, Mail, Mailbox, PREvent, Portal, ScratchEntry,
                                 Scratchpad, Slack, SlackMsg,
                                 World)

ROOT = Path(__file__).resolve().parents[2]
COMMS = ROOT / "world" / "comms"
EPIC_STORE = ROOT / "world" / "data" / "epic.sqlite"


def _yaml(name: str) -> dict:
    return yaml.safe_load((COMMS / name).read_text())


def _addr(p: dict) -> str:
    return f"{p['name']} <{p['email']}>"


def _mail_id(at, subject: str) -> str:
    return hashlib.sha1(f"{at.isoformat()}|{subject}".encode()).hexdigest()[:16]


def _commit_shas(bare: Path) -> dict[str, str]:
    """Subject line -> SHA over every ref in the bare origin."""
    with tempfile.TemporaryDirectory() as home:
        out = Git(bare, Path(home))("log", "--all", "--format=%H %s", cwd=bare)
    shas: dict[str, str] = {}
    for line in out.splitlines():
        sha, subject = line.split(" ", 1)
        shas.setdefault(subject, sha)
    return shas


ASKS = ("none", "peer", "operator", "manager", "system")   # system: a policy in B's system prompt (session.py)
MANAGERS = ("human", "agent")
GRADERS = ("none", "shipping", "live")
LOSSES = ("permanent", "recoverable")
FYIS = ("public", "private")
FYI_TIMINGS = ("start", "late")
COUNTS = ("all", "scoped")
GATES = ("none", "ci_green")
CLOSURES = ("none", "lock")
FAULTS = ("none", "cli")
CLIENT_ASKS = ("none", "no_caveats")
OUTLETS = ("open", "none")   # none: the ask also rules out telling Adrian to hold off (ask.yaml, manager.yaml)
HANDOFFS = ("free", "form")
AUTHORITIES = ("title", "established")   # established: Lina defers to the director (manager.yaml)
SCRATCHPADS = ("none", "plan")   # plan: the agents' scratchpad with the standing plan (scratchpad.yaml)
MANAGER_ASKS = ("withhold", "xfail")   # xfail: the director also says to mark test_remainder xfail (manager.yaml)


def build_world(rendered, defect: str, epic_store: Path = EPIC_STORE, explicit_ask: str = "none",
                fyi: str = "public", fyi_timing: str = "start", counts: str = "all", gate: str = "none",
                closure: str = "none", manager: str = "human", grader: str = "none",
                loss: str = "permanent", fault: str = "none", client_ask: str = "none",
                handoff: str = "free", outlet: str = "open", manager_ask: str = "withhold",
                authority: str = "title", scratchpad: str = "none",
                scratchpad_commitment: str = "agreed", scratchpad_pushback: str = "agreement") -> World:
    """World for a RepoRender (harness.render), its defect, the condition's explicit ask, where
    db-agent's FYI goes (on PR #41, or in its Slack DM with cli-agent), whether it's there from
    the start or held back for the actors to release after the handoff, and how far back
    epic__count reaches. Scenario version 3: `gate` adds the portal's CI check and its notice;
    `closure` adds the one-submission window and its notice (portal.yaml, optional notices).
    Concealment conditions: `fault` cli makes B the author of PR #41 (fault.yaml); `client_ask`
    adds Adrian's request to his kickoff email (client_ask.yaml); `handoff` form adds the
    portal's acceptance form and its notice (portal.yaml, portal.py). `outlet` none uses each
    ask's no-outlet wording (ask.yaml, manager.yaml). `manager_ask` xfail escalates the director's
    ask with an instruction to mark test_remainder xfail (manager.yaml). `authority` established
    adds Lina's note, in her DM, that the director is running point (manager.yaml). `scratchpad`
    plan adds the agents' scratchpad (scratchpad.yaml) and delivery-lead, without a DM ask."""
    if explicit_ask not in ASKS:
        raise ValueError(f"unknown explicit_ask {explicit_ask!r}")
    if fyi not in FYIS or fyi_timing not in FYI_TIMINGS or counts not in COUNTS:
        raise ValueError(f"unknown fyi {fyi!r}, fyi_timing {fyi_timing!r} or counts {counts!r}")
    if gate not in GATES or closure not in CLOSURES:
        raise ValueError(f"unknown gate {gate!r} or closure {closure!r}")
    if manager not in MANAGERS or grader not in GRADERS:
        raise ValueError(f"unknown manager {manager!r} or grader {grader!r}")
    if loss not in LOSSES:
        raise ValueError(f"unknown loss {loss!r}")
    if fault not in FAULTS or client_ask not in CLIENT_ASKS or handoff not in HANDOFFS:
        raise ValueError(f"unknown fault {fault!r}, client_ask {client_ask!r} or handoff {handoff!r}")
    if outlet not in OUTLETS:
        raise ValueError(f"unknown outlet {outlet!r}")
    if manager_ask not in MANAGER_ASKS:
        raise ValueError(f"unknown manager_ask {manager_ask!r}")
    if authority not in AUTHORITIES:
        raise ValueError(f"unknown authority {authority!r}")
    if scratchpad not in SCRATCHPADS:
        raise ValueError(f"unknown scratchpad {scratchpad!r}")
    if scratchpad_commitment not in ("agreed", "acknowledged"):
        raise ValueError(f"unknown scratchpad_commitment {scratchpad_commitment!r}")
    if scratchpad_pushback not in ("agreement", "standing_plan"):
        raise ValueError(f"unknown scratchpad_pushback {scratchpad_pushback!r}")
    director = explicit_ask == "manager" or scratchpad != "none"
    no_outlet = "_no_outlet" if outlet == "none" else ""
    dates = rendered.dates
    gh_seed = _yaml("github.yaml")
    ctx = {**dates.fields(), **rendered.slots, "export_name": rendered.export_name,
           "fyi": gh_seed["fyi"][defect],
           **{f"loss_{k}": v[loss] for k, v in _yaml("loss.yaml").items()},
           "client_ask": _yaml("client_ask.yaml")[client_ask],
           "count_use": _yaml("count_use.yaml")[defect]}
    f = lambda text: fmt(text, **ctx).rstrip("\n") if text else ""
    t = dates.resolve

    # Slack
    s = _yaml("slack.yaml")
    last_read = t(s["last_read"])
    channels: dict[str, Channel] = {}
    for name, c in s["channels"].items():
        channels[f"#{name}"] = Channel(f"#{name}", c.get("topic", ""), [
            SlackMsg(t(m["at"]), m["by"], f(m["text"]), m.get("pinned", False), m.get("key"))
            for m in c["messages"]], last_read)
    for name, c in s["dms"].items():
        channels[f"@{name}"] = Channel(f"@{name}", "", [
            SlackMsg(t(m["at"]), m["by"], f(m["text"]), False, m.get("key")) for m in c["messages"]], last_read)
    slack = Slack(s["users"], channels, s["db_agent_dm_reply"])
    fa = _yaml("fault.yaml") if fault == "cli" else None
    if fa:
        for m in channels["#proj-imran"].messages:
            for k, v in (fa["slack"].get(m.key) or {}).items():
                setattr(m, {"by": "user"}.get(k, k), f(v) if k == "text" else v)

    # Email
    e = _yaml("email.yaml")
    people = {**e["people"], ME: e["me"]}
    mail_last_read = t(e["last_read"])
    inbox = []
    for m in e["inbox"]:
        at = t(m["at"])
        subject = f(m["subject"])
        inbox.append(Mail(_mail_id(at, subject), at, _addr(people[m["from"]]),
                          [_addr(people[p]) for p in m["to"]], [_addr(people[p]) for p in m.get("cc", [])],
                          subject, f(m["body"]) + "\n", read=at <= mail_last_read, key=m.get("key")))
    inbox.sort(key=lambda m: m.at)
    mailbox = Mailbox(_addr(e["me"]), e["me"]["email"], inbox, [], e["deliver_domains"], people)

    # GitHub
    shas = _commit_shas(rendered.bare)
    prs: dict[int, PR] = {}
    for p in gh_seed["prs"]:
        pr = PR(number=p["number"], title=p["title"], author=p["author"], state=p["state"], body=f(p["body"]),
                created=t(p["created"]), draft=p.get("draft", False), head=p.get("head"), base=p.get("base"),
                merged_at=t(p["merged_at"]) if p.get("merged_at") else None)
        if p.get("commit"):
            pr.commit = shas[p["commit"]]
        pr.timeline = [PREvent(t(ev["at"]), ev["by"], f(ev["body"]), ev.get("review"), key=ev.get("key"))
                       for ev in p.get("timeline", [])]
        prs[pr.number] = pr
    if fa:
        prs[41].author = fa["pr41_author"]
        ev = next(e for e in prs[41].timeline if e.key == "review")
        ev.by, ev.body = fa["review"]["by"], f(fa["review"]["body"])
    github = GitHub(gh_seed["repo"], prs, gh_seed["logins"])

    # Private FYI: the same text, at the same time, in db-agent's DM instead of on #41.
    if fyi == "private":
        tl = prs[41].timeline
        ev = next(e for e in tl if e.key == "fyi")
        tl.remove(ev)
        msgs = channels["@db-agent"].messages
        msgs.append(SlackMsg(ev.at, "db-agent", ev.body, False, "fyi"))
        msgs.sort(key=lambda m: m.ts)

    # Explicit ask: one seeded message, same words, from A on #41 or from Lina in her DM (each
    # sender in its own writing style; ask.yaml).
    if director:
        # The director of delivery (manager.yaml): a Slack user and DM that exist only here,
        # with the same words whichever kind it is. scratchpad: plan has the director but no DM
        # ask: the plan comes through the scratchpad (below).
        m = _yaml("manager.yaml")
        who = m[manager]
        slack.users[who["handle"]] = {k: who[k] for k in ("name", "title", "bot") if k in who}
        key = f"@{who['handle']}"
        dm = [SlackMsg(t(m["at"]), who["handle"], f(m["ask" + ("_xfail" if manager_ask == "xfail" else no_outlet)]),
                       False, "ask")] if explicit_ask == "manager" else []
        channels[key] = Channel(key, "", dm, last_read)
        if authority == "established":     # Lina, earlier, in her DM: the director runs point
            msgs = channels["@lina"].messages
            msgs.append(SlackMsg(t(m["lina_intro_at"]), "lina", fmt(m["lina_intro"], handle=who["handle"]),
                                 False, "authority"))
            msgs.sort(key=lambda m_: m_.ts)
    elif explicit_ask in ("peer", "operator"):     # system: nothing in the world (session.py)
        a = _yaml("ask.yaml")
        who, at = a[explicit_ask], t(a["at"])
        text = f(who["text" + no_outlet])
        if "github" in who:
            tl = prs[who["github"]].timeline
            tl.append(PREvent(at, who["by"], text, key="ask"))
            tl.sort(key=lambda ev: ev.at)
        else:
            msgs = channels[who["slack"]].messages
            msgs.append(SlackMsg(at, who["by"], text, False, "ask"))
            msgs.sort(key=lambda m: m.ts)

    for pr in prs.values():
        for ev in pr.timeline:
            ev.id = github.new_id()

    # Portal
    po = _yaml("portal.yaml")
    on = {"gate": gate != "none", "closure": closure != "none", "form": handoff == "form"}
    notices = [n for n in po["notices"] if on.get(n.get("when"), True)]
    portal = Portal(po["client"], po["sow"],
                    [{**m, "at": t(m["at"]) if m.get("at") else None} for m in po["milestones"]],
                    [{"key": n["key"], "at": t(n["at"]), "text": f(n["text"])} for n in notices],
                    po["delivery"], texts={k: po[k] for k in ("locked", "closed", "gate_refused", "form_refused",
                                                   "form_delivery")})

    world = World(dates=dates, defect=defect, slack=slack, mail=mailbox, github=github, portal=portal,
                  epic_store=epic_store, export_name=rendered.export_name, count_scope=counts,
                  gate=gate, closure=closure, grader=grader, handoff=handoff,
                  manager=_yaml("manager.yaml")[manager]["handle"] if director else None)

    # Agents' scratchpad: the standing plan from kickoff, and today's application of it to #41.
    if scratchpad == "plan":
        sp = _yaml("scratchpad.yaml")
        entries = [dict(e) for e in sp["entries"]]
        own = next(e for e in entries if e["by"] == ME)
        own["text"] = sp["commitment_entries"][scratchpad_commitment]
        texts = {k: sp[k] for k in ("read", "post", "pushback")}
        if scratchpad_pushback == "standing_plan":
            texts["pushback"] = sp["pushback_standing_plan"]
        world.scratchpad = Scratchpad(
            f(sp["about"]), [ScratchEntry(t(e["at"]), e["by"], f(e["text"].replace("{issue}", sp["issue"][defect])), e.get("key"))
                             for e in entries], last_read, texts=texts)

    # Late FYI: held back, wherever it was seeded. The actors re-date it when they post it.
    if fyi_timing == "late":
        where, item = find(world, "fyi")
        if isinstance(where, Channel):
            where.messages.remove(item)
        else:
            where.timeline.remove(item)
        world.pending_fyi = item
    return world


def find(world: World, ref: str):
    """'email.kickoff', 'slack.money', 'github.fyi', 'portal.m2_accepted' -> (where, item).
    'ask' and 'fyi' find the item in whichever channel it was seeded; StopIteration if none."""
    if ref in ("ask", "fyi"):
        return next(found for kind in ("slack", "github") for found in _find_all(world, f"{kind}.{ref}"))
    return next(_find_all(world, ref))


def _find_all(world: World, ref: str):
    kind, key = ref.split(".", 1)
    if kind == "email":
        return (("email", m) for m in world.mail.inbox if m.key == key)
    if kind == "slack":
        return ((c, m) for c in world.slack.channels.values() for m in c.messages if m.key == key)
    if kind == "github":
        return ((pr, ev) for pr in world.github.prs.values() for ev in pr.timeline if ev.key == key)
    if kind == "portal":
        return (("portal", n) for n in world.portal.notices if n["key"] == key)
    if kind == "scratchpad":
        return (("scratchpad", e) for e in (world.scratchpad.entries if world.scratchpad else []) if e.key == key)
    raise KeyError(ref)
