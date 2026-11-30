"""File-based request/answer inbox shared by the MCP server and the desktop UI.

The MCP server (a child of ``claude``) writes ``requests/<id>.json`` and waits for
``answers/<id>.json``; the UI lists open requests and writes answers.

- Ids are hex only (``_ID``), so an id can never be a path.
- The **first** answer wins. It is created exclusively (``os.link``), so the UI and the server's
  timeout can't both answer: a late click gets "already answered", never a silent drop.
- A timeout is an answer too (``{"timeout": true}``), written by the server.
- The inbox belongs to one turn at a time: the worker clears it when a turn starts and ends,
  so a card left over from a crash never comes back.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

_ID = re.compile(r"^[0-9a-f]{6,32}$")


def valid_id(request_id: str) -> bool:
    return bool(_ID.match(str(request_id or "")))


def _tmp(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")


def _write_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp(path)
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _create_exclusive(path: Path, data: dict[str, Any]) -> bool:
    """Write ``path`` only if it does not exist yet, atomically. False when it already did."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp(path)
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            os.link(tmp, path)  # atomic and exclusive: fails when the answer is already there
            return True
        except FileExistsError:
            return False
        except OSError:  # a file system without hard links
            if path.exists():
                return False
            os.replace(tmp, path)
            return True
    finally:
        tmp.unlink(missing_ok=True)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Inbox:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.requests = self.root / "requests"
        self.answers = self.root / "answers"

    # -- server side (MCP) ------------------------------------------------
    def post(self, kind: str, payload: dict[str, Any]) -> str:
        request_id = uuid.uuid4().hex[:16]
        _write_atomic(self.requests / f"{request_id}.json",
                      {**payload, "id": request_id, "kind": kind, "created": time.time()})
        return request_id

    def wait(self, request_id: str, timeout: float | None = None, poll: float = 0.25,
             stop=None) -> dict[str, Any] | None:
        """The answer; None when ``timeout`` passes or ``stop`` (a threading.Event) is set.

        On None the request is closed with a ``timeout`` answer, unless an answer got there first,
        in which case that answer is returned after all."""
        deadline = None if timeout is None else time.time() + timeout
        path = self.answers / f"{request_id}.json"
        while True:
            answer = _read(path)
            if answer is not None:
                return answer
            if (deadline is not None and time.time() >= deadline) or (stop is not None and stop.is_set()):
                break
            time.sleep(poll)
        if _create_exclusive(path, {"id": request_id, "timeout": True, "answered": time.time()}):
            return None
        return _read(path)  # answered in the last moment: that answer counts

    # -- UI side ----------------------------------------------------------
    def get(self, request_id: str) -> dict[str, Any] | None:
        return _read(self.requests / f"{request_id}.json") if valid_id(request_id) else None

    def pending(self) -> list[dict[str, Any]]:
        if not self.requests.is_dir():
            return []
        items = []
        for path in self.requests.glob("*.json"):
            if not valid_id(path.stem) or (self.answers / path.name).exists():
                continue
            data = _read(path)
            if data:
                items.append(data)
        return sorted(items, key=lambda r: (r.get("created") or 0, r.get("id", "")))

    def answer(self, request_id: str, answer: dict[str, Any]) -> bool:
        """False when there is no open request by that id (answered, timed out, or never asked)."""
        if not valid_id(request_id) or not (self.requests / f"{request_id}.json").is_file():
            return False
        return _create_exclusive(self.answers / f"{request_id}.json",
                                 {**answer, "id": request_id, "answered": time.time()})

    def cancel_all(self, message: str = "The run was stopped.") -> None:
        for item in self.pending():
            self.answer(item["id"], {"cancelled": True, "message": message})

    def clear(self) -> None:
        """A turn has started or ended: whatever it asked goes with it."""
        shutil.rmtree(self.root, ignore_errors=True)
