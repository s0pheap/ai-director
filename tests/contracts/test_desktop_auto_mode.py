"""Auto mode: the agent runs commands without a card, except the risky ones (or none, in full auto)."""

from __future__ import annotations

import json

import pytest

from desktop import appsettings
from desktop.approvals import auto_allows
from desktop.inbox import Inbox
from desktop.mcp_server import Server


def bash(command: str) -> dict:
    return {"tool_name": "Bash", "input": {"command": command}}


@pytest.mark.parametrize("command", [
    "whoami /all",
    "pip install rich",
    "npm install left-pad",
    "curl -L https://example.com/clip.mp4 -o clip.mp4",
    "magick in.png -resize 50% out.png",
    "Get-Process | Select-Object -First 3",
])
def test_auto_runs_ordinary_commands(command):
    assert auto_allows(bash(command), "auto")
    assert not auto_allows(bash(command), "ask")


@pytest.mark.parametrize("command", [
    "rm -rf projects/old",
    "Remove-Item -Recurse build",
    "git push origin main",
    "git reset --hard HEAD~3",
    "reg add HKCU\\Software\\X /v Y /d 1",
    "shutdown /s /t 0",
    "echo $(cat secrets.txt)",
])
def test_auto_still_asks_before_risky_commands(command):
    assert not auto_allows(bash(command), "auto")
    assert auto_allows(bash(command), "full")


def test_paid_steps_ask_in_auto_not_in_full():
    call = {"tool_name": "mcp__openmontage__baze_image", "input": {"prompt": "x"}}
    assert not auto_allows(call, "auto", paid=True)
    assert auto_allows(call, "auto", paid=False)
    assert auto_allows(call, "full", paid=True)
    assert not auto_allows(bash("ls"), "nonsense")


def test_the_setting(tmp_path):
    assert appsettings.load(tmp_path)["approvals"] == "ask"
    assert appsettings.save({"approvals": "auto"}, tmp_path)["approvals"] == "auto"
    assert appsettings.save({"approvals": "everything"}, tmp_path)["approvals"] == "ask"  # unknown: the safe one
    field = next(f for f in appsettings.describe() if f["name"] == "approvals")
    assert [c["value"] for c in field["choices"]] == ["ask", "auto", "full"]


def _approve(server: Server, request: dict) -> dict:
    out = server.approve({"tool_name": request["tool_name"], "input": request["input"]})
    return json.loads(out["content"][0]["text"])


def test_the_approval_check_reads_the_mode_on_every_request(tmp_path):
    mode = {"now": "auto"}
    server = Server(inbox=Inbox(tmp_path / "inbox"), approval_mode=lambda: mode["now"])
    server.person_wait_s = 0.2
    assert _approve(server, bash("whoami /all"))["behavior"] == "allow"
    assert server.inbox.pending() == []
    # still a card in auto (nobody answers here: denied after the wait)
    assert _approve(server, bash("rm -rf projects/old"))["behavior"] == "deny"
    mode["now"] = "full"
    assert _approve(server, bash("rm -rf projects/old"))["behavior"] == "allow"
    # secrets: refused in every mode
    verdict = _approve(server, bash("type .env"))
    assert verdict["behavior"] == "deny" and ".env" in verdict["message"]
    mode["now"] = "ask"
    assert _approve(server, bash("whoami /all"))["behavior"] == "deny"  # a card nobody answered


def test_unreadable_mode_means_ask(tmp_path):
    def broken():
        raise OSError("app.json locked")
    server = Server(inbox=Inbox(tmp_path / "inbox"), approval_mode=broken)
    server.person_wait_s = 0.2
    assert _approve(server, bash("whoami /all"))["behavior"] == "deny"
