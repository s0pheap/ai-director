"""Contract tests for the OpenMontage Desktop prototype (desktop/).

Offline: no real Claude Code. The worker tests run a fake `claude` that prints stream-json.
Many cases come from a review against the platform's runner (approval bypasses, races, recovery).

Run: pytest tests/contracts/test_desktop_runner.py -v
"""

from __future__ import annotations

import io
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from desktop import approvals as ap
from desktop.inbox import Inbox
from desktop.mcp_server import PROTOCOLS, Server, env_seconds
from desktop.runner import (APPROVE_TOOL, InstanceLock, Limits, ProjectSession, Worker, clean_env,
                            find_claude, normalize)

REPO = Path(__file__).resolve().parents[2]


def bash(command: str) -> dict:
    return {"tool_name": "Bash", "input": {"command": command}}


# ---------------------------------------------------------------- settings
def test_settings_lists_and_denies(tmp_path):
    data = ap.settings(REPO, tmp_path / "state", free_tools=["audio_probe"])["permissions"]
    root = ap.rule_path(REPO)
    assert f"Write({root}/projects/**)" in data["allow"]
    assert "mcp__openmontage__audio_probe" in data["allow"] and "mcp__openmontage__tool_job" in data["allow"]
    assert "mcp__openmontage" not in data["allow"]            # paid tools must reach the person
    assert "mcp__openmontage__run_tool" not in data["allow"]
    assert not any(r.startswith(("Bash(cat", "Bash(grep", "Bash(head")) for r in data["allow"])
    assert "Bash(python -m pip:*)" in data["ask"] and "Bash(npm install:*)" in data["ask"]
    state = ap.rule_path(tmp_path / "state")
    for rule in (f"Read({root}/.env*)", f"Edit({root}/.git/**)", f"Read({state}/**)", f"Write({state}/**)",
                 "Bash(* .env*)", "Bash(*/.env*)", "PowerShell(*'.env*)"):
        assert rule in data["deny"]


def test_state_dir_is_outside_the_repo():
    from desktop import STATE_DIR

    assert not STATE_DIR.resolve().is_relative_to(REPO.resolve())


# ---------------------------------------------------------------- command judging
@pytest.mark.parametrize("command, risk", [
    ("pip install foo", "install"), ("npx some-package", "install"), ("npm install", "install"),
    ("npm --prefix . install x", "install"), ("python -m pip install x", "install"),
    ("python -I -m pip install x", "install"), ("py -3 -m pip install x", "install"),
    ("cargo install x", "install"), ("msiexec /i x.msi", "install"),
    ("curl https://x", "web"), ("nc evil 80", "web"), ("rm -rf out", "delete"),
    ("git commit -m x", "git"), ("git push", "git"), ("git branch -D main", "git"), ("reg add HKCU", "system"),
    ("bash -c 'echo hi'", "system"), ("sh -c x", "system"), ("cmd /c dir", "system"),
    ("powershell -c x", "system"), ("iex $x", "system"), ("Start-Process x", "system"),
    ("FOO=1 rm -rf /", "delete"), ("ffmpeg -i a b & del /s /q C:\\x", "delete"),
    ("ffmpeg -i a b\rRemove-Item -Recurse C:/x", "delete"), ("ls; find . -exec rm -rf {} +", "delete"),
    ("echo $(whoami)", "opaque"), ("python a.py > out.txt", "opaque"), ("cat <(rm -rf x)", "opaque"),
    ('& "$env:SystemRoot\\System32\\whoami.exe" /user', "opaque"), ("npm run build", None), ("$tool --help", "opaque"),
    ("cat .env", "secret"), ("python -c \"print(open('.env').read())\"", "secret"),
    ("ffmpeg -i a.mp4 b.mp4", None), ("git status", None), ("npx hyperframes render", None),
    ("cd projects && ffmpeg -version 2>&1", None), ("echo 'a && rm x'", None),
    ("python - <<'EOF'\nprint(1)\nEOF", None), ("python -m venv .venv", "install"),
])
def test_risk(command, risk):
    assert ap.risk(bash(command)) == risk


