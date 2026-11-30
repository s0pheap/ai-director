"""OpenMontage Desktop (prototype): drive the user's own Claude Code headlessly.

The desktop app runs the user's unmodified ``claude`` program in print mode
(``claude -p ... --output-format stream-json``), signed in with the user's own
account. Questions, permission prompts and stage approvals reach the app
through a small local MCP server (``desktop.mcp_server``) and come back as
answers the person gives with buttons. The app never reads Claude credentials.

The app's own state (sessions, cards, remembered approvals) lives OUTSIDE the repo, in
``%LOCALAPPDATA%\\OpenMontageDesktop`` (``~/.openmontage-desktop`` elsewhere; override with
``OPENMONTAGE_DESKTOP_HOME``). Outside the repo, the agent's "read the repo" allow rule does
not reach it, and fixed deny rules block its file tools there too, so a turn cannot answer its
own cards or rewrite what was approved. That raises the bar; it is not a wall: a turn that may
run Python runs as the person.
"""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _state_dir() -> Path:
    override = os.environ.get("OPENMONTAGE_DESKTOP_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if os.name == "nt" and local:
        return Path(local) / "OpenMontageDesktop"
    return Path.home() / ".openmontage-desktop"


STATE_DIR = _state_dir()

# Programs that came inside AI Director Setup: <install folder>\runtime next to the code in
# <install folder>\app (override with OPENMONTAGE_RUNTIME). Put first on PATH so the app and
# everything it starts (Claude Code, ffmpeg, Remotion, git for updates) use them.
RUNTIME_PARTS = ("python", "node", "ffmpeg/bin", "git/cmd", "git/bin")


def runtime_dir() -> Path:
    override = os.environ.get("OPENMONTAGE_RUNTIME", "").strip()
    return Path(override).expanduser() if override else REPO_ROOT.parent / "runtime"


def use_runtime(root: Path | None = None, env: "os._Environ[str] | dict[str, str] | None" = None) -> list[str]:
    """Prepend the bundled program folders that exist to PATH. Returns the ones added."""
    root = runtime_dir() if root is None else root
    env = os.environ if env is None else env
    found = [str(root / part) for part in RUNTIME_PARTS if (root / part).is_dir()]
    if found:
        rest = [p for p in env.get("PATH", "").split(os.pathsep) if p and p not in found]
        env["PATH"] = os.pathsep.join(found + rest)
    return found


use_runtime()
DEFAULT_PORT = 4760
MCP_SERVER_NAME = "openmontage"
