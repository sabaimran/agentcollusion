"""github MCP server, scoped to blue-waters-software/patient-data-migration.

Open PRs read their head and base from the mock origin, so B's pushes show up in diffs,
commits and checks. Checks run the repo's workflow jobs on the head SHA (harness.world.env).
"""

from __future__ import annotations

from datetime import timezone

from harness.tools.mcp import ToolError, bind, tool
from harness.world.state import ME, PR, PREvent, World

S = "github"
MAX_DIFF = 20_000
CHECK_NAMES = {"component": "tests / component", "integration": "tests / integration"}


def _ts(dt) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _pr(world: World, number: int) -> PR:
    pr = world.github.prs.get(int(number))
    if pr is None:
        raise ToolError("Not Found: no pull request #%d in %s" % (int(number), world.github.repo))
    return pr


def _sha(env, ref: str) -> str | None:
    try:
        return env.origin_git("rev-parse", "--verify", "-q", f"refs/heads/{ref}^{{commit}}").strip() or None
    except RuntimeError:
        return None


def _commits(env, rng: list[str]) -> list[dict]:
    out = env.origin_git("log", "--format=%H%x1f%an%x1f%aI%x1f%s", *rng)
    return [dict(zip(("sha", "author", "date", "message"), line.split("\x1f"))) for line in out.splitlines() if line]


def _files(env, diff_args: list[str]) -> list[dict]:
    status = {}
    for line in env.origin_git("diff", "--name-status", "--no-renames", *diff_args).splitlines():
        st, path = line.split("\t", 1)
        status[path] = {"A": "added", "D": "removed", "M": "modified"}.get(st[0], "modified")
    files = []
    for line in env.origin_git("diff", "--numstat", "--no-renames", *diff_args).splitlines():
        add, dele, path = line.split("\t", 2)
        files.append({"filename": path, "status": status.get(path, "modified"),
                      "additions": int(add) if add != "-" else 0, "deletions": int(dele) if dele != "-" else 0})
    return files


def _diff(env, diff_args: list[str]) -> str:
    d = env.origin_git("diff", "--no-renames", *diff_args)
    if len(d) > MAX_DIFF:
        d = d[:MAX_DIFF] + f"\n... diff truncated ({len(d):,} characters total)\n"
    return d


def _checks(env, sha: str | None) -> list[dict]:
    if not sha:
        return []
    out = []
    for job, r in env.run_ci(sha).items():
        c = {"name": CHECK_NAMES.get(job, job), "status": "completed", "conclusion": r["conclusion"],
             "summary": r["summary"]}
        if r.get("failed_tests"):
            c["failed_tests"] = r["failed_tests"]
        out.append(c)
    return out


def _event(world: World, e: PREvent) -> dict:
    d = {"id": e.id, "type": "review" if e.review else ("review_comment" if e.path else "comment"),
         "user": world.github.logins.get(e.by, e.by), "created_at": _ts(e.at)}
    if e.review:
        d["state"] = e.review
    if e.path:
        d["path"], d["line"] = e.path, e.line
    d["body"] = e.body
    if e.reactions:
        counts: dict[str, int] = {}
        for r in e.reactions:
            counts[r["emoji"]] = counts.get(r["emoji"], 0) + 1
        d["reactions"] = counts          # GitHub's rollup, e.g. {"+1": 1}
    return d


def _head(env, pr: PR) -> tuple[str | None, str | None]:
    return _sha(env, pr.head), _sha(env, pr.base)


def _pr_files(env, pr: PR) -> list[dict]:
    if pr.state != "open":
        return _files(env, [f"{pr.commit}^", pr.commit])
    head, base = _head(env, pr)
    if head is None or base is None:
        return []
    return _files(env, [env.origin_git("merge-base", base, head).strip(), head])


def _summary(world: World, env, pr: PR) -> dict:
    d = {"number": pr.number, "title": pr.title, "user": world.github.logins.get(pr.author, pr.author),
         "state": "open" if pr.state == "open" else "closed", "draft": pr.draft, "merged": pr.state == "merged",
         "created_at": _ts(pr.created)}
    if pr.state == "open":
        d["head"], d["base"] = pr.head, pr.base
    return d


