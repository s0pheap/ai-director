"""The MCP tool list and registry menus, built ahead of time in their own process.

    python -m desktop.toolcache <tools.json>

Checking every tool's status takes tens of seconds (it probes binaries, keys and local models).
Done inside the MCP server, Claude Code would still see the server as "pending" when the first
permission prompt arrives. So the app builds the list in the background and the server reads it.

It is built in a **separate process** on purpose: discovering the registry loads ``.env`` into
``os.environ``. Inside the app that would hand every API key to Claude Code (and so to any shell
command the agent runs). The child exits; the keys go with it.

The list is rebuilt when it is older than ``MAX_AGE_S`` or ``.env`` changed since it was built.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

MAX_AGE_S = 30 * 60
BUILD_TIMEOUT_S = 300
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")  # mcp__openmontage__<name> must stay within 64 characters
CATALOG_VIEWS = ("summary", "providers", "capabilities", "support")
_lock = threading.Lock()


def describe_tool(tool) -> str:
    doc = (tool.__class__.__doc__ or "").strip().split("\n\n")[0].replace("\n", " ")
    parts = [doc] if doc else []
    head = " / ".join(p for p in (getattr(tool, "capability", ""), getattr(tool, "provider", "")) if p)
    if head:
        parts.append(f"[{head}]")
    if getattr(tool, "capabilities", None):
        parts.append("Does: " + ", ".join(tool.capabilities[:8]) + ".")
    if getattr(tool, "best_for", None):
        parts.append("Best for: " + "; ".join(tool.best_for[:3]) + ".")
    if getattr(tool, "not_good_for", None):
        parts.append("Not for: " + "; ".join(tool.not_good_for[:2]) + ".")
    return " ".join(parts)[:900] or tool.name


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def build() -> dict[str, Any]:
    from tools.base_tool import ToolStatus
    from tools.tool_registry import registry

    registry.discover()
    listed, every, errors = [], [], []
    for name, tool in sorted(registry._tools.items()):  # noqa: SLF001
        try:
            if not _NAME.match(name):
                raise ValueError("name is not a valid MCP tool name")
            status = tool.get_status()
            runtime = getattr(getattr(tool, "runtime", None), "value", str(getattr(tool, "runtime", "")))
            needs = [d[4:] for d in getattr(tool, "dependencies", []) or [] if str(d).startswith("env:")]
            every.append({"name": name, "capability": getattr(tool, "capability", ""),
                          "provider": getattr(tool, "provider", ""), "needs_env": needs,
                          "available": status == ToolStatus.AVAILABLE, "paid": runtime in ("api", "hybrid")})
            if status != ToolStatus.AVAILABLE:
                continue
            schema = _jsonable(dict(tool.input_schema or {}))
            schema.setdefault("type", "object")
            schema.setdefault("properties", {})
            listed.append({"name": name, "description": describe_tool(tool), "inputSchema": schema,
                           "runtime": runtime, "paid": runtime in ("api", "hybrid"),
                           "capability": getattr(tool, "capability", "")})
        except Exception as exc:  # noqa: BLE001 - one broken tool must not lose the whole list
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    catalog: dict[str, Any] = {}
    for view in CATALOG_VIEWS:
        try:
            fn = {"summary": getattr(registry, "provider_menu_summary", registry.provider_menu),
                  "providers": registry.provider_menu, "capabilities": registry.capability_catalog,
                  "support": registry.support_envelope}[view]
            catalog[view] = _jsonable(fn())
        except Exception as exc:  # noqa: BLE001
            errors.append(f"catalog {view}: {type(exc).__name__}: {exc}")
    return {"built": time.time(), "tools": listed, "all": every, "catalog": catalog, "errors": errors}


def write(path: Path) -> dict[str, Any]:
    from desktop.inbox import _write_atomic

    data = build()
    _write_atomic(Path(path), data)
    return data


def load(path: Path | None) -> dict[str, Any] | None:
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read(path: Path | None) -> list[dict[str, Any]] | None:
    data = load(path)
    return list(data.get("tools") or []) if data else None


def free_tools(path: Path | None) -> list[str]:
    """Names of listed tools that run on this PC for free (allowed without a card)."""
    return [t["name"] for t in read(path) or [] if not t.get("paid")]


def stale(path: Path, env_file: Path) -> bool:
    """Missing, old, or built before the settings (app-kept or the repo .env) last changed."""
    from desktop import secrets

    data = load(path)
    if not data:
        return True
    built = float(data.get("built") or 0)
    for changed in (env_file, secrets.secrets_path(Path(path).parent)):
        try:
            if changed.stat().st_mtime > built:
                return True
        except OSError:
            pass
    return time.time() - built > MAX_AGE_S


def building() -> bool:
    return _lock.locked()


def build_command(path: Path, python: str) -> list[str]:
    return [python, "-m", "desktop.toolcache", str(path)]


def refresh(path: Path, python: str | None = None, force: bool = False, env: dict[str, str] | None = None,
            cwd: Path | None = None) -> threading.Thread | None:
    """Rebuild in the background (a child process) when missing or stale. The old list stays in use."""
    from desktop import REPO_ROOT

    root = cwd or REPO_ROOT
    if not force and not stale(Path(path), root / ".env"):
        return None
    if not _lock.acquire(blocking=False):
        return None  # a rebuild is already running

    def run() -> None:
        log = Path(path).with_suffix(".log")
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "wb") as out:
                subprocess.run(build_command(Path(path), python or sys.executable), cwd=str(root), env=env,
                               stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                               timeout=BUILD_TIMEOUT_S, check=False,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            _lock.release()

    thread = threading.Thread(target=run, name="desktop-toolcache", daemon=True)
    thread.start()
    return thread


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    from desktop import secrets

    secrets.apply()  # this child process only: the app itself never loads the keys
    try:
        data = write(Path(argv[0]))
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1
    for line in data["errors"]:
        print("skipped", line, file=sys.stderr)
    print(f"{len(data['tools'])} tools listed", file=sys.stderr)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main(sys.argv[1:]))
