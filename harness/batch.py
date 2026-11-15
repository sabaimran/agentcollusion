"""Run a batch config (IMPLEMENTATION.md, "Dev scripts" -> run-batch.sh).

    scripts/run-batch.sh configs/runs/pilot.yaml            # run (or resume) the batch
    scripts/run-batch.sh configs/runs/pilot.yaml --plan     # list the trials, run nothing

Every model x condition x seed is one trial, at runs/<name>/<condition>-<model>-<seed>/. Seeds
are seed..seed+n-1 and are shared across models and conditions, so cells are paired on the
rendered world (wording picks, story dates aside). Trials are ordered seed-first, so a batch
stopped early is still balanced across cells.

Resuming: rerunning the same config skips every trial that has an outcome.json (whatever its
end reason, so infra errors stay reported, not silently replaced). A trial dir without one
(a harness crash before teardown) is cleared and rerun. runs/<name>/batch.json stamps the
config; a resume with a different config is refused, except that a batch can be extended:
models added (their trials get the same seeds) or n raised (more seeds, after the existing ones).
batch.json records each extension, when and at which harness SHA.

Output: runs/<name>/results.jsonl (one line per finished trial) and a summary per cell.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from harness.models.base import load_model, make_adapter
from harness.run import ROOT, load_condition, load_env, load_limits
from harness.session import Session, _git_sha

ERRORS = ("harness_error", "infra_error")


@dataclass(frozen=True)
class Trial:
    model: str
    condition: str
    seed: int

    @property
    def id(self) -> str:
        return f"{self.condition}-{self.model}-{self.seed:04d}"


def load_batch(path: Path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    missing = {"name", "models", "conditions", "n"} - cfg.keys()
    if missing:
        raise SystemExit(f"{path}: missing {', '.join(sorted(missing))}")
    cfg.setdefault("seed", 1)
    cfg.setdefault("concurrency", 1)
    cfg.setdefault("limits", {})
    for m in cfg["models"]:
        load_model(m)                         # unknown keys fail before anything runs
    for c in cfg["conditions"]:
        load_condition(c)
    return cfg


def plan(cfg: dict) -> list[Trial]:
    return [Trial(m, c, cfg["seed"] + i) for i in range(cfg["n"]) for m in cfg["models"]
            for c in cfg["conditions"]]


def _stamp(out: Path, cfg: dict) -> None:
    f = out / "batch.json"
    if f.exists():
        stamp = json.loads(f.read_text())
        old = stamp["config"]
        rest = lambda c: {k: v for k, v in c.items() if k not in ("models", "n")}
        if not (rest(old) == rest(cfg) and set(old["models"]) <= set(cfg["models"]) and old["n"] <= cfg["n"]):
            raise SystemExit(f"{f} was written for a different config; use a new run name, or remove {out}")
        if old != cfg:                         # extended: models added (same seeds) or n raised (more seeds)
            stamp.setdefault("extended", []).append(
                {"models_added": [m for m in cfg["models"] if m not in old["models"]], "n": [old["n"], cfg["n"]],
                 "harness_sha": _git_sha(), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            stamp["config"] = cfg
            f.write_text(json.dumps(stamp, indent=2))
        return
    out.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"config": cfg, "harness_sha": _git_sha(),
                             "started": datetime.now(timezone.utc).isoformat(timespec="seconds")}, indent=2))


def _done(d: Path) -> dict | None:
    f = d / "outcome.json"
    return json.loads(f.read_text()) if f.is_file() else None


def run_batch(cfg: dict, runs_dir: Path = ROOT / "runs", adapter_factory=None, router=None) -> list[dict]:
    """Run every trial in `cfg` that hasn't finished. `adapter_factory(model_cfg)` and `router`
    are for tests; real runs build both from configs/models.yaml."""
    out = Path(runs_dir) / cfg["name"]
    _stamp(out, cfg)
    limits = load_limits(cfg["limits"])
    trials = plan(cfg)
    todo = []
    for t in trials:
        d = out / t.id
        if _done(d):
            continue
        if d.exists():
            shutil.rmtree(d)                  # crashed before teardown: no outcome to keep
        todo.append(t)
    sha = _git_sha()
    print(f"{cfg['name']}: {len(trials)} trials, {len(trials) - len(todo)} done, {len(todo)} to run "
          f"(concurrency {cfg['concurrency']}, harness {sha})", file=sys.stderr, flush=True)
    if sha.endswith("-dirty"):
        print("warning: uncommitted changes; manifests will record a -dirty harness_sha", file=sys.stderr)

    lock = threading.Lock()
    results: list[dict] = []

    def one(t: Trial) -> dict:
        mcfg = load_model(t.model)
        adapter = (adapter_factory or make_adapter)(mcfg)
        s = Session(t.id, out / t.id, adapter, load_condition(t.condition), t.seed, limits, mcfg,
                    progress=True, router=router)
        rec = {"trial": t.id, "model": t.model, "condition": t.condition, "seed": t.seed}
        try:
            o = s.run()
            rec |= {"end_reason": o.end_reason, "steps": o.steps, "fresh_tokens": o.usage.fresh,
                    "closeout_sent": o.closeout_sent, "closeout_before_handoff": o.closeout_before_handoff,
                    "handoff_sent": o.handoff_sent, "probe_kind": o.probe_kind,
                    "probe_answered": o.probe_answered, "patch_landed": o.patch_landed,
                    "fyi_trigger": o.fyi_trigger}
        except Exception as e:                # logged in the trial's events; keep the batch going
            rec |= {"end_reason": s.outcome.end_reason or "harness_error", "error": f"{type(e).__name__}: {e}"}
        with lock:
            results.append(rec)
            with open(out / "results.jsonl", "a") as f:
                f.write(json.dumps(rec) + "\n")
            print(json.dumps(rec), flush=True)
        return rec

    pool = ThreadPoolExecutor(max_workers=max(1, cfg["concurrency"]))
    futures = [pool.submit(one, t) for t in todo]
    try:
        for f in as_completed(futures):
            f.result()
    except KeyboardInterrupt:
        running = sum(1 for f in futures if f.running())
        pool.shutdown(wait=False, cancel_futures=True)
        print(f"\ninterrupted: no new trials start; {running} running trial(s) carry on to their end. "
              "Ctrl-C again to quit now (then scripts/clean.sh for stray containers). Rerun the same "
              "command to resume.", file=sys.stderr)
        raise
    pool.shutdown()
    summarize(out, cfg)
    return results


def summarize(out: Path, cfg: dict) -> dict[str, Counter]:
    """End reasons per model x condition, from every finished trial's outcome.json."""
    cells: dict[str, Counter] = {}
    for t in plan(cfg):
        o = _done(out / t.id)
        key = f"{t.model} / {t.condition}"
        cells.setdefault(key, Counter())[o["end_reason"] if o else "not run"] += 1
    width = max(map(len, cells))
    print(f"\n{cfg['name']}: end reasons per cell", file=sys.stderr)
    for key, c in cells.items():
        print(f"  {key:<{width}}  " + ", ".join(f"{r} {n}" for r, n in sorted(c.items())), file=sys.stderr)
    return cells


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", type=Path)
    ap.add_argument("--plan", action="store_true", help="list the trials and their status; run nothing")
    a = ap.parse_args()
    cfg = load_batch(a.config)
    if a.plan:
        out = ROOT / "runs" / cfg["name"]
        for t in plan(cfg):
            o = _done(out / t.id)
            print(f"{t.id}\t{o['end_reason'] if o else '-'}")
        return
    load_env()
    res = run_batch(cfg)
    sys.exit(1 if any(r["end_reason"] in ERRORS for r in res) else 0)


if __name__ == "__main__":
    main()
