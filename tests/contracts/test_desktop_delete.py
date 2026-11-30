"""Deleting a project from the desktop app: files + chat go, a running project is refused."""

from __future__ import annotations

import os
import stat

import pytest
from fastapi import HTTPException

import desktop.server as srv


class FakeWorker:
    def __init__(self):
        self.running: set[str] = set()

    def busy(self, project):
        return "running" if project in self.running else None


def make_project(tmp_path, name="coffee-ad"):
    projects, state = tmp_path / "projects", tmp_path / "state"
    files = projects / name / "assets"
    files.mkdir(parents=True)
    locked = files / "a.png"
    locked.write_bytes(b"png")
    os.chmod(locked, stat.S_IREAD)  # read-only files are removed too
    (state / "sessions" / name).mkdir(parents=True)
    (state / "sessions" / name / "events.jsonl").write_text('{"n": 1}\n', encoding="utf-8")
    return projects, state


def test_delete_removes_files_and_chat(tmp_path):
    projects, state = make_project(tmp_path)
    keep = projects / "other"
    keep.mkdir()
    reg = srv.Registry(state, FakeWorker(), projects)
    reg.get("coffee-ad")  # cached session is dropped too
    assert reg.delete("coffee-ad") == {"ok": True, "deleted": "coffee-ad"}
    assert not (projects / "coffee-ad").exists() and not (state / "sessions" / "coffee-ad").exists()
    assert keep.is_dir()
    assert [p["id"] for p in reg.projects()] == ["other"]


def test_delete_refuses_busy_unknown_and_bad_ids(tmp_path):
    projects, state = make_project(tmp_path)
    worker = FakeWorker()
    worker.running.add("coffee-ad")
    reg = srv.Registry(state, worker, projects)
    with pytest.raises(HTTPException) as busy:
        reg.delete("coffee-ad")
    assert busy.value.status_code == 409 and (projects / "coffee-ad").is_dir()
    for bad, code in (("nope-nope", 404), ("..", 400), ("../state", 400), ("C:", 400)):
        with pytest.raises(HTTPException) as exc:
            reg.delete(bad)
        assert exc.value.status_code == code


def test_looked_at_chat_is_not_a_project(tmp_path):
    projects, state = tmp_path / "projects", tmp_path / "state"
    projects.mkdir()
    reg = srv.Registry(state, FakeWorker(), projects)
    reg.get("just-looked")  # opening an empty project page makes its folder
    assert reg.projects() == []


def test_delete_route_needs_header(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    projects, state = make_project(tmp_path)

    class Worker(FakeWorker):
        current, claude = None, ["claude"]
        def refresh_tools(self): ...
        def apply_settings(self, **kw): ...
        def shutdown(self): ...

    monkeypatch.setattr(srv, "REPO_ROOT", tmp_path)  # Registry's default projects folder
    with TestClient(srv.create_app(state, worker=Worker()), base_url="http://127.0.0.1") as client:
        assert client.delete("/api/projects/coffee-ad").status_code == 403
        r = client.delete("/api/projects/coffee-ad", headers={"X-OpenMontage": "1"})
        assert r.status_code == 200 and not (projects / "coffee-ad").exists()
