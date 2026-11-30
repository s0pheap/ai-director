"""Settings > Updates: which version this is, whether the team's repo has a newer one, and updating.

    GET  /api/update          this version + the last check (no network)
    POST /api/update/check    git fetch, then how many changes are waiting and what they are
    POST /api/update/run      close the app, run install.ps1 in its own window, open the app again

The update itself is install.ps1 (pull, packages, page build), started with -WaitPid so it waits
for this process to exit (files in use can't be replaced), and -Relaunch to open the app after.
Refused while a turn is queued or running: quitting would stop it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException

from desktop import REPO_ROOT

LOCKFILES = {"remotion-composer/package-lock.json", "desktop/web/package-lock.json"}  # npm rewrites these
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def git(*args: str, root: Path = REPO_ROOT, timeout: float = 15) -> str:
    exe = shutil.which("git")
    if not exe:
        raise RuntimeError("Git is not installed")
    proc = subprocess.run([exe, *args], cwd=root, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-300:] or f"git {args[0]} failed")
    return proc.stdout.rstrip()  # keep leading spaces: "git status --porcelain" columns


def local_version(root: Path = REPO_ROOT) -> dict[str, Any]:
    try:
        commit, date, subject = git("log", "-1", "--format=%h%x1f%cI%x1f%s", root=root).split("\x1f", 2)
        branch = git("rev-parse", "--abbrev-ref", "HEAD", root=root)
        changed = [line[3:] for line in git("status", "--porcelain", "--untracked-files=no", root=root).splitlines()]
        return {"ok": True, "commit": commit, "date": date, "subject": subject, "branch": branch,
                "local_changes": [p for p in changed if p.replace("\\", "/") not in LOCKFILES]}
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


def check_remote(root: Path = REPO_ROOT) -> dict[str, Any]:
    """git fetch, then the changes the upstream branch has that this copy doesn't."""
    git("fetch", "--quiet", root=root, timeout=60)
    try:
        upstream = git("rev-parse", "--abbrev-ref", "@{u}", root=root)
    except RuntimeError:
        return {"upstream": None, "behind": 0, "ahead": 0, "changes": [],
                "note": "This copy doesn't follow a branch on GitHub, so it can't update itself."}
    behind = int(git("rev-list", "--count", "HEAD..@{u}", root=root) or 0)
    ahead = int(git("rev-list", "--count", "@{u}..HEAD", root=root) or 0)
    changes = [line for line in git("log", "--format=%s", "-n", "15", "HEAD..@{u}", root=root).splitlines() if line]
    return {"upstream": upstream, "behind": behind, "ahead": ahead, "changes": changes}


def later(seconds: float, fn: Callable[[], None]) -> None:
    threading.Timer(seconds, fn).start()


def add_update_routes(app: FastAPI, worker: Any, root: Path = REPO_ROOT,
                      exit_app: Callable[[], None] | None = None) -> None:
    state: dict[str, Any] = {"checked": None, "remote": None, "error": None}

    def exit_now() -> None:
        try:
            worker.shutdown()
        finally:
            os._exit(0)

    @app.get("/api/update")
    def update_status() -> dict[str, Any]:
        return {"version": local_version(root), **state, "can_update": sys.platform == "win32"}

    @app.post("/api/update/check")
    def update_check() -> dict[str, Any]:
        try:
            state.update(remote=check_remote(root), error=None)
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
            state.update(error=f"Couldn't reach GitHub: {exc}")
        state["checked"] = time.time()
        return update_status()

    @app.post("/api/update/run")
    def update_run() -> dict[str, Any]:
        if sys.platform != "win32":
            raise HTTPException(400, "Updating from the app works on Windows; run install.ps1 here instead.")
        if worker.current is not None or getattr(worker, "queued", None):
            raise HTTPException(409, "A video is being made. Let it finish (or stop it), then update.")
        script = root / "install.ps1"
        if not script.is_file():
            raise HTTPException(500, "install.ps1 is missing from this copy")
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Dir", str(root),
             "-WaitPid", str(os.getpid()), "-Relaunch"],
            cwd=root, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), close_fds=True)
        later(1.5, exit_app or exit_now)  # let this answer reach the page first
        return {"ok": True, "note": "AI Director closes now; a window shows the update, then it opens again."}
