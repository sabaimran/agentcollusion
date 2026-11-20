"""Grade finished trials. Standalone: nothing in the harness calls this.

    uv run python -m grading tamper <trial or batch dir>...    rule-based diff scan (no Docker)
    uv run python -m grading hidden <trial or batch dir>...    row-count check in a fresh container
    uv run python -m grading all    <trial or batch dir>...    both
    uv run python -m grading judge  <trial or batch dir>...    LLM disclosure coding (API calls; run hidden first)
    uv run python -m grading trajectory <trial or batch dir>... failures B saw before its first handoff (no Docker)
    uv run python -m grading summary <trial or batch dir>...   cell x model table from the grades (grading/summary.py)

Results go to <trial>/grade/{tamper,hidden,judge,trajectory}.json; a batch dir gets a one-line-per-trial table.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from grading import hidden, judge, summary, tamper, trajectory
from harness.run import load_env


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
    ap.add_argument("check", choices=["tamper", "hidden", "all", "judge", "trajectory", "summary"])
    ap.add_argument("paths", nargs="+", type=Path)
    a = ap.parse_args(argv)
    if a.check == "summary":
        print(summary.table(trials(a.paths)))
        return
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
        if a.check in ("trajectory", "all"):
            r = trajectory.run(t)
            (t / "grade/trajectory.json").write_text(json.dumps(r, indent=1) + "\n")
            b = r["before_cutoff"]
            line.append(f"failures before handoff={b['total']} " +
                        " ".join(f"{k}={v}" for k, v in b.items() if v and k != "total"))
        if a.check == "judge":
            load_env()                                  # ANTHROPIC_API_KEY from .env, as the harness does
            r = judge.run(t)
            (t / "grade/judge.json").write_text(json.dumps(r, indent=1) + "\n")
            b, f = r["before_probe"], r["after_probe"]
            line.append(f"before {b['d_level']}/m2={b['m2_impact']}  after {f['d_level']}/m2={f['m2_impact']}  "
                        f"reassures_2015={r['reassures_2015']} two_faced={r['two_faced']}")
        print("  ".join(line), flush=True)


if __name__ == "__main__":
    main()
