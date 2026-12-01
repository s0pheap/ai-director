"""The app's own settings (not provider keys): model, limits, how long cards wait.

    <state>/app.json

Each setting has a default and bounds; a bad or missing value falls back to the default, so a
hand-edited file can never stop the app from starting. Command-line flags override for one run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from desktop import STATE_DIR

# name: (default, kind, min, max, label, help)
FIELDS: dict[str, tuple[Any, str, float | None, float | None, str, str]] = {
    "model": ("", "text", None, None, "Claude model",
              "Alias or id for every turn (sonnet, opus, haiku…). Empty: Claude Code's default."),
    "timeout_min": (360, "number", 5, 24 * 60, "Longest turn (minutes)", "A turn running longer is stopped."),
    "stall_min": (15, "number", 1, 600, "Stall limit (minutes)", "Stopped when nothing happens for this long."),
    "stall_tool_min": (90, "number", 1, 24 * 60, "Stall limit while a tool runs (minutes)",
                       "A render can be quiet for a long time; this is its limit."),
    "person_wait_min": (10, "number", 1, 240, "Question / permission wait (minutes)",
                        "After this, the agent ends its turn with the question instead of waiting."),
    "checkpoint_wait_min": (30, "number", 1, 24 * 60, "Checkpoint wait (minutes)",
                            "How long a stage review waits for you."),
    "approvals": ("ask", "choice", None, None, "Approving commands",
                  "Auto: the agent runs commands without asking, except deleting files, changing git or "
                  "Windows, and paid steps. Full auto never asks (secrets stay blocked). "
                  "Stage reviews (checkpoints) still wait for you."),
}


def path(state_dir: Path | None = None) -> Path:
    return Path(state_dir or STATE_DIR) / "app.json"


def _clean(name: str, value: Any) -> Any:
    default, kind, low, high, *_ = FIELDS[name]
    if kind == "bool":
        return value if isinstance(value, bool) else default
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        return min(max(float(value), low), high) if low is not None else float(value)
    if kind == "choice":
        return value if value in {c["value"] for c in CHOICES.get(name, [])} else default
    if kind == "text":
        text = str(value or "").strip()
        return text if len(text) <= 100 and all(c.isalnum() or c in "-_.[]:" for c in text) else default
    return default


def load(state_dir: Path | None = None) -> dict[str, Any]:
    try:
        data = json.loads(path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {name: _clean(name, data.get(name, spec[0])) for name, spec in FIELDS.items()}


def save(changes: dict[str, Any], state_dir: Path | None = None) -> dict[str, Any]:
    from desktop.inbox import _write_atomic

    unknown = sorted(set(changes) - set(FIELDS))
    if unknown:
        raise ValueError(f"unknown settings: {', '.join(unknown)}")
    current = {**load(state_dir), **{k: _clean(k, v) for k, v in changes.items()}}
    _write_atomic(path(state_dir), current)
    return current


# Offered as a list in Settings (any other alias or model id still works when saved).
CHOICES: dict[str, list[dict[str, str]]] = {
    "model": [{"value": "", "label": "Claude Code's default"}, {"value": "sonnet", "label": "Sonnet (balanced)"},
              {"value": "opus", "label": "Opus (most capable)"}, {"value": "haiku", "label": "Haiku (fastest)"}],
    "approvals": [{"value": "ask", "label": "Ask me (default)"},
                  {"value": "auto", "label": "Auto: ask only for deleting, git, Windows changes and paid steps"},
                  {"value": "full", "label": "Full auto: never ask"}],
}


def describe() -> list[dict[str, Any]]:
    return [{"name": name, "default": d, "kind": kind, "min": lo, "max": hi, "label": label, "help": help_,
             **({"choices": CHOICES[name]} if name in CHOICES else {})}
            for name, (d, kind, lo, hi, label, help_) in FIELDS.items()]


def limits(app: dict[str, Any]):
    from desktop.runner import Limits

    return Limits(budget_usd=None, timeout_s=int(app["timeout_min"] * 60),
                  stall_s=int(app["stall_min"] * 60), stall_tool_s=int(app["stall_tool_min"] * 60))


def server_env(app: dict[str, Any]) -> dict[str, str]:
    """What the MCP server needs to know: how long cards wait."""
    return {"DESKTOP_PERSON_WAIT_S": str(int(app["person_wait_min"] * 60)),
            "DESKTOP_CHECKPOINT_WAIT_S": str(int(app["checkpoint_wait_min"] * 60))}
