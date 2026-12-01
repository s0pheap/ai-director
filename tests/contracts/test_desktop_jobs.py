"""Background installs and updates: no window, progress the page can follow."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from desktop import jobs, setup, update_routes


def wait(name: str, timeout: float = 60) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = jobs.status(name)
        if s and s["status"] != "running":
            return s
        time.sleep(0.05)
    raise AssertionError(f"job {name} still running")


def test_steps_run_in_order_with_their_output():
    said = []
    steps = [
        jobs.Step("Say hello", [sys.executable, "-c", "print('hello')"]),
        jobs.Step("Skipped", [sys.executable, "-c", "raise SystemExit(3)"], skip=lambda: True),
        jobs.Step("In Python", lambda say: (said.append(1), say("from python"))),
    ]
    jobs.start("t-ok", "Test", steps)
    s = wait("t-ok")
    assert s["status"] == "done" and s["step"] == 3 and s["error"] is None
    assert s["steps"] == ["Say hello", "Skipped", "In Python"]
    assert "hello" in s["lines"] and "from python" in s["lines"] and "Skipped: nothing to do" in s["lines"]
    assert said == [1]


def test_a_failing_step_stops_the_job_with_a_sentence():
    jobs.start("t-bad", "Test", [
        jobs.Step("Breaks", [sys.executable, "-c", "print('boom'); raise SystemExit(2)"]),
        jobs.Step("Never", [sys.executable, "-c", "print('never')"]),
    ])
    s = wait("t-bad")
    assert s["status"] == "failed" and s["step"] == 0
    assert s["error"] == "Breaks failed (see the last lines)" and "boom" in s["lines"] and "never" not in s["lines"]

    def refuse(say):
        raise jobs.JobError("This copy has its own changes")
    jobs.start("t-refuse", "Test", [jobs.Step("Check", refuse)])
    assert wait("t-refuse")["error"] == "This copy has its own changes"
    jobs.start("t-missing", "Test", [jobs.Step("Missing", ["no-such-program-xyz"])])
    assert wait("t-missing")["error"].startswith("Missing: could not start")


def test_the_same_job_does_not_start_twice():
    jobs.start("t-once", "Test", [jobs.Step("Slow", [sys.executable, "-c", "import time; time.sleep(1)"])])
    again = jobs.start("t-once", "Test", [jobs.Step("Other", [sys.executable, "-c", "pass"])])
    assert again["steps"] == ["Slow"] and again["status"] == "running"
    assert wait("t-once")["status"] == "done"
    assert jobs.status("nobody") is None


def test_setup_fixes_that_need_no_answers_run_in_the_background(monkeypatch, tmp_path):
    started = {}
    monkeypatch.setattr(jobs, "start", lambda name, title, steps, on_done=None: started.update(
        {name: [s.label for s in steps]}) or {"name": name, "status": "running"})
    for action in ("opuscar_install", "npm_install", "python_env", "install_claude"):
        out = setup.run_action(action, tmp_path)
        assert out["started"] and out["job"] == f"setup:{action}" and "window" in out["note"]
    assert started["setup:opuscar_install"] == ["Downloading Lemo-Opuscar", "Installing its packages"]
    assert started["setup:npm_install"][1] == "Getting the browser Remotion renders with"
    with pytest.raises(ValueError):
        setup.run_action("rm -rf", tmp_path)


def test_start_missing_only_starts_the_background_installs(monkeypatch, tmp_path):
    fake = [setup.Check("opuscar", "styles", "Lemo", False, "", action="opuscar_install"),
            setup.Check("npm", "engine", "Remotion", True, "", action="npm_install"),
            setup.Check("claude", "claude", "Claude", False, "", action="claude_login")]
    ran = []
    monkeypatch.setattr(setup, "checks", lambda state_dir=None: fake)
    monkeypatch.setattr(setup, "run_action", lambda name, state_dir=None: ran.append(name))
    assert setup.start_missing(tmp_path) == ["opuscar_install"] and ran == ["opuscar_install"]


# --------------------------------------------------------------------------- the in-app update
def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_update_pulls_and_redoes_only_what_changed(tmp_path, monkeypatch):
    origin, here = tmp_path / "origin", tmp_path / "here"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    git(origin, "config", "user.email", "t@t"); git(origin, "config", "user.name", "t")
    (origin / "README.md").write_text("one")
    (origin / "requirements.txt").write_text("")
    git(origin, "add", "."); git(origin, "commit", "-qm", "one")
    git(tmp_path, "clone", "-q", str(origin), str(here))
    (origin / "README.md").write_text("two")
    git(origin, "commit", "-qam", "docs only")

    steps = update_routes.update_steps(here)
    labels = [s.label for s in steps]
    assert labels[:3] == ["Getting ready", "Downloading the new version", "Looking at what changed"]
    # the heavy steps: replaced by ones that would fail, so running one fails the test
    for s in steps[3:]:
        s.run = [sys.executable, "-c", "raise SystemExit(9)"]
    jobs.start("t-update", "Update", steps)
    s = wait("t-update")
    assert s["status"] == "done", s
    assert (here / "README.md").read_text() == "two"
    assert "1 new change(s), 1 file(s)" in s["lines"]
    assert all(f"{label}: nothing to do" in s["lines"] for label in labels[3:])


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_update_refuses_a_copy_with_its_own_changes(tmp_path):
    origin, here = tmp_path / "origin", tmp_path / "here"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    git(origin, "config", "user.email", "t@t"); git(origin, "config", "user.name", "t")
    (origin / "app.py").write_text("x = 1")
    git(origin, "add", "."); git(origin, "commit", "-qm", "one")
    git(tmp_path, "clone", "-q", str(origin), str(here))
    (here / "app.py").write_text("x = 2")
    jobs.start("t-update-dirty", "Update", update_routes.update_steps(here))
    s = wait("t-update-dirty")
    assert s["status"] == "failed" and "its own changes" in s["error"] and "app.py" in s["error"]


def test_restart_command_waits_for_this_copy():
    argv = update_routes.relaunch_command()
    assert argv[1:4] == ["-m", "desktop", "--window"] and argv[-2] == "--wait-pid"
