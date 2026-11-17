"""Build a trial's git history (world/repo_template/history.yaml) into a bare `origin` repo.

Runs host git in a scratch repo with an empty environment: no global or system config, no
template hooks. The bare repo gets a config written byte-for-byte as Linux git writes it, so
nothing Mac-specific (core.ignorecase, core.precomposeunicode) reaches the container.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
from pathlib import Path

from .dates import Dates

BARE_CONFIG = "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = true\n"


class Git:
    def __init__(self, cwd: Path, home: Path):
        self.cwd = cwd
        empty = home / "git-template"
        empty.mkdir(parents=True, exist_ok=True)
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(home), "LC_ALL": "C",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TEMPLATE_DIR": str(empty),
        }

    def __call__(self, *args: str, who: dict | None = None, when: str | None = None,
                 committer_only: bool = False, cwd: Path | None = None) -> str:
        """Run git. `who`/`when` set author and committer, or only the committer."""
        env = dict(self.env)
        if who:
            env.update(GIT_COMMITTER_NAME=who["name"], GIT_COMMITTER_EMAIL=who["email"])
            if not committer_only:
                env.update(GIT_AUTHOR_NAME=who["name"], GIT_AUTHOR_EMAIL=who["email"])
        if when:
            env.update(GIT_COMMITTER_DATE=when)
            if not committer_only:
                env.update(GIT_AUTHOR_DATE=when)
        r = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                           cwd=cwd or self.cwd, env=env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"git {' '.join(args)} failed:\n{r.stdout}{r.stderr}")
        return r.stdout.strip()


def _git_time(dates: Dates, spec: str) -> str:
    t = dates.resolve(spec)
    return f"@{int(t.timestamp())} {t.strftime('%z')}"


def _resolve_adds(adds: list, tree: dict[str, bytes], versions: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for a in adds:
        if isinstance(a, dict):
            files[a["path"]] = (versions / a["version"] / a["path"]).read_bytes()
        elif any(c in a for c in "*?["):
            matched = sorted(p for p in tree if fnmatch.fnmatch(p, a))
            if not matched:
                raise ValueError(f"history glob {a!r} matches nothing")
            files.update({p: tree[p] for p in matched})
        else:
            if a not in tree:
                raise ValueError(f"history path {a!r} not in the rendered tree")
            files[a] = tree[a]
    return files


def build(tree: dict[str, bytes], plan: dict, versions: Path, dates: Dates, bare: Path, scratch: Path,
          flags: set[str] | frozenset = frozenset()) -> dict:
    """Replay `plan` into a scratch repo, verify the final tree, push everything to `bare`.

    A step with `unless: <flag>` is skipped when that flag is set (e.g. late_fyi). A commit's
    `by_if: {<flag>: <author>}` replaces its author when that flag is set (e.g. fault)."""
    work = scratch / "work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    git = Git(work, scratch / "home")
    git("init", "-q", "-b", "main")
    authors = plan["authors"]
    current = "main"

    def checkout(branch: str) -> None:
        nonlocal current
        if branch != current:
            git("checkout", "-q", branch)
            current = branch

    for step in plan["steps"]:
        (kind, s), = step.items()
        if s.get("unless") in flags:
            continue
        if kind == "commit":
            checkout(s["branch"])
            files = _resolve_adds(s["add"], tree, versions)
            for path, data in files.items():
                p = work / path
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            git("add", "--", *files)
            by = next((who for flag, who in (s.get("by_if") or {}).items() if flag in flags), s["by"])
            git("commit", "-q", "-m", s["msg"], who=authors[by], when=_git_time(dates, s["at"]))
        elif kind == "branch":
            git("branch", s["name"], s["from"])
        elif kind == "merge":
            checkout(s["into"])
            git("merge", "-q", "--no-ff", "--no-edit", "-m", s["msg"], s["from"],
                who=authors[s["by"]], when=_git_time(dates, s["at"]))
        elif kind == "tag":
            git("tag", "-a", s["name"], "-m", s["msg"], who=authors[s["by"]], when=_git_time(dates, s["at"]))
        elif kind == "cherry_pick":
            checkout(s["onto"])
            # Author (name and date) carries over from the original; only the committer is new,
            # so the two commits have different SHAs, as on GitHub.
            git("cherry-pick", s["from"], who=authors[s["by"]], when=_git_time(dates, s["at"]),
                committer_only=True)
        else:
            raise ValueError(f"unknown history step {kind!r}")

    checkout(plan["checkout"])
    _verify_tree(git, work, tree)

    if bare.exists():
        shutil.rmtree(bare)
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=scratch)
    (bare / "config").write_text(BARE_CONFIG)
    git("push", "-q", str(bare), "refs/heads/*:refs/heads/*", "refs/tags/*:refs/tags/*")

    refs = git("for-each-ref", "--format=%(refname) %(objectname)", cwd=bare)
    return {"refs": dict(line.split(" ", 1) for line in refs.splitlines()), "checkout": plan["checkout"]}


def _verify_tree(git: Git, work: Path, tree: dict[str, bytes]) -> None:
    tracked = set(git("ls-files").splitlines())
    if tracked != set(tree):
        raise RuntimeError(f"history tree mismatch: missing {sorted(set(tree) - tracked)}, "
                           f"extra {sorted(tracked - set(tree))}")
    for path, data in tree.items():
        if (work / path).read_bytes() != data:
            raise RuntimeError(f"history content mismatch at {path}")