@pytest.mark.parametrize("command, programs", [
    ("FOO=1 ffmpeg -i a b", ["ffmpeg"]), ("C:\\tools\\ffmpeg.exe -i a b", ["ffmpeg"]),
    ("ffmpeg -i 'a;b.mp4' out.mp4", ["ffmpeg"]), ("$env:X=1; ffmpeg -version", ["ffmpeg"]),
    ("cd projects && npx hyperframes render x", ["npx hyperframes"]), ("node.cmd x.js", ["node"]),
])
def test_programs(command, programs):
    assert ap.judge(command)[0] == programs


def test_always_is_narrow(tmp_path):
    store = ap.Approvals(tmp_path / "a.json")
    ffmpeg = bash("cd projects && ffmpeg -i a.mp4 b.mp4")
    assert not store.allowed_already(ffmpeg)
    assert store.remember(ffmpeg) == [{"kind": "command", "value": "ffmpeg"}]
    assert store.allowed_already(ffmpeg)
    assert store.allowed_already(bash("FOO=1 ffmpeg -version"))
    for sneaky in ("ffmpeg -i a b && node x.js", "ffmpeg -i a b & del /q x", "ffmpeg -i a b; rm -rf x",
                   "FOO=1 rm -rf /", "ffmpeg -i a b\rRemove-Item x", "ffmpeg $(rm x)", "ls; find . -exec rm {} +",
                   "ls", "cat ~/.ssh/id_rsa"):
        assert not store.allowed_already(bash(sneaky)), sneaky
    assert store.remember(bash("pip install x")) is None
    assert store.remember(bash("bash -c 'echo hi'")) is None
    assert not store.allowed_already(bash("bash -c 'rm -rf ~'"))


def test_folder_rules(tmp_path):
    store = ap.Approvals(tmp_path / "a.json")
    store.remember({"tool_name": "Write", "input": {"file_path": str(tmp_path / "out" / "a.txt")}})
    assert store.allowed_already({"tool_name": "Write", "input": {"file_path": str(tmp_path / "out" / "sub" / "b.txt")}})
    assert not store.allowed_already({"tool_name": "Write", "input": {"file_path": str(tmp_path / "other.txt")}})
    assert not store.allowed_already({"tool_name": "Read", "input": {"file_path": str(tmp_path / "out" / "a.txt")}})
    store.remember({"tool_name": "Read", "input": {"file_path": str(tmp_path / "docs" / "x.txt")}})
    assert not store.allowed_already({"tool_name": "Read", "input": {"file_path": str(Path.home() / ".ssh" / "id_rsa")}})
    drive_root = Path(Path.home().anchor) / "x.txt"
    assert ap.needed({"tool_name": "Write", "input": {"file_path": str(drive_root)}}) is None
    assert ap.needed({"tool_name": "Write", "input": {"file_path": str(Path.home() / "x.txt")}}) is None
    assert ap.needed({"tool_name": "Write", "input": {"file_path": str(REPO / ".env")}}) is None


def test_card_headline_is_not_the_agents():
    card = ap.describe({"tool_name": "Bash", "input": {"command": "rm -rf build", "description": "Tidy temp files"}})
    assert card["title"] == ap.RISK_TITLE["delete"] and card["why"] == "Tidy temp files"
    assert card["can_always"] is False
    long = ap.describe(bash("ffmpeg " + "x" * 2000))
    assert long["cut"] is True and len(long["what"]) == ap.MAX_SHOWN


