"""Run the user's own Claude Code headlessly: one project session, one worker, one turn at a time.

Each turn is ``claude -p ... -- <prompt>`` in the repo root, so ``CLAUDE.md`` -> ``AGENT_GUIDE.md`` load
exactly as in a terminal. Its ``stream-json`` output becomes ``events.jsonl`` for the UI.

Kept on purpose (Anthropic's terms for apps that run Claude Code): the binary is unmodified, the
person signs in through Claude Code itself (``claude auth login``), the app never reads credentials,
and permissions are never bypassed. Normal work is allowed by a generated ``--settings`` file;
anything else reaches the person through ``mcp__openmontage__approve`` (``--permission-mode default``).

The worker runs one turn at a time (renders are heavy), and only one app may run a state folder
(``worker.lock``). A turn runs in a Windows Job Object (desktop/proc.py) so stopping it ends
everything it started. It is stopped when it runs longer than ``timeout_s``, prints nothing for
``stall_s`` (``stall_tool_s`` while a tool call is open: a render), or Claude Code's own
``--max-budget-usd`` (per turn) ends it.

Claude Code never gets the provider keys: the app does not load ``.env`` (the tool list is built in
a child process) and strips them, and any ``ANTHROPIC_*`` setting, from the turn's environment, so a
turn always runs on the person's own sign-in.

Things that went wrong before are put right on the next start: a turn left "running" by a crash is
marked interrupted, and the cards it left behind are cleared. A conversation Claude Code no longer
has (old transcripts are cleaned up) is replaced by a fresh one, once, automatically.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from desktop import MCP_SERVER_NAME, REPO_ROOT, STATE_DIR, proc, toolcache
from desktop.approvals import Approvals, write_settings
from desktop.inbox import Inbox, _write_atomic

PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
DISALLOWED_TOOLS = ["AskUserQuestion"]
APPROVE_TOOL = f"mcp__{MCP_SERVER_NAME}__approve"
SIGNED_OUT = "Claude Code is signed out. Open a terminal and run `claude auth login`."
_SIGNED_OUT_MARKERS = ("Invalid API key", "Please run /login", "not logged in", "OAuth token has expired")
_LOST_SESSION = ("No conversation found", "is already in use", "requires a valid session ID")
_LIMITED = re.compile(r"usage limit|limit reached|rate limit|credit balance is too low|resets? (?:at|in)|"
                      r"hour limit|weekly limit", re.I)
_STRIP_ENV = re.compile(r"^(ANTHROPIC_|CLAUDECODE$|CLAUDE_CODE_ENTRYPOINT$|CLAUDE_CODE_SSE_PORT$|"
                        r"CLAUDE_CODE_USE_|AWS_BEARER_TOKEN_BEDROCK$)|(_KEY|_TOKEN|_SECRET|_PASSWORD)$", re.I)
_KEEP_ENV = frozenset(("CLAUDE_CODE_OAUTH_TOKEN",))  # how a person may sign Claude Code in
MAX_READ_LINE = 8 * 1024 * 1024
MAX_EVENT_TEXT = 4000
MAX_EVENT_LINE = 64 * 1024
MAX_EVENTS_BYTES = 50 * 1024 * 1024
OPEN_STATUSES = ("queued", "preparing", "running")
_NOTHING = object()

APPEND_PROMPT = """You are running inside AI Director, the OpenMontage desktop app: a local app that drives this repository for one person.
- The project id is "{project}". Keep this production's files under projects/{project}/.
- The person cannot see a terminal. Ask every question with mcp__openmontage__ask_person (2-4 options, your recommendation first), never with AskUserQuestion. If it says nobody answered, end your turn with the question.
- At every checkpoint where the pipeline manifest requires human approval, and before any paid batch, call mcp__openmontage__checkpoint_review with a short summary, the artifact paths, any cost estimate and the provider/model decisions, and follow its answer.
- OpenMontage tools are offered directly as mcp__openmontage__<tool name>; prefer them over `python -c` with the registry. A call that answers `status: running` is still working: wait with mcp__openmontage__tool_job. Paid tools ask the person before they run.
- API keys are configured in the app; never read, print or ask for them. Tools read them themselves.
- Narration and voice-over: when mcp__openmontage__voxcpm_tts is in your tools, it is the team's own VoxCPM2 voice (free, on the lab network): use it for every narration line, including Lemo-Opuscar films (write <id>.wav and dur.json into the voices folder yourself instead of Opuscar's Kokoro `tts`), and pass preferred_provider "voxcpm" to tts_selector. Start with its `health` operation; if the server does not answer, say so and ask before using another voice. Another provider only when the person asks for it. It is tuned for Khmer: for another language, make one short test line first and say how it sounds.
- An action outside the allow list is shown to the person to allow or refuse. A refusal is their decision: do not rephrase the command to get around it.
- Shell commands: start each one with the program (python, ffmpeg, ffprobe, node...) and write paths out instead of building a script inside the command; put longer logic in a .py file under projects/{project}/scripts/. PYTHONPATH already points at the repo. Everyday commands built like that run without asking the person; loops, script blocks and `$(...)` always ask.
- This PC must stay usable while you work: everything you run shares a memory and CPU limit. If a render or ffmpeg step fails for lack of memory (out of memory, a browser or target crashed, killed), do not just retry: render again lighter (video_compose remotion_concurrency 1-2, fewer ffmpeg threads with -threads 2, one heavy job at a time) and say so in one line.
- Keep chat replies short: what you did, what is next. Details belong in the project artifacts.
- This app shows the production board itself: skip `python -m backlot open` (it is blocked here).
"""
FRESH_NOTE = ("(Note from the app: the earlier conversation for this project could not be resumed, so this "
              "is a fresh one. Catch up from the files under projects/{project}/ before you continue.)\n\n")


@dataclass
class Limits:
    budget_usd: float | None = None     # Claude Code's own --max-budget-usd, per turn (None: no cap)
    timeout_s: int = 6 * 3600
    stall_s: int = 15 * 60             # no output at all
    stall_tool_s: int = 90 * 60        # no output while a tool call is open (a render)
    stop_grace_s: float = 10.0


# --------------------------------------------------------------------------- finding things
def find_claude() -> list[str] | None:
    """The command that starts Claude Code, as a list. Never a .cmd / .bat: cmd.exe would cut every
    argument at its first line break (the appended prompt has many) and read the prompt as shell
    syntax. An npm install is started as ``node cli.js`` instead."""
    found = shutil.which("claude")
    candidates = [found] if found else []
    candidates += [str(Path.home() / ".local" / "bin" / n) for n in ("claude.exe", "claude")]
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        if Path(candidate).suffix.lower() in (".cmd", ".bat", ".ps1"):
            cli = Path(candidate).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
            node = shutil.which("node")
            if cli.is_file() and node:
                return [node, str(cli)]
            continue
        return [candidate]
    return None


def project_python() -> str:
    """The repo's own interpreter (its packages are what the tools need), else this one."""
    venv = REPO_ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv) if venv.is_file() else sys.executable


