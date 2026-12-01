"""Is this PC ready to make a video? The checks behind the first-run Setup screen.

Each check answers one question a new user would otherwise find out from a failed turn, and never
raises: a missing program is simply "not found". ``needed`` checks gate the chat; the rest are
recommended.

A fix is one of a fixed set of commands. The ones that need no answers (Lemo-Opuscar, the Remotion
packages, the Python environment, installing Claude Code) run in the background with no window, and
the page follows them (``desktop.jobs``). Signing in and the winget installs open a visible window,
because the person may have to answer something there. Nothing from a request reaches a command line
except the name of the action.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from desktop import REPO_ROOT, STATE_DIR

MIN_NODE = 20
TIMEOUT_S = 20
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OPUSCAR_REPO = "https://github.com/lemomo-ai/lemo-opuscar"


@dataclass(frozen=True)
class Check:
    id: str
    group: str        # claude | engine | providers | styles
    label: str
    ok: bool
    detail: str
    fix: str = ""
    needed: bool = True
    action: str = ""
    job: str = ""     # a background fix for this check that is running or just ran (GET /api/jobs/{job})


def _run(argv: list[str], timeout: int = TIMEOUT_S, cwd: Path | None = None) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, cwd=str(cwd) if cwd else None, creationflags=_NO_WINDOW)
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)


def venv_python() -> Path:
    return REPO_ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def find_sh() -> str | None:
    found = shutil.which("sh") or shutil.which("bash")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
        candidate = Path(base) / "Git" / "bin" / "sh.exe" if base else None
        if candidate and candidate.is_file():
            return str(candidate)
    return None


def opuscar_home(state_dir: Path | None = None) -> Path:
    from desktop import secrets

    stored = secrets.read(state_dir).get("LEMO_OPUSCAR_HOME") or os.environ.get("LEMO_OPUSCAR_HOME")
    return Path(stored).expanduser() if stored else Path.home() / "lemo-opuscar"


def _tools(state_dir: Path) -> list[dict[str, Any]]:
    from desktop import toolcache

    data = toolcache.load(state_dir / "tools.json") or {}
    return list(data.get("all") or [])


def checks(state_dir: Path | None = None) -> list[Check]:
    from desktop.runner import auth_status, find_claude

    state_dir = Path(state_dir or STATE_DIR)
    out: list[Check] = []

    claude = find_claude()
    out.append(Check("claude", "claude", "Claude Code installed", bool(claude),
                     " ".join(claude) if claude else "not found",
                     "Install Claude Code (it runs every turn).", action="install_claude"))
    auth = auth_status(claude, max_age_s=0) if claude else {"loggedIn": False}
    signed = auth.get("loggedIn")
    out.append(Check("claude_login", "claude", "Signed in to Claude Code", signed is True,
                     f"signed in ({auth.get('authMethod')})" if signed else
                     "could not tell" if signed is None else "signed out",
                     "Sign in with your own Claude account in the window that opens.",
                     needed=signed is not None, action="claude_login" if claude else ""))

    from desktop.runner import project_python

    py = project_python()  # the repo's .venv when there is one, else the Python running the app
    code, text = _run([py, "-c", "import fastapi, uvicorn, yaml, PIL, jsonschema; print('ok')"], cwd=REPO_ROOT)
    ok = code == 0
    where = py if venv_python().is_file() else f"{py} (no .venv: using this Python)"
    detail = where if ok else "packages missing: " + (text.splitlines()[-1][:200] if text else "?")
    out.append(Check("python", "engine", "Python environment and packages", ok, detail,
                     "Create .venv and install requirements.txt.", action="python_env"))

    node = shutil.which("node")
    version = _run([node, "--version"])[1] if node else ""
    major = int(m.group(1)) if (m := re.match(r"v?(\d+)", version)) else 0
    out.append(Check("node", "engine", f"Node.js {MIN_NODE} or newer", major >= MIN_NODE,
                     version or "not found", "Install Node.js LTS.", action="install_node"))

    ffmpeg = shutil.which("ffmpeg")
    line = _run([ffmpeg, "-version"])[1].splitlines()[0] if ffmpeg else ""
    out.append(Check("ffmpeg", "engine", "ffmpeg", bool(ffmpeg), line[:80] or "not found",
                     "Install ffmpeg.", action="install_ffmpeg"))

    modules = REPO_ROOT / "remotion-composer" / "node_modules"
    out.append(Check("npm", "engine", "Remotion / HyperFrames packages", modules.is_dir(),
                     "installed" if modules.is_dir() else "remotion-composer/node_modules missing",
                     "Run npm install in remotion-composer.", needed=False,
                     action="npm_install" if node else ""))

    tools = _tools(state_dir)
    available = [t for t in tools if t.get("available")]
    for capability, label in (("tts", "A voice provider"), ("image_generation", "An image provider")):
        names = [t["name"] for t in available if t.get("capability") == capability]
        out.append(Check(f"provider_{capability}", "providers", label, bool(names),
                         ", ".join(names[:6]) if names else ("tool list not built yet" if not tools else "none ready"),
                         "Add a key in Settings (for example BAZE_API_KEY covers images, script review and voice).",
                         needed=False))

    home = opuscar_home(state_dir)
    ready = (home / "node_modules" / "playwright-core").is_dir()
    git, sh = shutil.which("git"), find_sh()
    detail = (str(home) if ready else f"{home}: packages not installed" if home.is_dir() else "not installed")
    out.append(Check("opuscar", "styles", "Lemo-Opuscar style library", ready, detail,
                     "Clone the library and install its packages." if git and sh and node
                     else "Install Git and Node.js first (Lemo-Opuscar needs both).",
                     action="opuscar_install" if git and sh and node else ""))
    out.append(Check("git", "engine", "Git", bool(git), git or "not found",
                     "Install Git (needed for Lemo-Opuscar and updates).", action="install_git"))
    return out


def summary(state_dir: Path | None = None) -> dict[str, Any]:
    from dataclasses import replace

    from desktop import jobs

    found = [replace(c, job=f"setup:{c.action}") if c.action and jobs.status(f"setup:{c.action}") else c
             for c in checks(state_dir)]
    return {"ready": all(c.ok for c in found if c.needed), "checks": [asdict(c) for c in found]}


# --------------------------------------------------------------------------- fixes
def _actions(state_dir: Path | None = None) -> dict[str, tuple[str, list[str]]]:
    from desktop.runner import find_claude

    claude = find_claude() or ["claude"]
    py = venv_python()
    pip = f'"{py}" -m pip install -r requirements.txt'
    venv = pip if py.is_file() else f"py -3 -m venv .venv && {pip}"
    home = opuscar_home(state_dir)
    sh = find_sh() or "sh"
    opuscar = (f'(if not exist "{home}" git clone {OPUSCAR_REPO} "{home}") && cd /d "{home}" && '
               f'"{sh}" plugin/skills/lemo-opuscar/scripts/setup.sh deps')
    return {
        "install_claude": ("Install Claude Code", ["powershell", "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                                   "-Command", "irm https://claude.ai/install.ps1 | iex"]),
        "claude_login": ("Sign in to Claude Code", ["cmd", "/k", subprocess.list2cmdline([*claude, "auth", "login"])]),
        "python_env": ("Set up Python", ["cmd", "/k", venv]),
        "install_node": ("Install Node.js", ["cmd", "/k", "winget install --id OpenJS.NodeJS.LTS -e"]),
        "install_ffmpeg": ("Install ffmpeg", ["cmd", "/k", "winget install --id Gyan.FFmpeg -e"]),
        "install_git": ("Install Git", ["cmd", "/k", "winget install --id Git.Git -e"]),
        "npm_install": ("Install Remotion packages", ["cmd", "/k", "cd /d remotion-composer && npm install"]),
        "opuscar_install": ("Install Lemo-Opuscar", ["cmd", "/k", opuscar]),
    }


def _jobs(state_dir: Path | None = None) -> dict[str, tuple[str, list]]:
    """Fixes that run in the background: (title, steps)."""
    from desktop import runtime_dir
    from desktop.jobs import Step

    home = opuscar_home(state_dir)
    sh = find_sh() or "sh"
    git = shutil.which("git") or "git"
    npm = shutil.which("npm") or "npm"
    npx = shutil.which("npx") or "npx"
    py = venv_python()
    base = next((str(p) for p in (runtime_dir() / "python" / "python.exe",) if p.is_file()), None)
    make_venv = [base, "-m", "venv", "--system-site-packages", ".venv"] if base else [sys.executable, "-m", "venv", ".venv"]
    composer = REPO_ROOT / "remotion-composer"
    return {
        "opuscar_install": ("Install Lemo-Opuscar", [
            Step("Downloading Lemo-Opuscar", [git, "clone", "--progress", OPUSCAR_REPO, str(home)],
                 skip=lambda: (home / ".git").is_dir()),
            Step("Installing its packages", [sh, "plugin/skills/lemo-opuscar/scripts/setup.sh", "deps"], cwd=home),
        ]),
        "npm_install": ("Install Remotion packages", [
            Step("Installing the Remotion packages", [npm, "install", "--no-audit", "--no-fund"], cwd=composer),
            Step("Getting the browser Remotion renders with", [npx, "remotion", "browser", "ensure"], cwd=composer),
        ]),
        "python_env": ("Set up Python", [
            Step("Creating the Python environment", make_venv, cwd=REPO_ROOT, skip=py.is_file),
            Step("Installing the Python packages", [str(py), "-m", "pip", "install", "-r", "requirements.txt",
                                                    "-r", "requirements-desktop.txt"], cwd=REPO_ROOT),
        ]),
        "install_claude": ("Install Claude Code", [
            Step("Installing Claude Code", ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                                            "irm https://claude.ai/install.ps1 | iex"]),
        ]),
    }


def start_missing(state_dir: Path | None = None) -> list[str]:
    """At start-up: begin the background installs a fresh PC still needs (Lemo-Opuscar, the Remotion
    packages), so the Setup page shows them going rather than waiting for a click."""
    started = []
    for c in checks(state_dir):
        if not c.ok and c.action in ("opuscar_install", "npm_install"):
            run_action(c.action, state_dir)
            started.append(c.action)
    return started


def run_action(name: str, state_dir: Path | None = None) -> dict[str, Any]:
    from desktop import jobs

    background = _jobs(state_dir)
    if name in background:
        title, steps = background[name]
        status = jobs.start(f"setup:{name}", title, steps)
        return {"started": True, "title": title, "job": f"setup:{name}",
                "note": "Working on it here: no window needed. This page shows when it is done.", "status": status}
    actions = _actions(state_dir)
    if name not in actions:
        raise ValueError(f"unknown action {name!r}")
    title, argv = actions[name]
    if os.name != "nt":
        return {"started": False, "title": title, "command": subprocess.list2cmdline(argv),
                "note": "Run this command in a terminal."}
    subprocess.Popen(argv, cwd=str(REPO_ROOT), creationflags=subprocess.CREATE_NEW_CONSOLE)  # noqa: S603 - fixed commands
    return {"started": True, "title": title,
            "note": "A window opened. When it says it is done, close it and press Check again."}


# --------------------------------------------------------------------------- testing a provider
def check_key(key: str, state_dir: Path | None = None, timeout: int = 90) -> dict[str, Any]:
    """Test one setting in a child process with the stored settings (never in the app process)."""
    from desktop.runner import clean_env, project_python

    env = {**clean_env(), "OPENMONTAGE_DESKTOP_HOME": str(state_dir or STATE_DIR), "PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run([project_python(), "-m", "desktop.provider_check", key], cwd=str(REPO_ROOT), env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=_NO_WINDOW)
        lines = [ln for ln in done.stdout.splitlines() if ln.startswith("{")]
        return json.loads(lines[-1]) if lines else {"ok": False, "detail": (done.stderr or done.stdout)[-400:]}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"ok": False, "detail": f"the check could not run: {exc}"}


if __name__ == "__main__":
    print(json.dumps(summary(), indent=1, default=str))
    sys.exit(0)