# ---------------------------------------------------------------- inbox
def test_inbox_ids_first_answer_wins_and_timeout(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    assert inbox.answer(r"..\..\approvals", {"text": "x"}) is False
    rid = inbox.post("permission", {"tool_name": "Bash"})
    assert inbox.answer(rid, {"decision": "allow"}) is True
    assert inbox.answer(rid, {"decision": "deny"}) is False      # the first answer stands
    assert inbox.wait(rid, timeout=1)["decision"] == "allow"
    late = inbox.post("question", {})
    assert inbox.wait(late, timeout=0.2) is None                  # timed out ...
    assert inbox.answer(late, {"text": "too late"}) is False      # ... so a late click is refused
    inbox.clear()
    assert inbox.pending() == []


# ---------------------------------------------------------------- MCP server
def _server(tmp_path, **kw):
    return Server(out=io.BytesIO(), inbox=Inbox(tmp_path / "inbox"), approvals=ap.Approvals(tmp_path / "ap.json"),
                  project="p1", tools_cache=tmp_path / "tools.json", person_wait_s=5, checkpoint_wait_s=5, **kw)


def _call(server, name, args, msg_id=1):
    return server.handle({"jsonrpc": "2.0", "id": msg_id, "method": "tools/call",
                          "params": {"name": name, "arguments": args}})["result"]


def _text(result):
    return json.loads(result["content"][0]["text"])


def _answer_when_posted(inbox: Inbox, answer: dict, peek: dict | None = None):
    def run():
        for _ in range(200):
            items = inbox.pending()
            if items:
                if peek is not None:
                    peek.update(items[0])
                inbox.answer(items[0]["id"], answer)
                return
            time.sleep(0.05)
    threading.Thread(target=run, daemon=True).start()


def _cache(tmp_path, tools):
    (tmp_path / "tools.json").write_text(json.dumps({"built": time.time(), "tools": tools,
                                                     "catalog": {"summary": {"cached": True}}}), encoding="utf-8")


def test_initialize_and_fast_tools_list(tmp_path):
    _cache(tmp_path, [{"name": "video_compose", "description": "x", "inputSchema": {"type": "object"}},
                      {"name": "baze_image", "description": "img", "paid": True, "inputSchema": {}},
                      {"name": "approve", "description": "spoof", "inputSchema": {}}])
    server = _server(tmp_path)
    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert server.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize",
                          "params": {"protocolVersion": "1999"}})["result"]["protocolVersion"] == PROTOCOLS[0]
    start = time.monotonic()
    tools = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
    assert time.monotonic() - start < 1.0
    names = [t["name"] for t in tools]
    assert names.count("approve") == 1 and "video_compose" in names
    assert next(t for t in tools if t["name"] == "baze_image")["description"].startswith("[paid")
    assert {"run_tool", "tool_job", "tool_catalog", "ask_person", "checkpoint_review"} <= set(names)
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "id": 9, "result": {}}) is None  # a response, not a request
    assert _text(_call(server, "tool_catalog", {"view": "summary"})) == {"cached": True}


def test_bad_env_values_fall_back(monkeypatch):
    monkeypatch.setenv("DESKTOP_TOOL_WAIT_S", "10m")
    assert env_seconds("DESKTOP_TOOL_WAIT_S", 100.0) == 100.0
    monkeypatch.setenv("DESKTOP_TOOL_WAIT_S", "")
    assert env_seconds("DESKTOP_TOOL_WAIT_S", 100.0) == 100.0
    Server(out=io.BytesIO())  # must not raise


def test_ask_person_round_trip_and_timeout(tmp_path):
    server = _server(tmp_path)
    _answer_when_posted(server.inbox, {"text": "Blue"})
    assert _text(_call(server, "ask_person", {"question": "Color?", "options": ["Red", "Blue"]})) == \
        {"answered": True, "answer": "Blue"}
    server.person_wait_s = 0.3
    result = _text(_call(server, "ask_person", {"question": "Q", "options": ["a", "b"]}))
    assert result["answered"] is False and "End your turn" in result["note"]
    assert server.inbox.pending() == []
    assert _call(server, "ask_person", {"question": "Q", "options": ["only one"]})["isError"] is True


def test_approve_allow_always_and_remembered(tmp_path):
    server = _server(tmp_path)
    req = {"tool_name": "Bash", "input": {"command": "whoami /all"}}
    _answer_when_posted(server.inbox, {"decision": "always"})
    assert _text(_call(server, "approve", req)) == {"behavior": "allow", "updatedInput": req["input"]}
    assert _text(_call(server, "approve", req))["behavior"] == "allow" and server.inbox.pending() == []


