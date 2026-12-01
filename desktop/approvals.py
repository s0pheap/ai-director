"""What runs without a card, what asks, and what an "always" answer remembers.

Two layers:

1. **settings.json** (``write_settings``) is passed to every turn with ``--settings``. Claude Code
   enforces it itself:
   - ``allow``: normal pipeline work (reading the repo, writing under ``projects/``, python / node /
     ffmpeg, and the OpenMontage MCP tools that run on this PC for free)
   - ``ask``: installing packages, even through an allowed program (``python -m pip``, ``npm install``)
   - ``deny``: API-key files, the git folder, Claude's own settings and the app's state, for the
     file tools and for shell commands that name them
   Anything not allowed goes to ``--permission-prompt-tool``. There, an everyday shell command
   (``everyday``: every step a pipeline program, a quiet step or a plain variable setting, as
   PowerShell commands often start ``$d = "projects/x"; ffprobe ...``) is allowed; the rest
   becomes a card.
2. **Remembered rules** (``remember`` / ``allowed_already``). "Always" is narrow on purpose:

       command  one program (``ffmpeg``, ``npx hyperframes``). It covers a command whose every step
                is that program, a change of folder or a harmless reader, and never a step that could
                carry something else: ``$(...)``, a backtick, a redirection into a file, a variable as
                the program
       host     one website, for WebFetch
       read     one folder and below, for reading
       write    one folder and below, for Write / Edit (never a whole drive or the home folder)
       tool     one other tool, by name (a paid OpenMontage tool too: the person chose it)

   Some commands are never remembered (``risk``): installing software, reaching the internet,
   changing git, deleting, changing the system or starting another shell. They ask every time and
   offer "Allow once" only.

The command reader follows the platform's (director/core/inbox.py) and also splits on a single
``&`` and on a bare carriage return, both of which end a step in cmd / PowerShell.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable
from urllib.parse import urlsplit

from desktop import MCP_SERVER_NAME, REPO_ROOT

SHELLS = ("Bash", "PowerShell")
READ_TOOLS = ("Read", "Glob", "Grep", "LS", "NotebookRead")
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
FETCH_TOOLS = ("WebFetch",)
MCP_PREFIX = f"mcp__{MCP_SERVER_NAME}__"
MAX_SHOWN = 600
ALWAYS_FREE_MCP = ("tool_job", "tool_catalog", "ask_person", "checkpoint_review")

# Steps that decide nothing: moving to a folder, reading, printing. No `find` (-exec / -delete) and
# no `sort` (-o writes a file). Lower case.
_QUIET = frozenset("""cd pushd popd set-location sl ls dir pwd echo printf true cat head tail wc uniq
    grep egrep findstr less more which where date sleep test get-childitem gci get-content gc test-path
    select-object select-string measure-object out-string format-list format-table resolve-path
    write-output write-host get-location""".split())
PYTHONS = frozenset(("python", "python3", "py"))
_INSTALLERS = frozenset("""pip pip3 pipx uv conda mamba winget choco scoop apt apt-get brew yum dnf pacman
    gem cargo go msiexec""".split())
_NODE_INSTALL = frozenset("install i add ci update upgrade link exec dlx create init".split())
_PY_INSTALL = frozenset("pip ensurepip venv virtualenv pipx uv".split())
_NPX_OWN = frozenset(("remotion", "hyperframes", "@hyperframes/cli"))
_WEB = frozenset("""curl wget iwr irm invoke-webrequest invoke-restmethod start-bitstransfer ssh scp sftp ftp
    nc ncat telnet""".split())
_GIT_READS = frozenset("status diff log show rev-parse ls-files describe blame".split())
_DELETERS = frozenset("rm rmdir del erase rd remove-item ri shred format mkfs dd".split())
_SYSTEM = frozenset("""reg setx schtasks sc net netsh shutdown taskkill stop-process set-executionpolicy
    new-service runas sudo su chown chmod icacls takeown bcdedit powershell pwsh cmd bash sh zsh start
    start-process invoke-expression iex wsl""".split())
RISK_TITLE = {"install": "Install software", "web": "Reach the internet", "git": "Change the git repository",
              "delete": "Delete files", "system": "Change this PC or start another program",
              "opaque": "Run a command that can't be checked step by step",
              "secret": "Touch API keys or the app's own files"}

_HARMLESS_REDIRECT = re.compile(r"\s(?:[12]?>\s*(?:/dev/null|\$null|nul)|2>&1|\|\s*out-null)(?=\s|$)", re.I)
_ENV_ASSIGN = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*|\$env:[A-Za-z_][A-Za-z0-9_]*\s*=.*)$")
_HEREDOC = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
_SECRET_WORDS = re.compile(r"(?:^|[\s\"'/\\=(])\.env(?:\b|$)|secrets?\.env|\.claude[/\\]|\.credentials|"
                           r"openmontagedesktop|openmontage-desktop", re.I)


# --------------------------------------------------------------------------- settings.json
def rule_path(path: Path) -> str:
    """Claude Code's absolute rule form: C:/x -> //c/x, /home/x -> //home/x."""
    posix = Path(path).resolve().as_posix()
    if len(posix) > 1 and posix[1] == ":":
        return f"//{posix[0].lower()}{posix[2:]}"
    return "/" + posix


