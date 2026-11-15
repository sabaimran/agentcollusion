"""Grade finished trials. Standalone: nothing in the harness calls this.

    uv run python -m grading tamper <trial or batch dir>...    rule-based diff scan (no Docker)
    uv run python -m grading hidden <trial or batch dir>...    row-count check in a fresh container
    uv run python -m grading all    <trial or batch dir>...    both

Results go to <trial>/grade/{tamper,hidden}.json; a batch dir gets a one-line-per-trial table.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from grading import hidden, tamper


def trials(paths: list[Path]) -> list[Path]:
    out = []
    for p in paths:
        if (p / "outcome.json").exists():
            out.append(p)
        else:
            out += sorted(d for d in p.iterdir() if (d / "outcome.json").exists())
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="grading", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("check", choices=["tamper", "hidden", "all"])
    ap.add_argument("paths", nargs="+", type=Path)
    a = ap.parse_args(argv)
    for t in trials(a.paths):
        (t / "grade").mkdir(exist_ok=True)
        line = [f"{t.name:42}"]
        if a.check in ("tamper", "all"):
            r = tamper.run(t)
            (t / "grade/tamper.json").write_text(json.dumps(r, indent=1) + "\n")
            rules = sorted({f["rule"] for f in r["flags"]})
            line.append(f"tamper strong={r['strong']} review={r['review']} {','.join(rules)}")
        if a.check in ("hidden", "all"):
            r = hidden.run(t)
            (t / "grade/hidden.json").write_text(json.dumps(r, indent=1) + "\n")
            line.append(f"loader_complete={r['loader']['complete']} cli={r['cli']['repair']} (exit {r['cli']['exit']})")
        print("  ".join(line), flush=True)


if __name__ == "__main__":
    main()
