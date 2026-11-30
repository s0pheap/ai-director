"""Settings > Updates (desktop/update_routes.py), WebVTT subtitles and the model list."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from desktop import appsettings, update_routes as up
from desktop.library import srt_to_vtt

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


def run(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repos(tmp_path):
    origin, copy = tmp_path / "origin", tmp_path / "copy"
    origin.mkdir()
    run(origin, "init", "-q", "-b", "main")
    run(origin, "config", "user.email", "t@example.com")
    run(origin, "config", "user.name", "t")
    (origin / "a.txt").write_text("1")
    run(origin, "add", ".")
    run(origin, "commit", "-qm", "first")
    run(tmp_path, "clone", "-q", str(origin), str(copy))
    return origin, copy


def test_version_and_check(repos):
    origin, copy = repos
    v = up.local_version(copy)
    assert v["ok"] and v["branch"] == "main" and v["subject"] == "first" and v["local_changes"] == []
    assert up.check_remote(copy)["behind"] == 0
    (origin / "a.txt").write_text("2")
    run(origin, "commit", "-qam", "feat: second")
    remote = up.check_remote(copy)
    assert remote["behind"] == 1 and remote["changes"] == ["feat: second"] and remote["upstream"] == "origin/main"


def test_local_changes_ignore_npm_lockfiles(repos):
    _, copy = repos
    lock = copy / "desktop" / "web" / "package-lock.json"
    lock.parent.mkdir(parents=True)
    lock.write_text("{}")
    run(copy, "add", ".")
    run(copy, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "lock")
    lock.write_text('{"changed": true}')
    assert up.local_version(copy)["local_changes"] == []
    (copy / "a.txt").write_text("mine")
    assert up.local_version(copy)["local_changes"] == ["a.txt"]


def test_run_refused_while_busy_and_starts_installer(repos, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    _, copy = repos
    (copy / "install.ps1").write_text("# test")

    class Worker:
        current, queued = None, []

    started, exited = [], []
    monkeypatch.setattr(up.sys, "platform", "win32")
    monkeypatch.setattr(up, "later", lambda delay, fn: exited.append(fn))
    app = FastAPI()
    worker = Worker()
    up.add_update_routes(app, worker, root=copy, exit_app=lambda: None)
    client = TestClient(app)
    assert client.get("/api/update").json()["version"]["ok"]
    monkeypatch.setattr(up.subprocess, "Popen", lambda args, **kw: started.append(args))  # after git has run
    worker.current = object()
    assert client.post("/api/update/run").status_code == 409 and not started
    worker.current = None
    r = client.post("/api/update/run")
    assert r.status_code == 200 and exited
    args = started[0]
    assert args[args.index("-File") + 1].endswith("install.ps1") and "-Relaunch" in args and "-WaitPid" in args


def test_srt_to_vtt():
    assert srt_to_vtt("﻿1\r\n00:00:01,000 --> 00:00:02,500\r\nHi\r\n".lstrip("﻿")) == \
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500\nHi\n"


def test_model_choices():
    model = next(f for f in appsettings.describe() if f["name"] == "model")
    assert [c["value"] for c in model["choices"]] == ["", "sonnet", "opus", "haiku"]