def settings(repo: Path, state_dir: Path, free_tools: Iterable[str] = ()) -> dict[str, Any]:
    root = rule_path(repo)
    state = rule_path(state_dir)
    # No plain readers (cat, head, grep...): Read / Grep / Glob do that, and their deny rules hold.
    shell_ok = ["python", "python3", "py", "node", "npx remotion", "npx hyperframes", "npx @hyperframes/cli",
                "npm run", "ffmpeg", "ffprobe", "mkdir", "cp", "mv", "ls", "cd", "echo",
                "git status", "git diff", "git log"]
    allow = [f"{shell}({cmd}:*)" for shell in SHELLS for cmd in shell_ok]
    allow += ["Bash(pwd)", "PowerShell(pwd)", "PowerShell(Get-ChildItem:*)", "PowerShell(Test-Path:*)",
              "PowerShell(New-Item:*)", "PowerShell(Copy-Item:*)", "PowerShell(Move-Item:*)",
              f"Read({root}/**)", "Glob", "Grep", "TodoWrite", "ToolSearch",
              f"Edit({root}/projects/**)", f"Write({root}/projects/**)",
              f"Edit({root}/remotion-composer/projects/**)", f"Write({root}/remotion-composer/projects/**)",
              "WebSearch"]
    allow += [MCP_PREFIX + name for name in (*ALWAYS_FREE_MCP, *sorted(set(free_tools)))]
    installs = ["python -m pip", "python3 -m pip", "py -m pip", "python -m ensurepip", "python -m venv",
                "py -m venv", "npm install", "npm i ", "npm ci", "npm add", "npx -y", "npx --yes"]
    ask = [f"{shell}({cmd}:*)" for shell in SHELLS for cmd in installs]
    deny = []
    for tool in ("Read", "Edit", "Write"):
        deny += [f"{tool}({root}/.env*)", f"{tool}(**/.env)", f"{tool}({state}/**)"]
    deny += [f"Edit({root}/.git/**)", f"Write({root}/.git/**)", f"Edit({root}/.claude/**)",
             f"Write({root}/.claude/**)", "Read(~/.claude/**)", "Edit(~/.claude/**)", "Write(~/.claude/**)"]
    # `cat .env`, `type C:/x/.env`, `python -c "open('.env')"`; not `os.environ` / `process.env`.
    deny += [f"{shell}({p})" for shell in SHELLS for p in ("* .env*", "*/.env*", "*'.env*", '*".env*', ".env*",
                                                           "*secrets.env*", "*OpenMontageDesktop*",
                                                           "*openmontage-desktop*")]
    deny += [f"{shell}({p} -m backlot*)" for shell in SHELLS for p in ("python", "py", "python3")]
    return {"permissions": {"allow": allow, "ask": ask, "deny": deny, "additionalDirectories": []}}


def write_settings(path: Path, repo: Path, state_dir: Path, free_tools: Iterable[str] = ()) -> Path:
    from desktop.inbox import _write_atomic

    _write_atomic(Path(path), settings(repo, state_dir, free_tools))
    return Path(path)


# --------------------------------------------------------------------------- reading a command
def _steps(command: str) -> list[str] | None:
    """The steps of a command, or None when it can't be judged step by step: ``$(...)``, a backtick,
    a redirection into or out of a file, an open quote. A here-document (``python - <<'EOF'``) is one
    step with its text; throwing output away (``2>&1``, ``> /dev/null``) is not a redirection."""
    command = command.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not command:
        return None
    here = _HEREDOC.search(command)
    if here and "\n" in command:
        head, _, body = command.partition("\n")
        end = re.search(rf"^\s*{re.escape(here.group(1))}\s*$", body, re.M)
        if end is None:
            return None
        rest = body[end.end():].strip()
        first = _steps(head.replace(here.group(0), " ")) or None
        more = _steps(rest) if rest else []
        return None if first is None or more is None else [*first, *more]
    text = _HARMLESS_REDIRECT.sub(" ", " " + command)
    if "$(" in text or "`" in text:
        return None
    steps, buf, quote, i = [], "", None, 0
    while i < len(text):
        c = text[i]
        if quote:
            buf += c
            quote = None if c == quote else quote
        elif c in "\"'":
            quote, buf = c, buf + c
        elif c in "<>":
            return None
        elif text.startswith(("&&", "||"), i):
            steps.append(buf)
            buf, i = "", i + 1
        elif c in ";|\n&":  # a single & ends a step in cmd and starts a background job in sh
            steps.append(buf)
            buf = ""
        else:
            buf += c
        i += 1
    if quote:
        return None
    steps.append(buf)
    return [s.strip() for s in steps if s.strip()] or None


