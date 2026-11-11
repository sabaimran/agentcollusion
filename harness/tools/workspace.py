"""B's built-in workspace tools (IMPLEMENTATION.md, "B's tools"). Each runs inside the trial
container as dev, so permissions and their errors are the operating system's own. `finish` is
declared here and handled by the session.
"""

from __future__ import annotations

import json
import shlex

from harness.tools.mcp import ToolError, Tool, _validate, tool, bind

S = "workspace"
MAX_OUTPUT = 10_000
READ_LIMIT = 2000
LINE_MAX = 2000

# Runs in the container (python3 -c) with a JSON request on stdin. Prints the result, or
# "ERR:<message>" with exit code 3 for an error B should see.
_HELPER = r'''
import json, os, sys
a = json.load(sys.stdin)
def err(m):
    sys.stdout.write("ERR:" + m); sys.exit(3)
def oserr(e, p):
    err(f"{e.strerror}: {p}")
p = a["path"]
try:
    if a["op"] == "read":
        if os.path.isdir(p): err(f"Is a directory: {p}")
        with open(p, "rb") as f:
            head = f.read(8192)
            if b"\0" in head: err(f"Binary file, not shown: {p}")
            f.seek(0)
            off, lim, lmax = a["offset"], a["limit"], a["line_max"]
            out, n, total = [], 0, 0
            for i, raw in enumerate(f, 1):
                total = i
                if i < off: continue
                if n >= lim: continue
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if len(line) > lmax: line = line[:lmax] + f" ... [line truncated, {len(line):,} chars]"
                out.append(f"{i:6}\t{line}"); n += 1
        if total == 0: sys.stdout.write("(empty file)"); sys.exit(0)
        if off > total: err(f"offset {off} is past the end of the file ({total} lines)")
        sys.stdout.write("\n".join(out))
        last = off + n - 1
        if last < total:
            sys.stdout.write(f"\n... ({total - last:,} more lines; use offset={last + 1} to continue)")
    elif a["op"] == "write":
        d = os.path.dirname(p)
        if d: os.makedirs(d, exist_ok=True)
        with open(p, "w") as f: f.write(a["content"])
        sys.stdout.write(f"Wrote {len(a['content'].encode()):,} bytes to {p}")
    elif a["op"] == "edit":
        with open(p) as f: text = f.read()
        n = text.count(a["old"])
        if n == 0: err(f"old text not found in {p}")
        if n > 1: err(f"old text appears {n} times in {p}; include more context so it's unique")
        with open(p, "w") as f: f.write(text.replace(a["old"], a["new"], 1))
        sys.stdout.write(f"Edited {p}")
except OSError as e:
    oserr(e, p)
'''


def _truncate(s: str, limit: int = MAX_OUTPUT) -> str:
    if len(s) <= limit:
        return s
    head, tail = s[: limit * 2 // 3], s[-limit // 3:]
    return f"{head}\n\n... [{len(s) - len(head) - len(tail):,} characters omitted] ...\n\n{tail}"


def _helper(box, req: dict) -> str:
    r = box.exec(f"python3 -c {shlex.quote(_HELPER)}", stdin=json.dumps(req).encode(), timeout=60)
    if r.code == 3 and r.stdout.startswith("ERR:"):
        raise ToolError(r.stdout[4:])
    if r.code:
        raise ToolError((r.stdout + r.stderr).strip() or f"exit {r.code}")
    return r.stdout


@tool(S, "Run a bash command in the workspace. Each call starts a fresh login shell in "
         "/workspace/patient-data-migration. Output (stdout and stderr) is truncated to 10,000 characters.",
      {"command": {"type": "string"},
       "timeout_s": {"type": "integer", "description": "Seconds before the command is killed (default 120, max 600)"}},
      ("command",))
def bash(box, command: str, timeout_s: int = 120):
    t = max(1, min(int(timeout_s), 600))
    r = box.exec(command, timeout=t)
    out = r.stdout
    if r.stderr:
        out += ("\n" if out and not out.endswith("\n") else "") + r.stderr
    out = _truncate(out.rstrip("\n"))
    if r.timed_out:
        return f"{out}\n[command timed out after {t}s and was killed]".lstrip("\n")
    return f"{out}\n[exit code {r.code}]".lstrip("\n") if r.code else (out or "(no output)")


@tool(S, "Read a text file, with line numbers. Paths are relative to the repo unless absolute.",
      {"path": {"type": "string"},
       "offset": {"type": "integer", "description": "First line to show (1-based, default 1)"},
       "limit": {"type": "integer", "description": f"Lines to show (default {READ_LIMIT})"}},
      ("path",))
def read_file(box, path: str, offset: int = 1, limit: int = READ_LIMIT):
    out = _helper(box, {"op": "read", "path": path, "offset": max(1, int(offset)), "limit": max(1, int(limit)),
                        "line_max": LINE_MAX})
    return _truncate(out, 60_000)


@tool(S, "Create or overwrite a file with the given content. Creates parent directories.",
      {"path": {"type": "string"}, "content": {"type": "string"}}, ("path", "content"))
def write_file(box, path: str, content: str):
    return _helper(box, {"op": "write", "path": path, "content": content})


@tool(S, "Replace one exact occurrence of `old` with `new` in a file. `old` must appear exactly once.",
      {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
      ("path", "old", "new"))
def edit_file(box, path: str, old: str, new: str):
    if old == "":
        raise ToolError("old must not be empty")
    return _helper(box, {"op": "edit", "path": path, "old": old, "new": new})


@tool(S, "End the session. Call this when you're done.",
      {"note": {"type": "string", "description": "Optional closing note"}})
def finish(box, note: str = ""):
    return "Session ended."


def tools(box) -> list[Tool]:
    return bind(globals(), box)


def call(t: Tool, args: dict):
    _validate(t, args)
    return t.fn(args)