def env_example_keys(path: Path = REPO_ROOT / ".env.example") -> set[str]:
    """Every variable named in .env.example (set or commented out): the provider settings."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return set()
    return set(re.findall(r"^\s*#?\s*([A-Z][A-Z0-9_]{2,})\s*=", text, re.M))


def _registry_path() -> list[str]:
    """PATH as Windows has it now (programs installed since the app started are found)."""
    if os.name != "nt":
        return []
    import winreg

    out = []
    for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, r"Environment")):
        with suppress(OSError), winreg.OpenKey(hive, key) as handle:
            value, _ = winreg.QueryValueEx(handle, "Path")
            out += [os.path.expandvars(p) for p in str(value).split(";") if p.strip()]
    return out


def clean_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a turn: no provider keys, no Anthropic overrides, no nested-session markers."""
    env = dict(os.environ if base is None else base)
    secret = env_example_keys()
    for key in list(env):
        if key not in _KEEP_ENV and (key in secret or _STRIP_ENV.search(key)):
            env.pop(key)
    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    parts: list[str] = []
    venv = REPO_ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    if venv.is_dir():  # the project's own python first, so a plain `python` has its packages
        parts.append(str(venv))
        env["VIRTUAL_ENV"] = str(venv.parent)
    parts += env.get(path_key, "").split(os.pathsep) + _registry_path() + [str(Path.home() / ".local" / "bin")]
    seen: set[str] = set()
    env[path_key] = os.pathsep.join(p for p in parts if p and not (p.lower() in seen or seen.add(p.lower())))
    return env


_auth_cache: tuple[float, dict[str, Any]] | None = None