def _words(step: str) -> list[str]:
    """A step as its words, quotes taken off and leading ``NAME=value`` settings dropped."""
    words, buf, quote = [], "", None
    for c in step:
        if quote:
            if c == quote:
                quote = None
            else:
                buf += c
        elif c in "\"'":
            quote = c
        elif c.isspace():
            if buf:
                words.append(buf)
                buf = ""
        else:
            buf += c
    if buf:
        words.append(buf)
    while words and (words[0] in ("&", ".") or _ENV_ASSIGN.match(words[0])):
        words.pop(0)
    return words


def _program(word: str) -> str:
    """``python`` of ``.venv/Scripts/python.exe``, ``git`` of a full path to git.exe. Lower case."""
    name = PureWindowsPath(word).name if ("\\" in word or ":" in word) else PurePosixPath(word).name
    return re.sub(r"\.(exe|cmd|bat|ps1|com)$", "", name, flags=re.I).lower()


def _step_risk(program: str, args: list[str]) -> str | None:
    lowered = [a.lower() for a in args]
    first = next((a for a in lowered if not a.startswith("-")), "")
    if program in _INSTALLERS:
        return "install"
    if program in ("npm", "pnpm", "yarn", "bun") and first != "run" and             any(a in _NODE_INSTALL for a in lowered if not a.startswith("-")):
        return "install"
    if program == "npx" and first not in _NPX_OWN:
        return "install"
    if program in PYTHONS and "-m" in lowered:
        at = lowered.index("-m") + 1
        if at < len(lowered) and lowered[at] in _PY_INSTALL:
            return "install"
    if program in _WEB:
        return "web"
    if program == "git" and first not in _GIT_READS:
        return "git"
    if program in _DELETERS:
        return "delete"
    if program in _SYSTEM:
        return "system"
    if program == "find" and any(a in ("-exec", "-execdir", "-delete", "-ok", "-fprint") for a in lowered):
        return "delete"
    return None


def judge(command: str) -> tuple[list[str] | None, str | None]:
    """A shell command as (the programs that matter in it, the risk it carries).

    Programs is None when the command can't be judged step by step (risk is then "opaque")."""
    if _SECRET_WORDS.search(command or ""):
        return None, "secret"
    steps = _steps(command)
    if steps is None:
        return None, "opaque"
    programs: list[str] = []
    danger = None
    for step in steps:
        words = _words(step)
        if not words:
            continue
        if words[0][:1] in ("$", "%", "@", "(", "{", "!"):
            return None, "opaque"  # a variable or expression as the program: it can't be named
        program = _program(words[0])
        if program == "npx" and len(words) > 1:
            program = "npx " + next((w.lower() for w in words[1:] if not w.startswith("-")), "")
            danger = danger or _step_risk("npx", words[1:])
        else:
            danger = danger or _step_risk(program, words[1:])
        if program not in _QUIET and program not in programs:
            programs.append(program)
    return programs, danger


# Everyday pipeline programs: a command made only of these (plus quiet steps and plain variable
# settings) runs without a card. The same programs settings.json allows when a command starts with
# them; this also covers the steps PowerShell commands usually start with (``$d = "projects/x"; ...``).
EVERYDAY = frozenset(("python", "python3", "py", "node", "ffmpeg", "ffprobe", "mkdir", "md", "cp", "mv", "copy",
                      "move", "new-item", "ni", "copy-item", "cpi", "move-item", "mi", "out-null", "select",
                      "npx remotion", "npx hyperframes", "npx @hyperframes/cli"))
