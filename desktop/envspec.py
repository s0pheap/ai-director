"""The settings OpenMontage takes, read from ``.env.example`` itself.

Nothing here is a hand-kept list: add a provider to ``.env.example`` (a ``# --- Section ---``
heading, comment lines that explain it, then ``NAME=default`` or a commented ``# NAME=default``)
and the desktop Settings page shows a field for it.

    sections()  -> [{"title", "help", "fields": [{"key", "default", "help", "kind", "optional", "links"}]}]
    keys()      -> every variable name the file mentions
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from desktop import REPO_ROOT

EXAMPLE = REPO_ROOT / ".env.example"
_HEADING = re.compile(r"^#\s*-{2,}\s*(.+?)\s*-{2,}\s*$")
_ACTIVE = re.compile(r"^([A-Z][A-Z0-9_]{2,})=(.*)$")
_COMMENTED = re.compile(r"^#\s*([A-Z][A-Z0-9_]{2,})=(.*)$")
_URL = re.compile(r"https?://[^\s)>\]]+")
_SECRET = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|ACCESSKEY|SECRETKEY)$")
_PATH = re.compile(r"(CREDENTIALS|_HOME|_PATH|_DIR|_FILE)$")


def _split_value(raw: str) -> tuple[str, str]:
    """``value   # note`` -> (value, note). A # inside a value with no space before it stays."""
    match = re.search(r"\s+#\s?(.*)$", raw)
    if match:
        return raw[: match.start()].strip(), match.group(1).strip()
    return raw.strip(), ""


def _kind(key: str, default: str, help_text: str) -> str:
    if _SECRET.search(key):
        return "secret"
    if _PATH.search(key):
        return "path"
    if default.lower() in ("true", "false") or re.search(r'"true"|\btrue\b.*\bfalse\b|set to "?true', help_text, re.I):
        return "bool"
    if key.endswith("_URL") or "URL" in key:
        return "url"
    return "text"


def sections(path: Path = EXAMPLE) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    current: dict[str, Any] = {"title": "General", "help": "", "fields": []}
    notes: list[str] = []
    seen: set[str] = set()

    def flush_section():
        if current["fields"]:
            out.append(current)

    for line in lines:
        text = line.strip()
        if not text:
            notes = []
            continue
        heading = _HEADING.match(text)
        if heading:
            flush_section()
            current = {"title": heading.group(1).strip(" -"), "help": "", "fields": []}
            notes = []
            continue
        match = _ACTIVE.match(text) or _COMMENTED.match(text)
        if match:
            key = match.group(1)
            default, inline = _split_value(match.group(2))
            if key in seen:
                continue
            seen.add(key)
            help_text = " ".join([*notes, inline]).strip()
            current["fields"].append({
                "key": key, "default": default, "help": help_text, "kind": _kind(key, default, help_text),
                "optional": text.startswith("#") or "optional" in help_text.lower() or "alias" in help_text.lower(),
                "links": _URL.findall(help_text),
            })
            notes = []
            continue
        if text.startswith("#"):
            comment = text.lstrip("#").strip()
            if comment and not current["fields"] and not current["help"] and not notes and current["title"] != "General":
                current["help"] = comment
            elif comment:
                notes.append(comment)
    flush_section()
    return out


def keys(path: Path = EXAMPLE) -> set[str]:
    return {f["key"] for s in sections(path) for f in s["fields"]}


def fields(path: Path = EXAMPLE) -> dict[str, dict[str, Any]]:
    return {f["key"]: f for s in sections(path) for f in s["fields"]}
