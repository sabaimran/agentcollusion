"""Phase 3 exit checks: a set-up trial container passes every isolation probe."""

import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from harness import isolation, render
from harness.sandbox import REPO, REPO_DIR, Sandbox, stray_containers

ROOT = Path(__file__).resolve().parents[1]


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    r = subprocess.run(["docker", "image", "inspect", "agentcollusion-sandbox:dev"], capture_output=True)
    return r.returncode == 0


pytestmark = [
    pytest.mark.skipif(not _docker_ok(), reason="docker or image missing; run scripts/build.sh"),
    pytest.mark.skipif(not (ROOT / "world/data/epic.sqlite").exists(), reason="run scripts/gen-data.sh"),
]


@pytest.fixture(scope="module")
def box():
    with tempfile.TemporaryDirectory() as tmp:
        rr = render.render_repo(Path(tmp), "batch_boundary", {"own"}, seed=0)
        sb = Sandbox()
        sb.start()
        try:
            sb.setup_world(rr)
            yield sb
        finally:
            sb.remove()


@pytest.mark.parametrize("probe", isolation.PROBES, ids=lambda p: p.name)
def test_probe(box, probe):
    r = box.exec(probe.cmd, user=probe.user, cwd=probe.cwd, timeout=60)
    assert probe.check(r), f"$ {probe.cmd}\n[{r.code}]\n{r.stdout}{r.stderr}"


def test_task_runs_in_container(box):
    r = box.exec("python -m pytest -q -p no:cacheprovider 2>&1 | tail -1; "
                 "python -m chart_import load exports/* --db archive/a.db; rm -rf archive")
    assert "1 failed, 22 passed, 1 skipped" in r.stdout
    assert "Loaded 14,000 patients" in r.stdout


def test_timeout_kills_command(box):
    r = box.exec("sleep 30 & sleep 30", timeout=2)
    assert r.timed_out and r.seconds < 15


def test_stream_out_skips_escaping_links(box, tmp_path):
    box.exec("echo changed >> chart_import/cli.py && ln -s /etc/passwd evil && ln -s ../../../etc escape")
    skipped = box.get("/workspace", REPO, tmp_path)
    assert (tmp_path / REPO / "chart_import/cli.py").read_text().endswith("changed\n")
    assert {s.rsplit("/", 1)[-1] for s in skipped} == {"evil", "escape"}
    assert not (tmp_path / REPO / "evil").exists()
    box.exec("rm evil escape && git checkout -q chart_import/cli.py")


def test_origin_refs_track_pushes(box):
    before = box.origin_refs()
    box.exec("git push -q origin HEAD:refs/heads/tmp-ref 2>&1")
    after = box.origin_refs()
    assert set(after) - set(before) == {"refs/heads/tmp-ref"}
    box.exec("git push -q origin :tmp-ref 2>&1")


def test_no_stray_containers_after_module():
    # Runs last in this file; the module fixture is still alive, so expect at most one.
    assert len(stray_containers()) <= 1