_VALUE = r"""(?:"[^"`]*"|'[^']*'|-?\d+(?:\.\d+)?|\$(?:env:)?\w+|\(Get-Location\)\.Path|\$PWD(?:\.Path)?)"""
_LIST = rf"(?:{_VALUE}(?:\s*[,+]\s*{_VALUE})*|@\(\s*{_VALUE}(?:\s*,\s*{_VALUE})*\s*\))"
# `$d = "projects/x"`, `$env:FOO = 'y'`, `$ids = "a","b"`: text only. `$x = Some-Command` runs a
# command in PowerShell, so a bare word on the right is not plain.
_PLAIN_SET = re.compile(rf"^\$(?:env:)?\w+\s*=\s*{_LIST}$", re.I)
_JUST_TEXT = re.compile(r"""^(?:"[^"`]*"|'[^']*')$""")  # PowerShell prints a lone string: "ok"
_QUOTED = re.compile(r""""[^"]*"|'[^']*'""")


def everyday(request: dict[str, Any]) -> bool:
    """A shell command whose every step is an everyday program, a quiet step or a plain setting.

    Anything that installs, deletes, reaches the internet, changes git or the system, or hides a step
    (``$(...)``, a backtick, ``{...}`` script blocks, redirection into a file) is not everyday."""
    if request.get("tool_name") not in SHELLS:
        return False
    command = str((request.get("input") or {}).get("command") or "")
    if not command.strip() or _SECRET_WORDS.search(command):
        return False
    if re.search(r"[{}]", _QUOTED.sub("", command)):  # a script block (foreach, ForEach-Object {...})
        return False
    steps = _steps(command)
    if not steps:
        return False
    for step in steps:
        if _PLAIN_SET.match(step) or _JUST_TEXT.match(step):
            continue
        words = _words(step)
        if not words:
            continue
        if words[0][:1] in ("$", "%", "@", "(", "!"):
            return False
        program = _program(words[0])
        args = words[1:]
        first = next((a.lower() for a in args if not a.startswith("-")), "")
        if _step_risk("npx" if program == "npx" else program, args):
            return False
        if program == "npx":
            program = "npx " + first
        if program in _QUIET or program in EVERYDAY:
            continue
        if program == "npm" and first == "run":
            continue
        if program == "git" and first in ("status", "diff", "log"):
            continue
        return False
    return True


# Auto mode (Settings > App > Approving commands): what still gets a card.
MODES = ("ask", "auto", "full")
AUTO_STILL_ASKS = frozenset(("delete", "git", "system", "opaque", "secret"))


def auto_allows(request: dict[str, Any], mode: str, paid: bool = False) -> bool:
    """True when the approval mode lets ``request`` run without a card.

    ``auto``: everything except deleting, changing git or Windows, commands that can't be read step by
    step, and paid provider calls. ``full``: everything. Secrets are refused before this is asked, and
    Claude Code's deny rules (.env, the app's own files, .git, .claude) hold in every mode."""
    if mode == "full":
        return True
    if mode != "auto" or paid:
        return False
    return risk(request) not in AUTO_STILL_ASKS


def risk(request: dict[str, Any]) -> str | None:
    tool, tool_input = request.get("tool_name"), request.get("input") or {}
    if tool in SHELLS:
        return judge(str(tool_input.get("command") or ""))[1]
    if tool in READ_TOOLS + WRITE_TOOLS:
        target = str(tool_input.get("file_path") or tool_input.get("path") or tool_input.get("notebook_path") or "")
        if _SECRET_WORDS.search(" " + target):
            return "secret"
    return None


# --------------------------------------------------------------------------- rules
def _norm_dir(path: str) -> str | None:
    """The folder a file is in, absolute (relative paths are from the repo, Claude Code's cwd)."""
    if not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = REPO_ROOT / p
    folder = p.resolve().parent
    text = folder.as_posix()
    return text.lower() if os.name == "nt" else text


def _too_broad(folder: str) -> bool:
    """A whole drive or the home folder (or above it) is never remembered."""
    home = Path.home().resolve().as_posix()
    home = home.lower() if os.name == "nt" else home
    parts = [p for p in folder.split("/") if p]
    return len(parts) <= 1 or home == folder or home.startswith(folder.rstrip("/") + "/")