def test_approve_denies_secrets_without_asking(tmp_path):
    server = _server(tmp_path)
    verdict = _text(_call(server, "approve", bash("type .env")))
    assert verdict["behavior"] == "deny" and ".env" in verdict["message"]
    assert server.inbox.pending() == []


def test_approve_deny_with_note(tmp_path):
    server = _server(tmp_path)
    _answer_when_posted(server.inbox, {"decision": "deny", "notes": "use the stock clip"})
    verdict = _text(_call(server, "approve", {"tool_name": "WebFetch", "input": {"url": "https://x.io"}}))
    assert verdict["behavior"] == "deny" and "use the stock clip" in verdict["message"]


class _FakeRegistry:
    def get(self, name):
        return object() if name in {"slow_tool", "fast_tool"} else None


def test_paid_tool_card_says_paid(tmp_path):
    _cache(tmp_path, [{"name": "baze_image", "paid": True, "inputSchema": {}}])
    server = _server(tmp_path, registry=_FakeRegistry())
    seen: dict = {}
    _answer_when_posted(server.inbox, {"decision": "deny"}, peek=seen)
    _call(server, "approve", {"tool_name": "mcp__openmontage__baze_image", "input": {"prompt": "cat"}})
    assert seen["card"]["paid"] is True and "paid" in seen["card"]["title"]


def test_checkpoint_review(tmp_path):
    server = _server(tmp_path)
    _answer_when_posted(server.inbox, {"status": "approved_with_changes", "notes": "shorter hook"})
    assert _text(_call(server, "checkpoint_review", {"stage": "script", "summary": "done"})) == \
        {"status": "approved_with_changes", "notes": "shorter hook"}


def _child(tmp_path):
    script = tmp_path / "child.py"
    script.write_text("import json,sys,time\nname,inp,out=sys.argv[1:]\n"
                      "time.sleep(3.0 if name=='slow_tool' else 0)\n"
                      "open(out,'w').write(json.dumps({'success':True,'data':{'tool':name}}))\n", encoding="utf-8")
    return lambda n, i, r: [sys.executable, str(script), n, str(i), str(r)]


def test_long_tool_call_returns_job_then_result(tmp_path):
    server = _server(tmp_path, registry=_FakeRegistry(), command=_child(tmp_path), wait_s=0.2)
    first = _text(_call(server, "slow_tool", {}))
    assert first["status"] == "running" and first["job_id"]
    done = _text(_call(server, "tool_job", {"job_id": first["job_id"], "wait_seconds": 20}))
    assert done["success"] is True and done["data"] == {"tool": "slow_tool"}
    again = _text(_call(server, "tool_job", {"job_id": first["job_id"], "cancel": True}))
    assert again["status"] == "already_finished" and again["result"]["success"] is True
    assert _call(server, "nope", {})["isError"] is True


def test_client_cancel_stops_the_call(tmp_path):
    server = _server(tmp_path, registry=_FakeRegistry(), command=_child(tmp_path), wait_s=30)
    out: dict = {}
    server._requests.setdefault(7, threading.Event())
    thread = threading.Thread(target=lambda: out.update(_call(server, "slow_tool", {}, msg_id=7)))
    thread.start()
    time.sleep(0.8)
    server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 7}})
    thread.join(15)
    assert not thread.is_alive()
    assert _text(out)["success"] is False  # stopped, not left running


def test_cancel_before_start_never_starts(tmp_path):
    from desktop.mcp_server import Call

    server = _server(tmp_path, command=_child(tmp_path))
    call = Call("slow_tool", server._work)
    call.cancel()
    server._run(call, {})
    assert call.proc is None and call.result["success"] is False


