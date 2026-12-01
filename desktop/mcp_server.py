"""OpenMontage's MCP server for Claude Code turns started by the desktop app.

    python desktop/mcp_server.py   (the runner sets DESKTOP_INBOX / DESKTOP_APPROVALS / DESKTOP_PROJECT /
                                    DESKTOP_TOOLS_CACHE, and starts it with the project's own python)

Offers, over stdio (JSON-RPC 2.0, one message per line, written by hand: no MCP library needed):

- every OpenMontage tool the registry finds **and this computer can run**, by its own name and input
  schema, from the list the app built ahead of time (desktop/toolcache.py), so ``tools/list`` is
  instant. Each call runs in its own process (``desktop/tool_call.py``). The server answers within
  ``DESKTOP_TOOL_WAIT_S`` seconds (default 100) with the result, or with ``status: running`` and a
  ``job_id`` for ``tool_job``. A call is stopped after ``DESKTOP_TOOL_MAX_S`` (default 3 h), when the
  client cancels the request, or when the client goes away.
- ``run_tool``           any registry tool by name (one not in the list)
- ``tool_catalog``       the registry menus, for preflight
- ``tool_job``           wait for or stop a long call
- ``ask_person``         a question with buttons, answered while the turn goes on
- ``checkpoint_review``  a finished stage, approved or sent back by the person
- ``approve``            Claude Code's ``--permission-prompt-tool``: an action outside the allow list
                         becomes a card unless an earlier narrow "always" covers it. Paid tools are
                         not on the allow list, so each reaches the person (or an "always" for it).

Person-facing tools write ``requests/<id>.json`` into the inbox and wait for ``answers/<id>.json``
(desktop/inbox.py) for at most ``DESKTOP_PERSON_WAIT_S`` seconds (default 600; checkpoints
``DESKTOP_CHECKPOINT_WAIT_S``, default 1800). Nobody answered: the agent is told to end its turn
with the question instead of hanging.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[1]
SERVER_INFO = {"name": "openmontage", "version": "0.3.0"}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_WAIT_S = 100.0
MAX_WAIT_S = 240.0
DEFAULT_PERSON_WAIT_S = 600.0
DEFAULT_CHECKPOINT_WAIT_S = 1800.0
DEFAULT_TOOL_MAX_S = 3 * 3600.0
KEEP_FINISHED_S = 3600.0
MAX_TEXT = 60_000
LOG_TAIL = 2500
CATALOG_VIEWS = ("summary", "providers", "capabilities", "support", "tool")
INSTRUCTIONS = (
    "OpenMontage's tools are offered directly as mcp__openmontage__<tool name>: call those instead of "
    "running `python -c` with the registry, and mcp__openmontage__tool_catalog for the preflight. A call "
    "still working after about 100 seconds answers `status: running` with a job_id: wait with tool_job "
    "and never start the same call again. Paid tools ask the person first. Use ask_person for every "
    "question and checkpoint_review at every human-approval checkpoint."
)

JOB_TOOL = {
    "name": "tool_job",
    "description": "Wait for a tool call that answered `status: running`, or stop it.",
    "inputSchema": {"type": "object", "required": ["job_id"], "properties": {
        "job_id": {"type": "string"},
        "wait_seconds": {"type": "number", "minimum": 0, "maximum": MAX_WAIT_S},
        "cancel": {"type": "boolean"}}},
}
CATALOG_TOOL = {
    "name": "tool_catalog",
    "description": "The registry menus: summary, providers, capabilities, support, or tool (with `tool`).",
    "inputSchema": {"type": "object", "required": ["view"], "properties": {
        "view": {"type": "string", "enum": list(CATALOG_VIEWS)}, "tool": {"type": "string"}}},
}
RUN_TOOL = {
    "name": "run_tool",
    "description": ("Run any OpenMontage tool by name with its inputs (tool_catalog lists names and "
                    "schemas). Use the tool's own mcp__openmontage__<name> when it is listed."),
    "inputSchema": {"type": "object", "required": ["tool", "inputs"], "properties": {
        "tool": {"type": "string"}, "inputs": {"type": "object"}}},
}
ASK_TOOL = {
    "name": "ask_person",
    "description": ("Ask the person one question and wait: your options become buttons, and they may "
                    "type their own answer. If nobody answers in time you are told so: then end your turn "
                    "with the question in your reply."),
    "inputSchema": {"type": "object", "required": ["question", "options"], "properties": {
        "question": {"type": "string"},
        "options": {"type": "array", "minItems": 2, "maxItems": 4, "items": {
            "type": "object", "required": ["label"],
            "properties": {"label": {"type": "string"}, "description": {"type": "string"}}}},
        "context": {"type": "string"}}},
}
CHECKPOINT_TOOL = {
    "name": "checkpoint_review",
    "description": ("Present a finished pipeline stage for approval (every stage with "
                    "human_approval_default: true, and before any paid batch). Returns approved, "
                    "approved_with_changes or changes_requested with notes."),
    "inputSchema": {"type": "object", "required": ["stage", "summary"], "properties": {
        "stage": {"type": "string"}, "summary": {"type": "string"},
        "artifacts": {"type": "array", "items": {"type": "string"}},
        "cost_estimate_usd": {"type": "number"},
        "decisions": {"type": "array", "items": {"type": "string"}}}},
}
APPROVE_TOOL = {
    "name": "approve",
    "description": "Claude Code calls this when an action needs permission. Do not call it yourself.",
    "inputSchema": {"type": "object", "properties": {
        "tool_name": {"type": "string"}, "input": {"type": "object"}, "tool_use_id": {"type": "string"}}},
}
RESERVED = {t["name"] for t in (JOB_TOOL, CATALOG_TOOL, RUN_TOOL, ASK_TOOL, CHECKPOINT_TOOL, APPROVE_TOOL)}


def env_seconds(name: str, default: float) -> float:
    """A number of seconds from the environment; a blank or bad value means the default."""
    try:
        value = float(str(os.environ.get(name, "")).strip())
    except ValueError:
        return default
    return value if value > 0 else default


def child_command(name: str, inputs_path: Path, result_path: Path) -> list[str]:
    return [sys.executable, str(REPO / "desktop" / "tool_call.py"), name, str(inputs_path), str(result_path)]


def _popen_group() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {"start_new_session": True}


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()


class _Either:
    """is_set() when any of the given events is set (None entries are ignored)."""

    def __init__(self, *events):
        self.events = [e for e in events if e is not None]

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


class Call:
    def __init__(self, tool: str, work: Path):
        self.id = uuid.uuid4().hex[:12]
        self.tool = tool
        self.work = work
        self.started = time.monotonic()
        self.finished: float | None = None
        self.done = threading.Event()
        self.result: dict[str, Any] = {}
        self.proc: subprocess.Popen | None = None
        self.cancelled = False
        self.lock = threading.Lock()

    def elapsed(self) -> float:
        return round(time.monotonic() - self.started, 1)

    def cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            proc = self.proc
        if proc is not None:
            _kill_tree(proc)


class Server:
    def __init__(self, *, out=None, inbox=None, approvals=None, project: str = "",
                 command: Callable[[str, Path, Path], list[str]] = child_command, registry=None,
                 wait_s: float | None = None, person_wait_s: float | None = None,
                 checkpoint_wait_s: float | None = None, tool_max_s: float | None = None,
                 tools_cache: Path | None = None, approval_mode: Callable[[], str] | None = None):
        self.out = out
        self.inbox = inbox
        self.approvals = approvals
        self.project = project
        self.command = command
        self.tools_cache = tools_cache
        self.approval_mode = approval_mode or (lambda: "ask")  # read on every request: a switch applies at once
        self._registry = registry
        self._registry_lock = threading.Lock()
        self.wait_s = wait_s if wait_s is not None else env_seconds("DESKTOP_TOOL_WAIT_S", DEFAULT_WAIT_S)
        self.person_wait_s = person_wait_s if person_wait_s is not None else env_seconds(
            "DESKTOP_PERSON_WAIT_S", DEFAULT_PERSON_WAIT_S)
        self.checkpoint_wait_s = checkpoint_wait_s if checkpoint_wait_s is not None else env_seconds(
            "DESKTOP_CHECKPOINT_WAIT_S", DEFAULT_CHECKPOINT_WAIT_S)
        self.tool_max_s = tool_max_s if tool_max_s is not None else env_seconds("DESKTOP_TOOL_MAX_S", DEFAULT_TOOL_MAX_S)
        self._write_lock = threading.Lock()
        self._calls: dict[str, Call] = {}
        self._calls_lock = threading.Lock()
        self._requests: dict[Any, threading.Event] = {}  # JSON-RPC id -> "the client cancelled it"
        self._work = Path(tempfile.mkdtemp(prefix="om-desktop-tools-"))
        self._closed = threading.Event()

    # -- registry / cache ---------------------------------------------------------
    def registry(self):
        with self._registry_lock:  # one discovery, never two threads importing 180 modules at once
            if self._registry is None:
                if str(REPO) not in sys.path:
                    sys.path.insert(0, str(REPO))
                from tools.tool_registry import registry

                registry.discover()
                self._registry = registry
            return self._registry

    def _cache(self) -> dict[str, Any]:
        from desktop import toolcache

        return toolcache.load(self.tools_cache) or {}

    def tools(self) -> list[dict[str, Any]]:
        """Instant: the app's prebuilt list. Never probes tool status here; that takes tens of seconds
        and Claude Code would treat the server as not connected yet."""
        listed = []
        for t in self._cache().get("tools") or []:
            if not isinstance(t, dict) or not t.get("name") or t["name"] in RESERVED:
                continue
            description = t.get("description") or t["name"]
            if t.get("paid"):
                description = "[paid provider: asks the person first] " + description
            listed.append({"name": t["name"], "description": description,
                           "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}}})
        person = [ASK_TOOL, CHECKPOINT_TOOL, APPROVE_TOOL] if self.inbox is not None else []
        return [*listed, RUN_TOOL, JOB_TOOL, CATALOG_TOOL, *person]

    def tool_meta(self, name: str) -> dict[str, Any] | None:
        return next((t for t in self._cache().get("tools") or [] if t.get("name") == name), None)

    @staticmethod
    def content(payload: Any, is_error: bool = False) -> dict[str, Any]:
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str, indent=1)
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + f"\n... cut: the result is {len(text)} characters long"
        return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}

    # -- the person -----------------------------------------------------------------
    def put_to_person(self, kind: str, payload: dict[str, Any], wait_s: float,
                      cancelled: threading.Event | None = None) -> dict[str, Any] | None:
        if self.inbox is None:
            raise ValueError("this turn has no way to reach the person")
        request_id = self.inbox.post(kind, {"project": self.project, "wait_seconds": wait_s, **payload})
        return self.inbox.wait(request_id, timeout=wait_s, stop=_Either(self._closed, cancelled))

    def _mode(self) -> str:
        try:
            return str(self.approval_mode())
        except Exception:  # noqa: BLE001 - unreadable settings: ask, never allow by mistake
            return "ask"

    def _paid_extra(self, tool_name: str, tool_input: dict[str, Any], quote: bool = True) -> dict[str, Any]:
        from desktop.approvals import MCP_PREFIX

        if not tool_name.startswith(MCP_PREFIX):
            return {}
        via_run = tool_name == MCP_PREFIX + "run_tool"
        name = str(tool_input.get("tool") or "") if via_run else tool_name[len(MCP_PREFIX):]
        inputs = tool_input.get("inputs") if via_run else tool_input
        meta = self.tool_meta(name)
        paid = bool(meta.get("paid")) if meta else True  # not in the list (run_tool): treat as paid
        extra: dict[str, Any] = {"paid": paid}
        if paid and quote:
            try:
                tool = self.registry().get(name)
                if tool is not None:
                    extra["cost_estimate_usd"] = round(float(tool.estimate_cost(inputs or {})), 4)
            except Exception as exc:  # noqa: BLE001 - PriceQuoteRequired and friends
                extra["cost_note"] = (str(exc) or "the price is known only after the call")[:200]
        return extra

    def approve(self, args: dict[str, Any], cancelled: threading.Event | None = None) -> dict[str, Any]:
        from desktop.approvals import auto_allows, describe, everyday, risk

        tool = str(args.get("tool_name") or "")
        tool_input = args.get("input") if isinstance(args.get("input"), dict) else {}
        request = {"tool_name": tool, "input": tool_input}
        if risk(request) == "secret":
            verdict = {"behavior": "deny", "message": (
                "API-key files (.env), Claude's settings and the desktop app's own files are off limits. "
                "Tools read the keys themselves: call the OpenMontage tool instead.")}
        elif everyday(request) or (self.approvals is not None and self.approvals.allowed_already(request)):
            verdict = {"behavior": "allow", "updatedInput": tool_input}
        elif (mode := self._mode()) != "ask" and auto_allows(
                request, mode, bool(self._paid_extra(tool, tool_input, quote=False).get("paid"))):
            verdict = {"behavior": "allow", "updatedInput": tool_input}
        else:
            card = describe(request, self._paid_extra(tool, tool_input))
            reply = self.put_to_person("permission", {**request, "card": card}, self.person_wait_s, cancelled)
            if reply is None or reply.get("timeout") or reply.get("cancelled"):
                minutes = max(1, round(self.person_wait_s / 60))
                verdict = {"behavior": "deny", "message": (
                    "The run was stopped." if reply and reply.get("cancelled") else
                    f"Nobody answered the permission request within {minutes} minutes. Do not retry it now: "
                    "do the step another way, or end your turn and say what you need allowed.")}
            elif reply.get("decision") in ("allow", "always"):
                if reply["decision"] == "always" and self.approvals is not None:
                    self.approvals.remember(request)
                verdict = {"behavior": "allow", "updatedInput": tool_input}
            else:
                note = str(reply.get("notes") or "").strip()[:500]
                verdict = {"behavior": "deny", "message": "The person did not allow this."
                           + (f" They wrote: {note}" if note else " Do the step another way, or ask them.")}
        return self.content(json.dumps(verdict, ensure_ascii=False))

    def ask_person(self, args: dict[str, Any], cancelled: threading.Event | None = None) -> dict[str, Any]:
        question = str(args.get("question") or "").strip()
        raw = [{"label": o} if isinstance(o, str) else o for o in (args.get("options") or [])]
        options = [{"label": str(o["label"]).strip()[:80], "description": str(o.get("description") or "").strip()[:300]}
                   for o in raw if isinstance(o, dict) and str(o.get("label") or "").strip()]
        if not question or len(options) < 2:
            raise ValueError("ask_person needs a question and at least two options with a label")
        reply = self.put_to_person("question", {"question": question[:1000], "options": options[:4],
                                                "context": str(args.get("context") or "")[:1000]},
                                   self.person_wait_s, cancelled)
        if reply is None or reply.get("timeout"):
            return self.content({"answered": False, "note": (
                "Nobody answered in time. End your turn with this question in your reply, "
                "so they can answer when they are back.")})
        if reply.get("cancelled"):
            return self.content({"answered": False, "note": "The run was stopped. Stop now."})
        return self.content({"answered": True, "answer": str(reply.get("text") or "")})

    def checkpoint_review(self, args: dict[str, Any], cancelled: threading.Event | None = None) -> dict[str, Any]:
        cost = args.get("cost_estimate_usd")
        reply = self.put_to_person("checkpoint", {
            "stage": str(args.get("stage") or "")[:200], "summary": str(args.get("summary") or "")[:6000],
            "artifacts": [str(a)[:500] for a in (args.get("artifacts") or [])][:30],
            "cost_estimate_usd": cost if isinstance(cost, (int, float)) else None,
            "decisions": [str(d)[:500] for d in (args.get("decisions") or [])][:20],
        }, self.checkpoint_wait_s, cancelled)
        if reply is None or reply.get("timeout"):
            return self.content({"status": "no_answer", "note": (
                "Nobody reviewed the stage in time. Do not start the next stage: end your turn with the "
                "summary and ask for approval; the person will answer in the chat.")})
        if reply.get("cancelled"):
            return self.content({"status": "stopped", "note": "The run was stopped. Do not continue."})
        return self.content({"status": reply.get("status", "changes_requested"),
                             "notes": str(reply.get("notes") or "").strip()})

    def catalog(self, args: dict[str, Any]) -> Any:
        view = args.get("view")
        if view in ("summary", "providers", "capabilities", "support"):
            cached = (self._cache().get("catalog") or {}).get(view)
            if cached is not None:
                return cached
            reg = self.registry()
            return {"summary": getattr(reg, "provider_menu_summary", reg.provider_menu),
                    "providers": reg.provider_menu, "capabilities": reg.capability_catalog,
                    "support": reg.support_envelope}[view]()
        if view == "tool":
            tool = self.registry().get(str(args.get("tool") or ""))
            if tool is None:
                raise ValueError(f"no tool is called {args.get('tool')!r}")
            return tool.get_info()
        raise ValueError(f"view must be one of {', '.join(CATALOG_VIEWS)}")

    # -- tool calls ---------------------------------------------------------------------
    def start(self, name: str, inputs: dict[str, Any]) -> Call:
        self._prune()
        call = Call(name, self._work)
        with self._calls_lock:
            self._calls[call.id] = call
        threading.Thread(target=self._run, args=(call, inputs), daemon=True).start()
        return call

    def _run(self, call: Call, inputs: dict[str, Any]) -> None:
        inputs_path = call.work / f"{call.id}.inputs.json"
        result_path = call.work / f"{call.id}.result.json"
        log_path = call.work / f"{call.id}.log"
        code = None
        try:
            inputs_path.write_text(json.dumps(inputs, ensure_ascii=False), encoding="utf-8")
            with open(log_path, "wb") as log:
                with call.lock:
                    if call.cancelled or self._closed.is_set():  # stopped before it started: never start it
                        call.result = {"success": False, "error": "stopped before it started"}
                    else:
                        call.proc = subprocess.Popen(self.command(call.tool, inputs_path, result_path),
                                                     cwd=str(REPO), stdin=subprocess.DEVNULL, stdout=log,
                                                     stderr=subprocess.STDOUT, **_popen_group())
                if call.proc is not None:
                    try:
                        code = call.proc.wait(timeout=self.tool_max_s)
                    except subprocess.TimeoutExpired:
                        call.cancel()
                        code = call.proc.wait()
                        call.result = {"success": False,
                                       "error": f"{call.tool} was stopped after {round(self.tool_max_s / 60)} minutes"}
            if not call.result:
                if result_path.is_file():
                    call.result = json.loads(result_path.read_text(encoding="utf-8"))
                elif call.cancelled:
                    call.result = {"success": False, "error": "stopped"}
                else:
                    call.result = {"success": False, "error": f"{call.tool} ended without a result (exit {code})"}
            if not call.result.get("success") and not call.cancelled and log_path.is_file():
                tail = log_path.read_text(encoding="utf-8", errors="replace").strip()[-LOG_TAIL:]
                if tail:
                    call.result["output"] = tail
        except Exception as exc:  # noqa: BLE001
            call.result = {"success": False, "error": f"{type(exc).__name__}: {exc}"}
        finally:
            call.result.setdefault("duration_seconds", call.elapsed())
            call.finished = time.monotonic()
            call.done.set()
            for path in (inputs_path, result_path, log_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _prune(self) -> None:
        now = time.monotonic()
        with self._calls_lock:
            for key in [k for k, c in self._calls.items() if c.finished and now - c.finished > KEEP_FINISHED_S]:
                del self._calls[key]

    def answer(self, call: Call, wait: float, cancelled: threading.Event | None = None) -> dict[str, Any]:
        stop = _Either(call.done, cancelled)
        end = time.monotonic() + max(0.0, wait)
        while not stop.is_set() and time.monotonic() < end:
            call.done.wait(0.1)
        if cancelled is not None and cancelled.is_set() and not call.done.is_set():
            call.cancel()  # the client gave up on this request: don't leave a paid call running
            call.done.wait(10)
        if call.done.is_set():
            return self.content(call.result, is_error=not call.result.get("success"))
        return self.content({"status": "running", "job_id": call.id, "tool": call.tool,
                             "elapsed_seconds": call.elapsed(),
                             "next": "Call tool_job with this job_id to wait. Do not start the same call again."})

    def job(self, args: dict[str, Any], cancelled: threading.Event | None = None) -> dict[str, Any]:
        with self._calls_lock:
            call = self._calls.get(str(args.get("job_id") or ""))
        if call is None:
            raise ValueError(f"no call has the job_id {args.get('job_id')!r} in this session")
        if args.get("cancel"):
            if call.done.is_set():
                return self.content({"status": "already_finished", "job_id": call.id, "result": call.result},
                                    is_error=not call.result.get("success"))
            call.cancel()
            call.done.wait(10)
            return self.content({"status": "stopped", "job_id": call.id, "tool": call.tool})
        wait = args.get("wait_seconds")
        wait = self.wait_s if not isinstance(wait, (int, float)) else min(max(float(wait), 0.0), MAX_WAIT_S)
        return self.answer(call, wait)  # a cancelled wait just ends the wait; the job carries on

    def call_tool(self, params: dict[str, Any], cancelled: threading.Event | None = None) -> dict[str, Any]:
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        special = {"tool_job": self.job, "approve": self.approve, "ask_person": self.ask_person,
                   "checkpoint_review": self.checkpoint_review}
        if name in special:
            return special[name](args, cancelled)
        if name == "tool_catalog":
            return self.content(self.catalog(args))
        if name == "run_tool":
            name, args = args.get("tool"), args.get("inputs") or {}
            if not isinstance(args, dict):
                raise ValueError("inputs must be an object")
        if self.tool_meta(str(name)) is None and self.registry().get(str(name)) is None:
            raise ValueError(f"no tool is called {name!r}; tool_catalog lists them")
        return self.answer(self.start(str(name), args), self.wait_s, cancelled)

    # -- protocol -------------------------------------------------------------------------
    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        if method == "notifications/cancelled":
            event = self._requests.get((message.get("params") or {}).get("requestId"))
            if event is not None:
                event.set()
            return None
        if "id" not in message or not isinstance(method, str):
            return None  # a notification, or a response to something we never sent
        msg_id = message["id"]
        try:
            if method == "initialize":
                asked = (message.get("params") or {}).get("protocolVersion")
                result = {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                          "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.tools()}
            elif method == "tools/call":
                cancelled = self._requests.setdefault(msg_id, threading.Event())
                try:
                    result = self.call_tool(message.get("params") or {}, cancelled)
                except ValueError as exc:
                    result = self.content({"success": False, "error": str(exc)}, is_error=True)
                finally:
                    self._requests.pop(msg_id, None)
            else:
                return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"method not found: {method}"}}
        except Exception as exc:  # noqa: BLE001
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def send(self, reply: dict[str, Any]) -> None:
        data = (json.dumps(reply, ensure_ascii=False, default=str) + "\n").encode("utf-8")
        with self._write_lock:
            self.out.write(data)
            self.out.flush()

    def _serve_one(self, message: dict[str, Any]) -> None:
        reply = self.handle(message)
        if reply is not None:
            try:
                self.send(reply)
            except (OSError, ValueError):
                pass  # the client has gone

    def serve(self, stdin) -> None:
        """Each tools/call is answered on its own thread, so a waiting call never blocks a ping."""
        try:
            for raw in iter(stdin.readline, b""):
                line = raw.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line.decode("utf-8"))
                except ValueError:
                    self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                    continue
                if isinstance(message, list):
                    self.send({"jsonrpc": "2.0", "id": None,
                               "error": {"code": -32600, "message": "batches are not supported"}})
                    continue
                if not isinstance(message, dict):
                    continue
                if message.get("method") == "tools/call" and "id" in message:
                    self._requests.setdefault(message["id"], threading.Event())  # before a cancel can arrive
                    threading.Thread(target=self._serve_one, args=(message,), daemon=True).start()
                else:
                    self._serve_one(message)
        finally:
            self.close()

    def close(self) -> None:
        """The client has gone: stop whatever is still running, so no render is left behind."""
        self._closed.set()
        for event in list(self._requests.values()):
            event.set()
        with self._calls_lock:
            calls = list(self._calls.values())
        for call in calls:
            if not call.done.is_set():
                call.cancel()
        for call in calls:
            call.done.wait(5)
        shutil.rmtree(self._work, ignore_errors=True)


def private_pipes():
    """Keep the client's two pipes for the protocol alone.

    Take copies of stdin/stdout for MCP, then point fd 0 at nothing and fd 1 at stderr. Nothing a tool
    module prints, and no program one starts, can write into the protocol or touch the pipe it is read
    from. On Windows the second part matters: a program started while another thread waits in a read
    of the same pipe hangs until that read ends.
    """
    stdin = os.fdopen(os.dup(0), "rb")
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdin = open(os.devnull, encoding="utf-8")  # noqa: SIM115
    sys.stdout = sys.stderr
    return stdin, out


def main() -> int:
    here = str(Path(__file__).resolve().parent)  # run as a script: desktop/ first on sys.path; the repo goes there
    sys.path[:] = [p for p in sys.path if not p or os.path.abspath(p) != here]
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    os.chdir(REPO)
    from desktop import appsettings, secrets
    from desktop.approvals import Approvals
    from desktop.inbox import Inbox

    secrets.apply()  # this server's own process; Claude Code (its parent) never had them
    stdin, out = private_pipes()
    inbox_dir = os.environ.get("DESKTOP_INBOX")
    approvals_path = os.environ.get("DESKTOP_APPROVALS")
    cache = os.environ.get("DESKTOP_TOOLS_CACHE")
    home = os.environ.get("OPENMONTAGE_DESKTOP_HOME")
    Server(out=out, inbox=Inbox(Path(inbox_dir)) if inbox_dir else None,
           approvals=Approvals(Path(approvals_path)) if approvals_path else None,
           project=os.environ.get("DESKTOP_PROJECT", ""),
           tools_cache=Path(cache) if cache else None,
           approval_mode=lambda: appsettings.load(Path(home))["approvals"] if home else "ask").serve(stdin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
