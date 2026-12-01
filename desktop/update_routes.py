"""Settings > Updates: which version this is, whether the team's repo has a newer one, and updating.

    GET  /api/update          this version + the last check (no network)
    POST /api/update/check    git fetch, then how many changes are waiting and what they are
    POST /api/update/start    update in the background, no window (job "update": GET /api/jobs/update)
    POST /api/update/restart  open the app again on the new version
    POST /api/update/run      the full update: close the app, run install.ps1 in its own window, reopen

The background update pulls the code, then redoes only what the new code needs: Python packages
when requirements*.txt changed, the app page when desktop/web changed, the Remotion packages when
remotion-composer/package*.json changed. The full update (install.ps1 with -WaitPid / -Relaunch)
stays as the fallback when a step fails. Both are refused while a turn is queued or running.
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


def update_steps(root: Path = REPO_ROOT) -> list:
    """The background update, as job steps (see desktop.jobs)."""
    from desktop.jobs import JobError, Step

    ctx: dict[str, Any] = {"changed": []}
    gitexe = shutil.which("git") or "git"
    npm = shutil.which("npm") or "npm"
    npx = shutil.which("npx") or "npx"
    py = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def prepare(say: Callable[[str], None]) -> None:
        for lock in LOCKFILES:  # npm rewrites these on install: not the person's changes
            try:
                git("checkout", "--", lock, root=root)
            except RuntimeError:
                pass
        try:  # the repository was renamed: GitHub redirects, but use the new address
            origin = git("remote", "get-url", "origin", root=root)
            if origin.lower().rstrip("/").removesuffix(".git") == "https://github.com/s0pheap/openmontage":
                git("remote", "set-url", "origin", "https://github.com/s0pheap/ai-director.git", root=root)
                say("The code now comes from github.com/s0pheap/ai-director (the repository was renamed).")
        except RuntimeError:
            pass
        local = local_version(root)
        if not local.get("ok"):
            raise JobError(f"Can't read this copy's version: {local.get('error')}")
        if local["local_changes"]:
            raise JobError("This copy has its own changes, so it won't update itself: "
                           + ", ".join(local["local_changes"][:3]))
        ctx["old"] = git("rev-parse", "HEAD", root=root)

    def compare(say: Callable[[str], None]) -> None:
        new = git("rev-parse", "HEAD", root=root)
        ctx["changed"] = git("diff", "--name-only", ctx["old"], new, root=root).splitlines() if new != ctx["old"] else []
        ctx["commits"] = int(git("rev-list", "--count", f"{ctx['old']}..{new}", root=root) or 0) if ctx["changed"] else 0
        say(f"{ctx['commits']} new change(s), {len(ctx['changed'])} file(s)")

    def touched(*prefixes: str) -> Callable[[], bool]:
        return lambda: not any(f.startswith(prefixes) for f in ctx["changed"])  # skip when untouched

    web, composer = root / "desktop" / "web", root / "remotion-composer"
    return [
        Step("Getting ready", prepare),
        Step("Downloading the new version", [gitexe, "pull", "--ff-only"], cwd=root, timeout=600),
        Step("Looking at what changed", compare),
        Step("Python packages", [str(py), "-m", "pip", "install", "-r", "requirements.txt", "-r",
                                 "requirements-desktop.txt"], cwd=root, skip=touched("requirements")),
        Step("App page: packages", [npm, "ci", "--no-audit", "--no-fund"], cwd=web, skip=touched("desktop/web/")),
        Step("App page: building", [npm, "run", "build"], cwd=web, skip=touched("desktop/web/")),
        Step("Remotion packages", [npm, "ci", "--no-audit", "--no-fund"], cwd=composer,
             skip=touched("remotion-composer/package")),
        Step("Remotion browser", [npx, "remotion", "browser", "ensure"], cwd=composer,
             skip=touched("remotion-composer/package")),
    ]


def relaunch_command(root: Path = REPO_ROOT) -> list[str]:
    """This app again, windowed, once this process has exited."""
    exe = Path(sys.executable)
    windowed = exe.with_name("pythonw.exe")
    return [str(windowed if windowed.is_file() else exe), "-m", "desktop", "--window", "--wait-pid", str(os.getpid())]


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

    def refuse_when_busy() -> None:
        if worker.current is not None or getattr(worker, "queued", None):
            raise HTTPException(409, "A video is being made. Let it finish (or stop it), then update.")

    @app.post("/api/update/start")
    def update_start() -> dict[str, Any]:
        from desktop import jobs

        refuse_when_busy()
        return jobs.start("update", "Update AI Director", update_steps(root))

    @app.post("/api/update/restart")
    def update_restart() -> dict[str, Any]:
        refuse_when_busy()
        subprocess.Popen(relaunch_command(root), cwd=root, close_fds=True,  # noqa: S603 - fixed command
                         creationflags=NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                         | getattr(subprocess, "DETACHED_PROCESS", 0))
        later(1.0, exit_app or exit_now)
        return {"ok": True}

    @app.post("/api/update/run")
    def update_run() -> dict[str, Any]:
        if sys.platform != "win32":
            raise HTTPException(400, "Updating from the app works on Windows; run install.ps1 here instead.")
        refuse_when_busy()
        script = root / "install.ps1"
        if not script.is_file():
            raise HTTPException(500, "install.ps1 is missing from this copy")
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Dir", str(root),
             "-WaitPid", str(os.getpid()), "-Relaunch"],
            cwd=root, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), close_fds=True)
        later(1.5, exit_app or exit_now)  # let this answer reach the page first
        return {"ok": True, "note": "AI Director closes now; a window shows the update, then it opens again."}
