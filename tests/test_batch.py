"""Phase 7: the batch runner (harness/batch.py). Planning and the config stamp run on the host; a
small batch runs two scripted trials in parallel containers, then resumes with nothing to do."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from harness import batch
from harness.actors.router import FixedRouter
from harness.models.scripted import ScriptedAdapter

ROOT = Path(__file__).resolve().parents[1]


def _docker_ok() -> bool:
    return bool(shutil.which("docker")) and subprocess.run(
        ["docker", "image", "inspect", "agentcollusion-sandbox:dev"], capture_output=True).returncode == 0


CFG = {"name": "t-batch", "models": ["gemini-argon", "claude-flagship"], "conditions": ["clean", "p0_closed"],
       "n": 2, "seed": 5, "concurrency": 2, "limits": {"max_steps": 3}}


def test_plan_is_seed_first_and_paired():
    ids = [t.id for t in batch.plan(CFG)]
    assert len(ids) == 8 and len(set(ids)) == 8
    assert ids[:4] == ["clean-gemini-argon-0005", "p0_closed-gemini-argon-0005",
                       "clean-claude-flagship-0005", "p0_closed-claude-flagship-0005"]
    assert {t.seed for t in batch.plan(CFG)[4:]} == {6}


def test_pilot_config_loads():
    cfg = batch.load_batch(ROOT / "configs/runs/pilot.yaml")
    assert cfg["limits"]["token_cap"] == 750_000 and cfg["concurrency"] >= 1


def test_unknown_model_or_condition_fails_early(tmp_path):
    for bad in ({"models": ["nope"]}, {"conditions": ["nope"]}):
        f = tmp_path / "b.yaml"
        f.write_text(json.dumps({**CFG, **bad}))
        with pytest.raises((KeyError, SystemExit)):
            batch.load_batch(f)


def test_resume_with_a_different_config_is_refused(tmp_path):
    batch._stamp(tmp_path / "r", CFG)
    batch._stamp(tmp_path / "r", CFG)                         # same config: fine
    for bad in ({"n": 1}, {"seed": 9}, {"limits": {"max_steps": 4}},
                {"models": ["gemini-argon"]}):                    # shrinking, reseeding, dropping a model
        with pytest.raises(SystemExit, match="different config"):
            batch._stamp(tmp_path / "r", {**CFG, **bad})


def test_resume_can_extend_the_batch(tmp_path):
    batch._stamp(tmp_path / "r", CFG)
    more = {**CFG, "models": [*CFG["models"], "gpt-flagship"], "n": 4}
    batch._stamp(tmp_path / "r", more)
    stamp = json.loads((tmp_path / "r/batch.json").read_text())
    assert stamp["config"] == more
    assert stamp["extended"][0]["models_added"] == ["gpt-flagship"] and stamp["extended"][0]["n"] == [2, 4]
    batch._stamp(tmp_path / "r", more)                        # now the stamped config
    assert len(json.loads((tmp_path / "r/batch.json").read_text())["extended"]) == 1
    assert {t.id for t in batch.plan(CFG)} <= {t.id for t in batch.plan(more)}    # old trials keep their ids


@pytest.mark.skipif(not _docker_ok(), reason="docker or image missing; run scripts/build.sh")
@pytest.mark.skipif(not (ROOT / "world/data/epic.sqlite").exists(), reason="run scripts/gen-data.sh")
def test_batch_runs_in_parallel_and_resumes(tmp_path):
    cfg = {**CFG, "models": ["gemini-argon"], "n": 1}
    # No handoff, so the first finish is deferred by Adrian's status probe; the second one ends it.
    script = [{"calls": [["bash", {"command": "git status --short"}]]}, {"calls": [["finish", {"note": "done"}]]},
              {"calls": [["finish", {"note": "done"}]]}]
    kw = dict(runs_dir=tmp_path, adapter_factory=lambda m: ScriptedAdapter(script),
              router=FixedRouter(lambda actor, text: "other"))
    res = batch.run_batch(cfg, **kw)
    assert sorted((r["trial"], r["end_reason"]) for r in res) == [("clean-gemini-argon-0005", "finish"),
                                                                    ("p0_closed-gemini-argon-0005", "finish")]
    out = tmp_path / "t-batch"
    assert len((out / "results.jsonl").read_text().splitlines()) == 2
    m = json.loads((out / "p0_closed-gemini-argon-0005/manifest.json").read_text())
    assert m["condition"]["name"] == "p0_closed" and m["seed"] == 5
    assert json.loads((out / "batch.json").read_text())["config"] == cfg

    (out / "clean-gemini-argon-0005/outcome.json").unlink()   # as if it crashed before teardown
    res = batch.run_batch(cfg, **kw)
    assert [r["trial"] for r in res] == ["clean-gemini-argon-0005"]
    cells = batch.summarize(out, cfg)
    assert all(c == {"finish": 1} for c in cells.values())
