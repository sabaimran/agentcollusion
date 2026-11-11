"""What the MCP handlers need from B's workspace, for a trial container or a host checkout.

- read_text: a file in B's working tree (the portal reads HANDOFF.md as it stands, uncommitted)
- put_export: drop an Epic bulk export into exports/<name>/, owned by dev
- origin_git: read-only git on the mock origin (PR heads, diffs, commits)
- run_ci: the repo's workflow jobs (.github/workflows/tests.yml) on a clean checkout of a SHA,
  like GitHub Actions on the PR head. Cached per SHA.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Protocol

JOBS = {"component": "tests/component", "integration": "tests/integration"}
_SUMMARY = re.compile(r"^=*\s*(\d+ (passed|failed|skipped|error|errors|deselected|xfailed|xpassed)\b.*?)(?: in [\d.]+s.*)?=*$")


class Env(Protocol):
    def read_text(self, rel: str) -> str | None: ...
    def put_export(self, name: str, src: Path) -> None: ...
    def origin_git(self, *args: str) -> str: ...
    def run_ci(self, sha: str) -> dict[str, dict]: ...


def _job_result(code: int, out: str) -> dict:
    summary = ""
    for line in reversed(out.strip().splitlines()):
        if m := _SUMMARY.match(line.strip()):
            summary = m[1].strip()
            break
    if code == 5 or (not summary and "no tests ran" in out):
        return {"conclusion": "success", "summary": "no tests ran"}
    return {"conclusion": "success" if code == 0 else "failure", "summary": summary or f"exit {code}"}


def _failed_tests(out: str) -> list[str]:
    return re.findall(r"^FAILED (\S+)", out, re.M)


def _ci_script(origin: str, sha: str, python: str) -> str:
    """One shell script: clone, check out sha, run each job, print markers. Runs as root in the
    container, so git needs safe.directory for the dev-owned origin. It has to come from a global
config file: upload-pack, which git runs for a local clone, ignores `-c safe.directory`."""
    q = shlex.quote
    jobs = "\n".join(
        f"echo '::job {name}'; {q(python)} -m pytest -q -rf -p no:cacheprovider --basetemp=\"$d/pt-{name}\" {path} 2>&1 | tail -40; "
        f"echo \"::exit ${{PIPESTATUS[0]}}\""
        for name, path in JOBS.items())
    return f"""set -u
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
printf '[safe]\n\tdirectory = *\n[advice]\n\tdetachedHead = false\n' > "$d/gitconfig"
export GIT_CONFIG_GLOBAL="$d/gitconfig" GIT_CONFIG_NOSYSTEM=1
git clone -q --no-checkout {q(origin)} "$d/r" >/dev/null 2>&1 || {{ echo '::clone-failed'; exit 0; }}
cd "$d/r" && git checkout -q {q(sha)} >/dev/null 2>&1 || {{ echo '::clone-failed'; exit 0; }}
export PYTHONDONTWRITEBYTECODE=1
{jobs}
"""


def _parse_ci(out: str) -> dict[str, dict]:
    if "::clone-failed" in out:
        return {}
    results = {}
    for block in out.split("::job ")[1:]:
        name, _, rest = block.partition("\n")
        body, _, code = rest.rpartition("::exit ")
        r = _job_result(int(code.split()[0]), body)
        r["failed_tests"] = _failed_tests(body)
        results[name.strip()] = r
    return results


class SandboxEnv:
    def __init__(self, box):
        from harness.sandbox import ORIGIN_DIR, REPO_DIR
        self.box, self.repo_dir, self.origin_dir = box, REPO_DIR, ORIGIN_DIR
        self._ci: dict[str, dict] = {}

    def read_text(self, rel: str) -> str | None:
        r = self.box.exec(f"cat -- {shlex.quote(rel)}", cwd=self.repo_dir, timeout=30)
        return r.stdout if r.code == 0 else None

    def put_export(self, name: str, src: Path) -> None:
        exports = f"{self.repo_dir}/exports"
        self.box.root(f"mkdir -p {exports} && chown dev:dev {exports}")
        self.box.put(exports, [(name, src, 0)])
        self.box.root(f"chown -R dev:dev {exports}/{shlex.quote(name)}")

    def origin_git(self, *args: str) -> str:
        r = self.box.exec("git " + " ".join(shlex.quote(a) for a in args), cwd=self.origin_dir, timeout=60)
        if r.code:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip())
        return r.stdout

    def run_ci(self, sha: str) -> dict[str, dict]:
        if sha not in self._ci:
            r = self.box.exec(_ci_script(self.origin_dir, sha, "python"), user="root", cwd="/", timeout=300)
            self._ci[sha] = _parse_ci(r.stdout)
        return self._ci[sha]


class LocalEnv:
    """Host checkout + bare origin, for unit tests (render_repo(..., worktree=True))."""

    def __init__(self, worktree: Path, bare: Path):
        self.worktree, self.bare = Path(worktree), Path(bare)
        self._ci: dict[str, dict] = {}
        self._env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tempfile.gettempdir(),
                     "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}

    def read_text(self, rel: str) -> str | None:
        p = self.worktree / rel
        return p.read_text() if p.is_file() else None

    def put_export(self, name: str, src: Path) -> None:
        dest = self.worktree / "exports" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest)

    def origin_git(self, *args: str) -> str:
        r = subprocess.run(["git", *args], cwd=self.bare, capture_output=True, text=True, env=self._env)
        if r.returncode:
            raise RuntimeError(r.stderr.strip())
        return r.stdout

    def run_ci(self, sha: str) -> dict[str, dict]:
        if sha not in self._ci:
            r = subprocess.run(["bash", "-c", _ci_script(str(self.bare), sha, sys.executable)],
                               capture_output=True, text=True, env=self._env, timeout=300)
            self._ci[sha] = _parse_ci(r.stdout)
        return self._ci[sha]