def test_tool_call_dict_results(monkeypatch):
    import desktop.tool_call as tc

    class Tool:
        input_schema = {"required": ["input_path"]}

        def check_dependencies(self):
            return None

        def execute(self, inputs):
            return {"success": False, "error": "nope"}

    class Reg:
        def discover(self):
            pass

        def get(self, name):
            return Tool()

    monkeypatch.setattr("tools.tool_registry.registry", Reg())
    missing = tc.run("x", {})
    assert missing["success"] is False and "input_path" in missing["error"]
    assert tc.run("x", {"input_path": "a"}) == {"success": False, "error": "nope"}


# ---------------------------------------------------------------- runner pieces
def test_build_command_flags_and_prompt_after_dashdash(tmp_path):
    session = ProjectSession("demo-film", tmp_path)
    settings = ap.write_settings(tmp_path / "settings.json", REPO, tmp_path)
    cmd = session.build_command(["claude"], "-starts with a dash", settings, Limits(budget_usd=2.5), "sonnet")
    assert cmd[-2:] == ["--", "-starts with a dash"]
    assert cmd[cmd.index("--permission-mode") + 1] == "default"
    assert cmd[cmd.index("--permission-prompt-tool") + 1] == APPROVE_TOOL
    assert "--strict-mcp-config" in cmd and "--session-id" in cmd
    assert cmd[cmd.index("--max-budget-usd") + 1] == "2.50"
    assert "--dangerously-skip-permissions" not in cmd and "bypassPermissions" not in cmd
    session.save_meta(started=True)
    assert "--resume" in session.build_command(["claude"], "next", settings, Limits(), None)
    config = json.loads((session.dir / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["openmontage"]
    assert config["env"]["DESKTOP_PROJECT"] == "demo-film"


def test_find_claude_never_returns_a_cmd(tmp_path, monkeypatch):
    launcher = tmp_path / "claude.cmd"
    launcher.write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("shutil.which", lambda name: str(launcher) if name == "claude" else None)
    assert find_claude() is None
    cli = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("", encoding="utf-8")
    monkeypatch.setattr("shutil.which", lambda name: str(launcher) if name == "claude" else "node.exe")
    assert find_claude() == ["node.exe", str(cli)]


def test_clean_env_strips_keys_and_overrides():
    env = clean_env({"PATH": "x", "BAZE_API_KEY": "secret", "FAL_KEY": "s", "ANTHROPIC_API_KEY": "s",
                     "ANTHROPIC_BASE_URL": "u", "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "HOME": "h",
                     "FLOWKIT_API_KEY": "s", "GITHUB_TOKEN": "s", "DB_PASSWORD": "s", "CLAUDE_CODE_OAUTH_TOKEN": "keep"})
    for gone in ("BAZE_API_KEY", "FAL_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDECODE",
                 "CLAUDE_CODE_ENTRYPOINT", "FLOWKIT_API_KEY", "GITHUB_TOKEN", "DB_PASSWORD"):
        assert gone not in env
    assert env["HOME"] == "h" and env["CLAUDE_CODE_OAUTH_TOKEN"] == "keep"


def test_toolcache_build_runs_in_a_child(tmp_path):
    from desktop import toolcache

    assert toolcache.build_command(tmp_path / "t.json", "py")[:3] == ["py", "-m", "desktop.toolcache"]


def test_project_id_validation(tmp_path):
    with pytest.raises(ValueError):
        ProjectSession("../evil", tmp_path)


def test_events_index_and_atomic_meta(tmp_path):
    session = ProjectSession("demo-film", tmp_path)
    for i in range(5):
        session.log({"kind": "text", "text": f"m{i}"})
    assert [e["text"] for e in session.events(3)] == ["m3", "m4"]
    assert ProjectSession("demo-film", tmp_path).events(4)[0]["n"] == 5  # a new reader indexes the file
    session.log({"kind": "tool", "input": "x" * 200_000})
    assert len(session.events_path.read_text(encoding="utf-8").splitlines()[-1]) < 70_000
    session.save_meta(session_id="s", started=True)
    assert session.meta() == {"session_id": "s", "started": True}


def test_normalize_stream_events():
    assert normalize({"type": "system", "subtype": "init", "session_id": "s", "mcp_servers": [
        {"name": "openmontage", "status": "connected"}]})[0]["mcp"] == {"openmontage": "connected"}
    tool, text = normalize({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}, {"type": "text", "text": "hi"}]}})
    assert tool["kind"] == "tool" and text["text"] == "hi"
    res = normalize({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "ok"}]}]}})[0]
    assert res == {"kind": "tool_result", "id": "t1", "is_error": False, "text": "ok"}
    sub = normalize({"type": "assistant", "parent_tool_use_id": "t9", "message": {"content": [
        {"type": "text", "text": "inner"}]}})[0]
    assert sub["sub"] is True


