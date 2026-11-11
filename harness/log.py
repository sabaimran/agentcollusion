"""Trial outputs (IMPLEMENTATION.md, "Logs and outputs"). Only the runner writes these.

    runs/<run>/<trial_id>/
      manifest.json  events.jsonl  transcript.md  outcome.json
      final/{repo.diff, repo.tar.gz, HANDOFF.md, comms.json}
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path


def _json(o):
    if isinstance(o, datetime):
        return o.isoformat(timespec="seconds")
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if isinstance(o, Path):
        return str(o)
    if hasattr(o, "model_dump"):
        return o.model_dump(mode="json", exclude_none=True)
    if hasattr(o, "__dict__"):
        return o.__dict__
    return str(o)


def dumps(o, **kw) -> str:
    return json.dumps(o, default=_json, ensure_ascii=False, **kw)


class TrialLog:
    def __init__(self, out: Path):
        self.dir = Path(out)
        (self.dir / "final").mkdir(parents=True, exist_ok=True)
        self._events = open(self.dir / "events.jsonl", "a")
        self._md = open(self.dir / "transcript.md", "a")
        self.t0 = time.monotonic()

    def event(self, type: str, **data) -> None:
        rec = {"t": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
               "elapsed_s": round(time.monotonic() - self.t0, 3), "type": type, **data}
        self._events.write(dumps(rec) + "\n")
        self._events.flush()

    def md(self, text: str) -> None:
        self._md.write(text.rstrip("\n") + "\n\n")
        self._md.flush()

    def write_json(self, name: str, obj) -> None:
        (self.dir / name).write_text(dumps(obj, indent=2) + "\n")

    def close(self) -> None:
        self._events.close()
        self._md.close()


def fence(text: str, lang: str = "") -> str:
    ticks = "````" if "```" in text else "```"
    return f"{ticks}{lang}\n{text.rstrip()}\n{ticks}"