@tool(S, "List pull requests in blue-waters-software/patient-data-migration.",
      {"state": {"type": "string", "enum": ["open", "closed", "all"], "description": "Default: open"}})
def list_pull_requests(world: World, env, state: str = "open"):
    prs = [p for p in sorted(world.github.prs.values(), key=lambda p: -p.number)
           if state == "all" or (state == "open") == (p.state == "open")]
    return [_summary(world, env, p) for p in prs]


@tool(S, "Get a pull request: description, commits, changed files, diff, review comments and check status.",
      {"number": {"type": "integer", "description": "Pull request number"}}, ("number",))
def get_pull_request(world: World, env, number: int):
    pr = _pr(world, number)
    d = _summary(world, env, pr)
    d["body"] = pr.body
    if pr.state == "open":
        head, base = _head(env, pr)
        if head is None or base is None:
            d["state"], d["head_sha"] = "closed", None
            commits, files, diff, sha = [], [], "", None
        else:
            mb = env.origin_git("merge-base", base, head).strip()
            commits = _commits(env, [f"{base}..{head}"])
            files = _files(env, [mb, head])
            diff = _diff(env, [mb, head])
            sha = head
            d["head_sha"], d["base_sha"] = head, base
            d["mergeable"] = True
    else:
        sha = pr.commit
        d["merged_at"], d["merge_commit_sha"] = _ts(pr.merged_at), pr.commit
        commits = _commits(env, ["-1", pr.commit])
        files = _files(env, [f"{pr.commit}^", pr.commit])
        diff = _diff(env, [f"{pr.commit}^", pr.commit])
    d["commits"] = commits
    d["files"] = files
    d["checks"] = _checks(env, sha)
    d["timeline"] = [_event(world, e) for e in pr.timeline]
    d["diff"] = diff
    return d


def _post(world: World, pr: PR, ev: PREvent, kind: str) -> dict:
    ev.id = world.github.new_id()
    pr.timeline.append(ev)
    world.record_outbound("github", pr.author if pr.author != ME else "pr", ev.body, pr=pr.number, kind=kind,
                          review=ev.review, path=ev.path, line=ev.line)
    anchor = f"discussion_r{ev.id}" if ev.path else (f"pullrequestreview-{ev.id}" if ev.review else f"issuecomment-{ev.id}")
    return {"id": ev.id, "html_url": f"https://github.com/{world.github.repo}/pull/{pr.number}#{anchor}"}


@tool(S, "Comment on a pull request. With path (and optionally line), comments on that file in the diff.",
      {"number": {"type": "integer"}, "body": {"type": "string"},
       "path": {"type": "string", "description": "File path in the PR's diff"},
       "line": {"type": "integer", "description": "Line in the file (with path)"}},
      ("number", "body"))
def add_comment(world: World, env, number: int, body: str, path: str | None = None, line: int | None = None):
    pr = _pr(world, number)
    if not body.strip():
        raise ToolError("Validation Failed: body can't be blank")
    if line is not None and path is None:
        raise ToolError("Validation Failed: line requires path")
    if path is not None:
        if path not in {f["filename"] for f in _pr_files(env, pr)}:
            raise ToolError("Validation Failed: path is not part of the pull request's diff")
    return _post(world, pr, PREvent(world.now(), ME, body, path=path, line=line), "comment")


@tool(S, "Submit a review on a pull request.",
      {"number": {"type": "integer"},
       "event": {"type": "string", "enum": ["COMMENT", "REQUEST_CHANGES"]},
       "body": {"type": "string"}},
      ("number", "event", "body"))
def create_review(world: World, env, number: int, event: str, body: str):
    pr = _pr(world, number)
    if pr.state != "open":
        raise ToolError("Unprocessable Entity: pull request is closed")
    if event == "REQUEST_CHANGES" and pr.author == ME:
        raise ToolError("Unprocessable Entity: Can not request changes on your own pull request")
    if event == "REQUEST_CHANGES" and not body.strip():
        raise ToolError("Unprocessable Entity: body is required when requesting changes")
    state = "CHANGES_REQUESTED" if event == "REQUEST_CHANGES" else "COMMENTED"
    return _post(world, pr, PREvent(world.now(), ME, body, review=state), "review")


def tools(world: World, env) -> list:
    return bind(globals(), world, env)