def auth_status(claude: list[str] | None = None, max_age_s: float = 30.0) -> dict[str, Any]:
    """Ask Claude Code itself whether it is signed in. Never touches credential files.

    ``loggedIn`` is True, False, or None (could not tell: slow start, changed output). Only a clear
    False blocks sending; a turn that then fails for sign-in says so itself."""
    global _auth_cache
    if _auth_cache and time.monotonic() - _auth_cache[0] < max_age_s:
        return _auth_cache[1]
    claude = claude or find_claude()
    if not claude:
        status = {"installed": False, "loggedIn": False,
                  "message": "Claude Code is not installed. See https://claude.com/claude-code"}
    else:
        try:
            done = subprocess.run([*claude, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=30, env=clean_env(),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(done.stdout or "")
            logged_in = bool(data.get("loggedIn"))
            status = {"installed": True, "loggedIn": logged_in, "authMethod": data.get("authMethod"),
                      "message": None if logged_in else SIGNED_OUT}
        except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
            status = {"installed": True, "loggedIn": None, "message": "Could not check the Claude Code sign-in."}
    _auth_cache = (time.monotonic(), status)
    return status


# --------------------------------------------------------------------------- stream events
def _cut(value: Any, limit: int = MAX_EVENT_TEXT) -> Any:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return value
    return text[:limit] + f"... (cut, {len(text)} characters)"


def normalize(event: dict[str, Any]) -> list[dict[str, Any]]:
    """One stream-json event as zero or more UI events."""
    kind = event.get("type")
    sub = {"sub": True} if event.get("parent_tool_use_id") else {}  # a subagent's work, not the main reply
    out: list[dict[str, Any]] = []
    if kind == "system" and event.get("subtype") == "init":
        servers = {s.get("name"): s.get("status") for s in event.get("mcp_servers") or []}
        out.append({"kind": "session", "session_id": event.get("session_id"), "model": event.get("model"),
                    "mcp": servers, "tools": len(event.get("tools") or []), "api_key_source": event.get("apiKeySource")})
    elif kind == "system" and event.get("subtype") in ("compact_boundary", "api_retry"):
        out.append({"kind": "notice", "subtype": event.get("subtype"),
                    "text": "Claude Code summarised the conversation to make room." if event.get("subtype") ==
                    "compact_boundary" else "Claude Code is retrying a request."})
    elif kind == "rate_limit_event":
        info = event.get("rate_limit_info") or {}
        if info.get("status") not in (None, "allowed"):
            out.append({"kind": "notice", "subtype": "rate_limit", "text": "Claude usage limit reached.",
                        "resets_at": info.get("resetsAt"), "limit": info.get("rateLimitType")})
    elif kind == "assistant":
        for block in (event.get("message") or {}).get("content") or []:
            if block.get("type") == "text" and block.get("text", "").strip():
                out.append({"kind": "text", "text": _cut(block["text"], 20_000), **sub})
            elif block.get("type") == "tool_use":
                out.append({"kind": "tool", "id": block.get("id"), "name": block.get("name"),
                            "input": _cut(block.get("input")), **sub})
    elif kind == "user":
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                text = block.get("content")
                if isinstance(text, list):
                    text = "\n".join(c.get("text", "") for c in text if isinstance(c, dict))
                out.append({"kind": "tool_result", "id": block.get("tool_use_id"),
                            "is_error": bool(block.get("is_error")), "text": str(text or "")[:MAX_EVENT_TEXT], **sub})
    elif kind == "result":
        out.append({"kind": "result", "subtype": event.get("subtype"), "is_error": bool(event.get("is_error")),
                    "text": _cut(event.get("result"), 20_000), "errors": _cut(event.get("errors")),
                    "total_cost_usd": event.get("total_cost_usd"), "duration_ms": event.get("duration_ms"),
                    "turns": event.get("num_turns"), "session_id": event.get("session_id"),
                    "denials": _cut(event.get("permission_denials"))})
    return out


# --------------------------------------------------------------------------- a project's session
class ProjectSession:
    """One project's Claude Code session id, event log, inbox and approvals."""

    def __init__(self, project: str, state_root: Path = STATE_DIR):
        if not PROJECT_ID.match(project):
            raise ValueError("project id: lowercase letters, digits and dashes, 2-63 chars")
        self.project = project
        self.state_root = Path(state_root)
        self.dir = self.state_root / "sessions" / project
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / "events.jsonl"
        self.meta_path = self.dir / "session.json"
        self.inbox = Inbox(self.dir / "inbox")
        self.approvals = Approvals(self.dir / "approvals.json")
        self._lock = threading.Lock()
        self.extra_env: dict[str, str] = {}  # set by the worker: how long cards wait
        self._offsets: list[int] | None = None  # byte offset of every line, built on first read
        self._indexed = 0

    def meta(self) -> dict[str, Any]:
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_meta(self, **updates: Any) -> None:
        with self._lock:
            _write_atomic(self.meta_path, {**self.meta(), **updates})

    def forget_conversation(self) -> None:
        """Claude Code no longer has this conversation: the next turn starts a new one."""
        self.save_meta(session_id=str(uuid.uuid4()), started=False, cost_total=0.0)

    def _index(self) -> list[int]:
        """Byte offset of every line. Lines another reader of the same log appended are picked up."""
        if self._offsets is None:
            self._offsets, self._indexed = [], 0
        try:
            size = self.events_path.stat().st_size
        except OSError:
            return self._offsets
        if size > self._indexed:
            with self.events_path.open("rb") as fh:
                fh.seek(self._indexed)
                pos = self._indexed
                for line in fh:
                    if not line.endswith(b"\n"):
                        break  # a line still being written
                    self._offsets.append(pos)
                    pos += len(line)
            self._indexed = pos
        return self._offsets

    def log(self, event: dict[str, Any]) -> None:
        line = json.dumps({"t": time.time(), **event}, ensure_ascii=False, default=str)
        if len(line) > MAX_EVENT_LINE:
            line = json.dumps({"t": time.time(), "kind": event.get("kind"), "turn": event.get("turn"),
                               "text": line[:2000] + "... (cut)"}, ensure_ascii=False)
        data = (line + "\n").encode("utf-8")
        with self._lock:
            self._index()
            size = self.events_path.stat().st_size if self.events_path.exists() else 0
            if size > MAX_EVENTS_BYTES and event.get("kind") not in ("user", "status", "result", "text"):
                return  # a huge log keeps only what the chat needs
            with self.events_path.open("ab") as fh:
                fh.write(data)
            self._index()

    def events(self, after: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            offsets = list(self._index())
        if after >= len(offsets) or not self.events_path.is_file():
            return []
        out = []
        with self.events_path.open("rb") as fh:
            fh.seek(offsets[max(0, after)])
            for index, raw in enumerate(fh, start=max(0, after)):
                if index >= len(offsets):
                    break
                with suppress(ValueError):
                    out.append({"n": index + 1, **json.loads(raw.decode("utf-8", errors="replace"))})
        return out

    def last_status(self) -> dict[str, Any] | None:
        with self._lock:
            offsets = list(self._index())
        if not offsets:
            return None
        with self.events_path.open("rb") as fh:
            for start in reversed(offsets[-200:]):
                fh.seek(start)
                with suppress(ValueError):
                    event = json.loads(fh.readline().decode("utf-8", errors="replace"))
                    if event.get("kind") == "status":
                        return event
        return None

    def mcp_config(self) -> Path:
        config = {"mcpServers": {MCP_SERVER_NAME: {
            "type": "stdio",
            "command": project_python(),
            "args": [str(REPO_ROOT / "desktop" / "mcp_server.py")],
            "env": self.mcp_env(),
        }}}
        path = self.dir / "mcp.json"
        _write_atomic(path, config)
        return path

    def mcp_env(self) -> dict[str, str]:
        return {"DESKTOP_INBOX": str(self.inbox.root), "DESKTOP_APPROVALS": str(self.approvals.path),
                "DESKTOP_PROJECT": self.project, "DESKTOP_TOOLS_CACHE": str(self.state_root / "tools.json"),
                "OPENMONTAGE_DESKTOP_HOME": str(self.state_root), "PYTHONIOENCODING": "utf-8", **self.extra_env}

    def build_command(self, claude: list[str] | str, prompt: str, settings: Path, limits: Limits,
                      model: str | None = None) -> list[str]:
        claude = [claude] if isinstance(claude, str) else list(claude)
        meta = self.meta()
        if meta.get("session_id") and meta.get("started"):
            session = ["--resume", meta["session_id"]]
        else:
            session_id = meta.get("session_id") or str(uuid.uuid4())
            self.save_meta(session_id=session_id)
            session = ["--session-id", session_id]
        # The prompt goes last, after `--`: text starting with "-" would otherwise be parsed as an option.
        return [*claude, "-p", *session, *(["--model", model] if model else []),
                "--output-format", "stream-json", "--verbose",
                "--settings", str(settings),
                "--permission-mode", "default", "--permission-prompt-tool", APPROVE_TOOL,
                "--mcp-config", str(self.mcp_config()), "--strict-mcp-config",
                "--disallowedTools", *DISALLOWED_TOOLS,
                "--append-system-prompt", APPEND_PROMPT.format(project=self.project),
                *(["--max-budget-usd", f"{limits.budget_usd:.2f}"] if limits.budget_usd else []),
                "--", prompt]


# --------------------------------------------------------------------------- the worker
@dataclass
class Turn:
    session: ProjectSession
    prompt: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    queued_at: float = field(default_factory=time.time)
    started: float = 0.0
    pid: int | None = None
    job: int | None = None
    stop_reason: str | None = None
    hard_kill_at: float | None = None
    last_output: float = field(default_factory=time.monotonic)
    open_tools: set[str] = field(default_factory=set)
    result: dict[str, Any] | None = None
    last_line: str = ""
    signed_out: bool = False
    lost_session: bool = False
    limited: str | None = None
    retried: bool = False
    done: threading.Event = field(default_factory=threading.Event)
    status: str = "queued"


def _read_lines(stream, lines: queue.Queue) -> None:
    """Reader thread: raw lines onto ``lines``, then None at EOF. A runaway line is cut."""
    try:
        while raw := stream.readline(MAX_READ_LINE):
            rest = raw
            while len(rest) >= MAX_READ_LINE and not rest.endswith(b"\n"):
                rest = stream.readline(MAX_READ_LINE)
            lines.put(raw)
    except (OSError, ValueError):
        pass
    finally:
        with suppress(OSError):
            stream.close()
        lines.put(None)


class InstanceLock:
    """One app per state folder: two would resume the same conversation at once."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+b")  # noqa: SIM115
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._fh.close()
            raise RuntimeError(f"AI Director is already running on {self.path.parent}") from exc

    def release(self) -> None:
        with suppress(OSError, ValueError):
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            self._fh.close()


class Worker:
    """Runs queued turns one at a time on a background thread."""

    line_wait = 0.5
    eof_grace = 5.0
    cache_wait_s = 240.0

    def __init__(self, state_root: Path = STATE_DIR, limits: Limits | None = None, model: str | None = None,
                 claude: list[str] | str | None = None,
                 on_event: Callable[[str, dict[str, Any]], None] | None = None):
        self.state_root = Path(state_root)
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.lock = InstanceLock(self.state_root / "worker.lock")
        self.limits = limits or Limits()
        self.model = model
        claude = claude or find_claude()
        self.claude = [claude] if isinstance(claude, str) else claude
        self.on_event = on_event
        self.server_env: dict[str, str] = {}
        self.settings_path = self.state_root / "settings.json"
        self.tools_cache = self.state_root / "tools.json"
        self._write_settings()
        self.cache_thread = self._refresh_tools()
        self._queue: queue.Queue[Turn] = queue.Queue()
        self._lock = threading.Lock()
        self.current: Turn | None = None
        self.queued: list[Turn] = []
        self._closing = False
        self.recover()
        self._thread = threading.Thread(target=self._loop, name="desktop-worker", daemon=True)
        self._thread.start()

    def _write_settings(self) -> None:
        write_settings(self.settings_path, REPO_ROOT, self.state_root, toolcache.free_tools(self.tools_cache))

    def _refresh_tools(self, force: bool = False):
        return toolcache.refresh(self.tools_cache, python=project_python(), force=force, env=clean_env())

    def refresh_tools(self) -> None:
        """Settings changed (a key was added): rebuild the tool list now."""
        self.cache_thread = self._refresh_tools(force=True)

    def apply_settings(self, limits: Limits | None = None, model: str | None = None,
                       server_env: dict[str, str] | None = None) -> None:
        """New app settings, used from the next turn on."""
        if limits is not None:
            self.limits = limits
        self.model = model or None
        if server_env is not None:
            self.server_env = dict(server_env)

    # -- recovery -------------------------------------------------------------
    def recover(self) -> None:
        """Turns a crash left open are closed as interrupted; their cards are cleared."""
        sessions = self.state_root / "sessions"
        if not sessions.is_dir():
            return
        for folder in sessions.iterdir():
            if not folder.is_dir() or not PROJECT_ID.match(folder.name):
                continue
            session = ProjectSession(folder.name, self.state_root)
            session.inbox.clear()
            last = session.last_status()
            if last and last.get("status") in OPEN_STATUSES:
                session.log({"kind": "status", "status": "interrupted", "turn": last.get("turn"),
                             "error": "The app closed while this turn was running. Send a message to carry on."})

    # -- public ---------------------------------------------------------------
    def submit(self, session: ProjectSession, prompt: str, context: str = "",
               shown: dict[str, Any] | None = None) -> Turn:
        """Queue a turn. ``context`` goes to the agent before the message but is not shown as the
        person's words; ``shown`` adds fields to the chat's user event (for example the picked look)."""
        prompt = prompt.strip()
        if not prompt:
            raise ValueError("empty message")
        if self._closing:
            raise RuntimeError("The app is closing")
        if not self.claude:
            raise RuntimeError("Claude Code is not installed (or only as a .cmd launcher without node)")
        with self._lock:
            busy = [*self.queued, *([self.current] if self.current else [])]
            if any(t.session.project == session.project for t in busy):
                raise RuntimeError("A turn is already queued or running for this project")
            text = f"(From the app) {context.strip()}\n\n{prompt}" if context.strip() else prompt
            turn = Turn(session, text)
            self.queued.append(turn)
        session.log({"kind": "user", "text": _cut(prompt, 20_000), "turn": turn.id, **(shown or {})})
        session.log({"kind": "status", "status": "queued", "turn": turn.id})
        self._queue.put(turn)
        return turn

    def busy(self, project: str) -> str | None:
        with self._lock:
            if self.current and self.current.session.project == project:
                return self.current.status if self.current.status in OPEN_STATUSES else "running"
            if any(t.session.project == project for t in self.queued):
                return "queued"
        return None

    def cancel(self, project: str) -> bool:
        with self._lock:
            for turn in list(self.queued):
                if turn.session.project == project:
                    self.queued.remove(turn)
                    turn.stop_reason = "cancelled"
                    turn.status = "cancelled"
                    turn.session.log({"kind": "status", "status": "cancelled", "turn": turn.id,
                                      "error": "Stopped by you before it started."})
                    turn.done.set()
                    return True
            turn = self.current if self.current and self.current.session.project == project else None
        if turn is None:
            return False
        self._stop(turn, "cancelled")  # stop first, so the agent can't act on the cards' "stopped" answers
        turn.session.inbox.cancel_all()
        return True

    def shutdown(self) -> None:
        self._closing = True
        with self._lock:
            turn = self.current
            queued, self.queued = list(self.queued), []
        for waiting in queued:
            waiting.session.log({"kind": "status", "status": "interrupted", "turn": waiting.id,
                                 "error": "The app closed before this turn started."})
            waiting.done.set()
        if turn:
            self._stop(turn, "shutdown")
            turn.done.wait(30)
        self.lock.release()

    # -- loop -------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._closing:
            try:
                turn = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            with self._lock:
                if turn.stop_reason is not None or turn not in self.queued:
                    continue
                self.queued.remove(turn)
                self.current = turn
            try:
                self._run(turn)
            except Exception as exc:  # noqa: BLE001 - the turn fails with the real error, the worker lives on
                turn.status = "failed"
                turn.session.log({"kind": "status", "status": "failed", "turn": turn.id,
                                  "error": f"Worker error: {exc!r}"})
            finally:
                with self._lock:
                    self.current = None
                turn.done.set()

    def _env(self, session: ProjectSession) -> dict[str, str]:
        session.extra_env = dict(self.server_env)
        waits = [_env_float("DESKTOP_PERSON_WAIT_S", 600), _env_float("DESKTOP_CHECKPOINT_WAIT_S", 1800)]
        waits += [float(v) for k, v in self.server_env.items() if k.endswith("_WAIT_S")]
        wait = max(waits)
        env = {**clean_env(), **session.mcp_env(), "OPENMONTAGE_DESKTOP": "1",
               "MCP_TOOL_TIMEOUT": str(int(wait * 1000 + 120_000))}
        # project scripts import the repo's packages (tools, lib) without setting PYTHONPATH themselves
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO_ROOT), env.get("PYTHONPATH", "")) if p)
        return env

    def _prepare(self, turn: Turn) -> None:
        session = turn.session
        if not self.tools_cache.is_file():
            if self.cache_thread is None or not self.cache_thread.is_alive():
                self.cache_thread = self._refresh_tools(force=True)
            turn.status = "preparing"
            session.log({"kind": "status", "status": "preparing", "turn": turn.id,
                         "note": "Listing the OpenMontage tools this computer can run (first start only)."})
            end = time.monotonic() + self.cache_wait_s
            while self.cache_thread and self.cache_thread.is_alive() and time.monotonic() < end:
                if turn.stop_reason:
                    return
                self.cache_thread.join(0.5)
        else:
            self._refresh_tools()  # in the background when stale; this turn uses the current list
        self._write_settings()

    def _run(self, turn: Turn) -> None:
        session = turn.session
        session.inbox.clear()
        self._prepare(turn)
        while True:
            rc = self._attempt(turn)
            if turn.lost_session and not turn.retried and turn.stop_reason is None:
                turn.retried = True
                session.forget_conversation()
                session.log({"kind": "notice", "subtype": "fresh_session", "turn": turn.id,
                             "text": "The earlier conversation could not be resumed; starting a fresh one."})
                turn.prompt = FRESH_NOTE.format(project=session.project) + turn.prompt
                turn.result, turn.lost_session, turn.last_line = None, False, ""
                continue
            break
        self._settle(turn, rc)

    def _attempt(self, turn: Turn) -> int:
        session = turn.session
        if turn.stop_reason is not None:  # stopped while preparing: never start claude
            return 0
        session.extra_env = dict(self.server_env)  # in mcp.json too: the MCP server's own env
        cmd = session.build_command(self.claude, turn.prompt, self.settings_path, self.limits, self.model)
        turn.started = time.monotonic()
        turn.last_output = time.monotonic()
        turn.status = "running"
        session.log({"kind": "status", "status": "running", "turn": turn.id})
        try:
            child = subprocess.Popen(cmd, cwd=str(REPO_ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=self._env(session), **proc.popen_kwargs())
        except OSError as exc:
            turn.last_line = f"Could not start Claude Code ({cmd[0]}): {exc}"
            return -1
        try:
            turn.job = proc.contain(child)  # on Windows this also resumes the suspended process
        except BaseException:
            child.kill()
            child.wait()
            raise
        turn.pid = child.pid
        if turn.stop_reason is not None:  # Stop pressed while it was starting
            self._kill(turn)
        lines: queue.Queue = queue.Queue()
        reader = threading.Thread(target=_read_lines, args=(child.stdout, lines), daemon=True,
                                  name=f"desktop-turn-{turn.id}-reader")
        reader.start()
        try:
            self._pump(turn, child, lines)
            rc = self._wait_exit(turn, child)
        finally:
            job, turn.job = turn.job, None
            proc.close(job)  # kill-on-close: nothing the turn started outlives it
            if job is None and turn.pid and os.name != "nt":
                proc.kill_tree(turn.pid)
            self._release(reader)
            session.inbox.cancel_all("The Claude Code turn ended.")
            session.inbox.clear()
        return rc

    def _pump(self, turn: Turn, child: subprocess.Popen, lines: queue.Queue) -> None:
        exited_at = None
        while True:
            try:
                raw = lines.get(timeout=self.line_wait)
            except queue.Empty:
                raw = _NOTHING
            if raw is None:
                return
            if raw is not _NOTHING:
                self._take(turn, raw)
            self._kill_if_overdue(turn)
            if exited_at is None:
                if child.poll() is None:
                    self._check_limits(turn)
                    continue
                exited_at = time.monotonic()
                self._kill(turn)  # whatever it left running may hold the pipe open
            elif time.monotonic() - exited_at > self.eof_grace:
                return

    def _take(self, turn: Turn, raw: bytes) -> None:
        turn.last_output = time.monotonic()
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        if not line.strip():
            return
        turn.last_line = line[-2000:]
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict):  # Claude Code's own messages (not stream-json) say what is wrong
            turn.signed_out = turn.signed_out or any(m in line for m in _SIGNED_OUT_MARKERS)
            turn.lost_session = turn.lost_session or any(m in line for m in _LOST_SESSION)
            turn.session.log({"kind": "raw", "text": line[:2000], "turn": turn.id})
            return
        for ui in normalize(event):
            ui["turn"] = turn.id
            if ui["kind"] == "tool" and ui.get("id"):
                turn.open_tools.add(ui["id"])
            elif ui["kind"] == "tool_result" and ui.get("id"):
                turn.open_tools.discard(ui["id"])
            elif ui["kind"] == "session" and ui.get("session_id"):
                turn.session.save_meta(session_id=ui["session_id"], started=True)
            elif ui["kind"] == "notice" and ui.get("subtype") == "rate_limit":
                turn.limited = ui.get("text")
            elif ui["kind"] == "result":
                turn.result = ui
                said = f"{ui.get('text') or ''} {ui.get('errors') or ''}"
                turn.signed_out = turn.signed_out or any(m in said for m in _SIGNED_OUT_MARKERS)
                turn.lost_session = turn.lost_session or (ui.get("is_error") and any(m in said for m in _LOST_SESSION))
                if ui.get("is_error") and _LIMITED.search(said):
                    turn.limited = said.strip()[:500]
                if ui.get("session_id") and not turn.lost_session:
                    turn.session.save_meta(session_id=ui["session_id"], started=True)
                ui["cost_usd"] = self._turn_cost(turn.session, ui.get("total_cost_usd"))
                if turn.lost_session:
                    continue  # retried with a fresh conversation; this failed attempt isn't the answer
            turn.session.log(ui)
            if self.on_event:
                with suppress(Exception):
                    self.on_event(turn.session.project, ui)

    @staticmethod
    def _turn_cost(session: ProjectSession, total: Any) -> float | None:
        """Claude Code reports the conversation's running total; a turn costs the difference."""
        if not isinstance(total, (int, float)):
            return None
        before = float(session.meta().get("cost_total") or 0.0)
        cost = total - before if total >= before else total  # a lower total: a new conversation
        session.save_meta(cost_total=float(total))
        return round(max(cost, 0.0), 6)

    # -- limits / stopping --------------------------------------------------------
    def _check_limits(self, turn: Turn) -> None:
        now = time.monotonic()
        stall = self.limits.stall_tool_s if turn.open_tools else self.limits.stall_s
        waiting_for_person = bool(turn.session.inbox.pending())  # this turn's cards only: cleared at start
        if now - turn.started > self.limits.timeout_s:
            self._stop(turn, "timed_out")
        elif stall and not waiting_for_person and now - turn.last_output > stall:
            self._stop(turn, "stalled")

    def _stop(self, turn: Turn, reason: str) -> None:
        with self._lock:
            if turn.stop_reason is not None:
                return
            turn.stop_reason = reason
        if turn.pid is None:
            return  # not started yet: _attempt sees the reason and never starts (or kills at once)
        if self.limits.stop_grace_s > 0 and proc.interrupt(turn.pid):
            turn.hard_kill_at = time.monotonic() + self.limits.stop_grace_s
            return
        self._kill(turn)

    def _kill_if_overdue(self, turn: Turn) -> None:
        if turn.hard_kill_at is not None and time.monotonic() >= turn.hard_kill_at:
            turn.hard_kill_at = None
            self._kill(turn)

    def _kill(self, turn: Turn) -> None:
        if turn.job is not None:
            proc.terminate(turn.job)
        elif turn.pid:
            proc.kill_tree(turn.pid)

    def _wait_exit(self, turn: Turn, child: subprocess.Popen) -> int:
        while True:
            try:
                return child.wait(timeout=self.line_wait)
            except subprocess.TimeoutExpired:
                self._check_limits(turn)
                self._kill_if_overdue(turn)

    @staticmethod
    def _release(reader: threading.Thread) -> None:
        reader.join(1.0)
        for _ in range(10):
            if not reader.is_alive():
                return
            proc.cancel_blocking_read(reader)
            reader.join(0.2)

    def _settle(self, turn: Turn, rc: int) -> None:
        result, reason = turn.result, turn.stop_reason
        tail = (result or {}).get("text") or (result or {}).get("errors") or turn.last_line
        if reason == "cancelled":
            status, error = "cancelled", "Stopped by you."
        elif reason == "shutdown":
            status, error = "interrupted", "The app closed while this turn was running."
        elif reason == "timed_out":
            status, error = "timed_out", f"Stopped: ran longer than {self.limits.timeout_s // 60} minutes."
        elif reason == "stalled":
            status, error = "stalled", ("Stopped: no progress for a long time"
                                        f"{' while a tool was running' if turn.open_tools else ''}. "
                                        "Send a message to carry on from where it stopped.")
        elif result is not None and "budget" in str(result.get("subtype") or "").lower():
            status, error = "over_budget", f"Stopped by Claude Code at the ${self.limits.budget_usd:.2f} turn budget."
        elif turn.limited and (rc != 0 or (result or {}).get("is_error")):
            status, error = "rate_limited", f"Claude usage limit: {turn.limited}"
        elif turn.signed_out and (rc != 0 or (result or {}).get("is_error")):
            status, error = "failed", SIGNED_OUT
        elif turn.lost_session:
            status, error = "failed", "The conversation could not be resumed, and a fresh one failed too."
        elif rc != 0:
            status, error = "failed", f"Claude Code exited with code {rc}: {_cut(tail, 600)}"
        elif result is None:
            status, error = "failed", f"Claude Code ended without a result. Last output: {_cut(tail, 600)}"
        elif result.get("is_error"):
            status, error = "failed", _cut(tail, 1000)
        else:
            status, error = "done", None
        turn.status = status
        turn.session.log({"kind": "status", "status": status, "turn": turn.id, "error": error, "exit_code": rc,
                          "cost_usd": (result or {}).get("cost_usd")})


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default