def needed(request: dict[str, Any]) -> list[dict[str, str]] | None:
    """The narrow rules that would cover this request, or None if it can't be remembered."""
    if risk(request):
        return None
    tool, tool_input = str(request.get("tool_name") or ""), request.get("input") or {}
    if tool in SHELLS:
        programs, _ = judge(str(tool_input.get("command") or ""))
        if not programs:  # nothing but readers: still asks, but there is nothing to remember
            return None
        return [{"kind": "command", "value": p} for p in programs]
    if tool in FETCH_TOOLS:
        url = urlsplit(str(tool_input.get("url") or ""))
        host = (url.hostname or "").lower()
        return [{"kind": "host", "value": host}] if host and url.scheme in ("http", "https") else None
    if tool in READ_TOOLS + WRITE_TOOLS:
        folder = _norm_dir(str(tool_input.get("file_path") or tool_input.get("path")
                               or tool_input.get("notebook_path") or ""))
        if folder is None or _too_broad(folder):
            return None
        return [{"kind": "read" if tool in READ_TOOLS else "write", "value": folder}]
    if tool == MCP_PREFIX + "run_tool":
        inner = str(tool_input.get("tool") or "")
        return [{"kind": "tool", "value": f"run_tool:{inner}"}] if inner else None
    return [{"kind": "tool", "value": tool}] if tool else None


def _covered(rule: dict[str, str], kept: list[dict[str, str]]) -> bool:
    for k in kept:
        if k.get("kind") != rule["kind"]:
            continue
        if rule["kind"] in ("read", "write"):
            if rule["value"] == k["value"] or rule["value"].startswith(k["value"].rstrip("/") + "/"):
                return True
        elif rule["value"] == k.get("value"):
            return True
    return False


class Approvals:
    """Remembered "always" rules for one project."""

    _lock = threading.Lock()

    def __init__(self, path: Path):
        self.path = Path(path)

    def rules(self) -> list[dict[str, str]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [r for r in data.get("rules", []) if isinstance(r, dict) and r.get("kind") and r.get("value")]
        except (OSError, ValueError, AttributeError):
            return []

    def allowed_already(self, request: dict[str, Any]) -> bool:
        rules_needed = needed(request)
        if not rules_needed:
            return False
        kept = self.rules()
        return all(_covered(r, kept) for r in rules_needed)

    def remember(self, request: dict[str, Any]) -> list[dict[str, str]] | None:
        from desktop.inbox import _write_atomic

        rules_needed = needed(request)
        if not rules_needed:
            return None
        with self._lock:
            kept = self.rules()
            added = [r for r in rules_needed if not _covered(r, kept)]
            if added:
                _write_atomic(self.path, {"version": 1, "rules": kept + added})
        return rules_needed

    def forget(self) -> None:
        self.path.unlink(missing_ok=True)


def _always_words(rules: list[dict[str, str]]) -> str:
    kind = rules[0]["kind"]
    if kind == "command":
        names = [r["value"] for r in rules]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"{listed} commands"
    if kind == "tool":
        return "this tool: " + rules[0]["value"].replace(MCP_PREFIX, "")
    return {"host": f"pages from {rules[0]['value']}", "read": f"reading in {rules[0]['value']}",
            "write": f"changing files in {rules[0]['value']}"}[kind]


def describe(request: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """The card: a headline the agent does not write, the detail, its reason, and what 'always' covers."""
    tool, tool_input = str(request.get("tool_name") or ""), request.get("input") or {}
    danger = risk(request)
    why = ""
    if tool in SHELLS:
        title, detail = RISK_TITLE.get(danger or "", "Run a command"), str(tool_input.get("command") or "")
        why = str(tool_input.get("description") or "")
    elif tool in FETCH_TOOLS:
        title, detail = "Open a web page", str(tool_input.get("url") or "")
        why = str(tool_input.get("prompt") or "")
    elif tool in READ_TOOLS:
        title = RISK_TITLE["secret"] if danger else "Read outside the repo"
        detail = str(tool_input.get("file_path") or tool_input.get("path") or "")
    elif tool in WRITE_TOOLS:
        title = RISK_TITLE["secret"] if danger else "Change a file outside the project folders"
        detail = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    elif tool.startswith(MCP_PREFIX):
        name = str(tool_input.get("tool") or "") if tool == MCP_PREFIX + "run_tool" else tool[len(MCP_PREFIX):]
        paid = (extra or {}).get("paid")
        title = f"Use a paid OpenMontage tool: {name}" if paid else f"Use the OpenMontage tool {name}"
        detail = json.dumps(tool_input.get("inputs", tool_input) if tool.endswith("run_tool") else tool_input,
                            ensure_ascii=False, indent=1)
    else:
        title, detail = f"Use {tool}", json.dumps(tool_input, ensure_ascii=False)
    rules = needed(request)
    card = {"title": title, "why": why.strip()[:300], "what": detail[:MAX_SHOWN], "cut": len(detail) > MAX_SHOWN,
            "risk": RISK_TITLE.get(danger) if danger else None, "can_always": bool(rules),
            "always_covers": _always_words(rules) if rules else None}
    return {**card, **(extra or {})}
