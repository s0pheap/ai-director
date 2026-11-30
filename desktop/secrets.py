"""The provider settings (API keys and options), kept by the app, given only to tool processes.

    <state>/secrets.env      KEY=VALUE lines; the state folder is outside the repo, and the agent's
                             file tools and shell commands that name it are denied (desktop/approvals.py)

Who reads it:
- ``desktop/tool_call.py`` (one OpenMontage tool call), ``desktop/toolcache.py`` (the tool list) and
  the MCP server put it into their own environment before importing the tools (``apply``)
- never the app process, and never Claude Code: a turn's environment has no provider keys

The page only learns whether a key is set and its last four characters, never the value.
``export_env`` writes a copy into the repo ``.env`` for using OpenMontage from a terminal;
``import_env`` takes the values from an existing ``.env`` once.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any, Mapping

from desktop import REPO_ROOT, STATE_DIR

MAX_VALUE = 4000
_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
_lock = threading.Lock()


class SecretError(ValueError):
    """Bad input, shown to the person."""


def secrets_path(state_dir: Path | None = None) -> Path:
    return Path(state_dir or STATE_DIR) / "secrets.env"


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = _LINE.match(line)
        if match and _unquote(match.group(2)):
            out[match.group(1)] = _unquote(match.group(2))
    return out


def read(state_dir: Path | None = None) -> dict[str, str]:
    try:
        return parse(secrets_path(state_dir).read_text(encoding="utf-8"))
    except OSError:
        return {}


def _format(values: Mapping[str, str]) -> str:
    def quoted(v: str) -> str:
        return f'"{v}"' if re.search(r"\s|#|\"|'", v) and '"' not in v else v

    return "".join(f"{k}={quoted(v)}\n" for k, v in sorted(values.items()))


def write(changes: Mapping[str, Any], allowed: set[str], state_dir: Path | None = None) -> dict[str, str]:
    """Set (non-empty text) or remove (None / "") settings. Atomic. Only names from .env.example."""

    with _lock:
        current = read(state_dir)
        for key, value in changes.items():
            if key not in allowed:
                raise SecretError(f"{key} is not a setting in .env.example")
            if value is None or (isinstance(value, str) and not value.strip()):
                current.pop(key, None)
                continue
            if not isinstance(value, str):
                raise SecretError(f"{key} must be text")
            value = value.strip()
            if len(value) > MAX_VALUE or any(c in value for c in "\r\n\0"):
                raise SecretError(f"{key} must be one line, at most {MAX_VALUE} characters")
            current[key] = value
        path = secrets_path(state_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(_format(current), encoding="utf-8", newline="\n")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        _private(path)
        return current


def _private(path: Path) -> None:
    """Only this user may read the file (POSIX). On Windows the profile folder already is."""
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def status(fields: Mapping[str, Mapping[str, Any]], state_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """For each setting: set or not, and what the page may show (last 4 of a key; an option in full)."""
    values = read(state_dir)
    out = {}
    for key, field in fields.items():
        value = values.get(key)
        if value is None:
            out[key] = {"set": False}
        elif field.get("kind") == "secret":
            out[key] = {"set": True, "hint": ("…" + value[-4:]) if len(value) >= 12 else "set"}
        else:
            out[key] = {"set": True, "value": value}
    return out


def apply(environ: os._Environ | dict | None = None, state_dir: Path | None = None) -> int:
    """Put the stored settings into ``environ`` (they win over a stale exported .env). Tool processes only."""
    environ = os.environ if environ is None else environ
    values = read(state_dir)
    environ.update(values)
    return len(values)


# --------------------------------------------------------------------------- the repo .env
def env_file(repo: Path = REPO_ROOT) -> Path:
    return Path(repo) / ".env"


def import_env(allowed: set[str], repo: Path = REPO_ROOT, state_dir: Path | None = None) -> list[str]:
    """Take the values an existing repo .env has (only names from .env.example). Returns the names."""
    try:
        found = {k: v for k, v in parse(env_file(repo).read_text(encoding="utf-8")).items() if k in allowed}
    except OSError:
        return []
    if found:
        write(found, allowed, state_dir)
    return sorted(found)


def import_text(text: str, fields: Mapping[str, Mapping[str, Any]], state_dir: Path | None = None) -> dict[str, list[str]]:
    """Take the values of a .env file someone chose (e.g. one a teammate sent). Only names from .env.example;
    empty values are skipped (they never clear a stored setting), and so is a file path that doesn't exist on
    this PC (it was someone else's). Returns {"imported", "unknown", "missing_files"}."""
    values = parse(text)
    found: dict[str, str] = {}
    unknown: list[str] = []
    missing: list[str] = []
    for key, value in values.items():
        if key not in fields:
            unknown.append(key)
        elif not value.strip():
            continue
        elif fields[key].get("kind") == "path" and value.strip().lower() != "none" and not Path(value.strip()).expanduser().exists():
            missing.append(key)
        else:
            found[key] = value
    if found:
        write(found, set(fields), state_dir)
    return {"imported": sorted(found), "unknown": sorted(unknown), "missing_files": sorted(missing)}


def export_env(repo: Path = REPO_ROOT, state_dir: Path | None = None) -> list[str]:
    """Write the stored settings into the repo .env, for terminal use. Other lines are kept."""
    values = read(state_dir)
    path = env_file(repo)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = ["# Written by AI Director (Settings > Export). Keep this file private."]
    done: set[str] = set()
    out = []
    for line in lines:
        match = _LINE.match(line)
        if match and not line.lstrip().startswith("#") and match.group(1) in values:
            key = match.group(1)
            out.append(_format({key: values[key]}).rstrip("\n"))
            done.add(key)
        else:
            out.append(line)
    out += [_format({k: v}).rstrip("\n") for k, v in sorted(values.items()) if k not in done]
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    _private(path)
    return sorted(values)