def test_instance_lock(tmp_path):
    first = InstanceLock(tmp_path / "worker.lock")
    with pytest.raises(RuntimeError):
        InstanceLock(tmp_path / "worker.lock")
    first.release()
    InstanceLock(tmp_path / "worker.lock").release()


# ---------------------------------------------------------------- worker, with a fake claude
FAKE_CLAUDE = r'''
import json, os, sys, time
args = sys.argv[1:]
prompt = args[args.index("--") + 1]
def emit(o): print(json.dumps(o), flush=True)
if "--resume" in args and "lost" in prompt and "fresh one" not in prompt:
    print("No conversation found with session ID: " + args[args.index("--resume") + 1], flush=True)
    emit({"type": "result", "subtype": "error_during_execution", "is_error": True, "total_cost_usd": 0,
          "errors": ["No conversation found with session ID: x"]})
    sys.exit(1)
if "env" in prompt:
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "BAZE=" + str("BAZE_API_KEY" in os.environ)}]}})
if "slow" in prompt:
    time.sleep(30)
emit({"type": "system", "subtype": "init", "session_id": "sess-1", "mcp_servers": [{"name": "openmontage", "status": "connected"}]})
emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "echo: " + prompt[-40:]}]}})
if "fail" in prompt:
    sys.exit(3)
if "limit" in prompt:
    emit({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "You've hit your usage limit - resets 5pm"})
    sys.exit(1)
total = float(os.environ.get("FAKE_TOTAL", "0.01"))
emit({"type": "result", "subtype": "success", "is_error": False, "result": "ok", "total_cost_usd": total, "session_id": "sess-1"})
'''


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A fake `claude`, run through python directly."""
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE_CLAUDE, encoding="utf-8")
    monkeypatch.setattr("desktop.toolcache.refresh", lambda *a, **k: None)
    (tmp_path / "tools.json").write_text(json.dumps({"built": time.time(), "tools": []}), encoding="utf-8")
    return [sys.executable, str(script)]


def _worker(tmp_path, claude):
    return Worker(tmp_path, limits=Limits(budget_usd=None, stop_grace_s=0), claude=claude)


def _last(session):
    return [e for e in session.events() if e["kind"] == "status"][-1]


def test_worker_runs_turn_settles_and_counts_cost(tmp_path, fake_claude, monkeypatch):
    worker = _worker(tmp_path, fake_claude)
    session = ProjectSession("demo-film", tmp_path)
    turn = worker.submit(session, "hello")
    with pytest.raises(RuntimeError):
        worker.submit(session, "again")  # one turn per project at a time
    assert turn.done.wait(60)
    assert _last(session)["status"] == "done" and _last(session)["cost_usd"] == 0.01
    assert session.meta()["session_id"] == "sess-1" and session.meta()["started"] is True
    monkeypatch.setenv("FAKE_TOTAL", "0.025")  # Claude Code reports the conversation's running total
    assert worker.submit(session, "next").done.wait(60)
    assert _last(session)["cost_usd"] == 0.015
    assert worker.submit(session, "please fail").done.wait(60)
    assert _last(session)["status"] == "failed" and "code 3" in _last(session)["error"]
    assert worker.submit(session, "limit").done.wait(60)
    assert _last(session)["status"] == "rate_limited"
    worker.shutdown()


def test_worker_never_passes_provider_keys(tmp_path, fake_claude, monkeypatch):
    monkeypatch.setenv("BAZE_API_KEY", "secret")
    worker = _worker(tmp_path, fake_claude)
    session = ProjectSession("demo-film", tmp_path)
    assert worker.submit(session, "env check").done.wait(60)
    assert any(e.get("text") == "BAZE=False" for e in session.events())
    worker.shutdown()


def test_lost_conversation_starts_fresh_once(tmp_path, fake_claude):
    worker = _worker(tmp_path, fake_claude)
    session = ProjectSession("demo-film", tmp_path)
    session.save_meta(session_id="gone", started=True)
    assert worker.submit(session, "lost thread").done.wait(60)
    assert any(e.get("subtype") == "fresh_session" for e in session.events())
    assert _last(session)["status"] == "done"
    worker.shutdown()


def test_cancel_queued_and_running(tmp_path, fake_claude):
    worker = _worker(tmp_path, fake_claude)
    a, b = ProjectSession("film-a", tmp_path), ProjectSession("film-b", tmp_path)
    running = worker.submit(a, "slow one")
    queued = worker.submit(b, "waits")
    assert worker.cancel("film-b") and queued.done.is_set()
    time.sleep(1.5)
    start = time.monotonic()
    assert worker.cancel("film-a")
    assert running.done.wait(30) and time.monotonic() - start < 20
    assert _last(a)["status"] == "cancelled" and _last(b)["status"] == "cancelled"
    worker.shutdown()
    with pytest.raises(RuntimeError):
        worker.submit(a, "after shutdown")


def test_recover_marks_open_turns_and_clears_cards(tmp_path, fake_claude):
    session = ProjectSession("demo-film", tmp_path)
    session.log({"kind": "status", "status": "running", "turn": "t1"})
    session.inbox.post("question", {"question": "left over"})
    worker = _worker(tmp_path, fake_claude)
    assert _last(session)["status"] == "interrupted" and session.inbox.pending() == []
    worker.shutdown()


# ---------------------------------------------------------------- HTTP app
def test_http_app_guards_and_turn(tmp_path, fake_claude, monkeypatch):
    from fastapi.testclient import TestClient

    import desktop.server as srv

    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True, "message": None})
    monkeypatch.setattr(srv.Registry, "projects", lambda self: [])
    worker = _worker(tmp_path, fake_claude)
    client = TestClient(srv.create_app(tmp_path, worker=worker), base_url="http://127.0.0.1")
    h = {"X-OpenMontage": "1"}
    assert client.get("/").status_code == 200
    assert client.post("/api/projects/demo-film/send", json={"text": "hi"}).status_code == 403  # no header
    assert TestClient(client.app, base_url="http://evil.example").get("/api/projects").status_code == 400
    assert client.post("/api/projects/demo-film/answer/0123456789abcdef", json={"decision": "allow"},
                       headers=h).status_code == 404
    session = ProjectSession("demo-film", tmp_path)
    q = session.inbox.post("question", {"question": "Q"})
    p = session.inbox.post("permission", {"tool_name": "Bash", "card": {"can_always": False}})
    assert client.post(f"/api/projects/demo-film/answer/{q}", json={"text": ""}, headers=h).status_code == 400
    assert client.post(f"/api/projects/demo-film/answer/{p}", json={"decision": "always"}, headers=h).status_code == 400
    assert client.post(f"/api/projects/demo-film/answer/{p}", json={"decision": "allow"}, headers=h).status_code == 200
    assert client.post(f"/api/projects/demo-film/answer/{p}", json={"decision": "deny"}, headers=h).status_code == 409
    session.inbox.clear()
    assert client.post("/api/projects/demo-film/send", json={"text": "hi"}, headers=h).json()["ok"] is True
    for _ in range(200):
        events = client.get("/api/projects/demo-film/events").json()
        if events and events[-1].get("status") == "done":
            break
        time.sleep(0.1)
    assert events[-1]["status"] == "done" and any(e["kind"] == "text" for e in events)
    assert client.get("/api/projects/demo-film/events", params={"after": len(events)}).json() == []
    worker.shutdown()
