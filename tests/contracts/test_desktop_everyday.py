"""Everyday shell commands run without a card; anything risky or unreadable still asks.

Also: claude starts with a hidden console on Windows (no terminal popping up while the app runs).
"""

from __future__ import annotations

import subprocess

import pytest

from desktop import approvals, proc


def ps(command: str) -> dict:
    return {"tool_name": "PowerShell", "input": {"command": command}}


@pytest.mark.parametrize("command", [
    # real commands from a production that used to stop and ask
    '$d="projects/reel/assets/video/source"; ffprobe -v error -show_entries format=duration "$d/a.mp4"',
    '$m="projects/reel/assets/music"; ffmpeg -v error -y -ss 16.28 -t 62 -i "$m/opt.mp3" -ar 48000 "$m/bed.wav"; "music ok"',
    '$env:PYTHONPATH = (Get-Location).Path; python projects/reel/scripts/write_idea.py',
    '$t="$env:TEMP\\om_strip"; New-Item -ItemType Directory -Force $t | Out-Null',
    'python -c "import json; print(json.dumps({\'a\': 1}))"',          # braces inside quotes are text
    '$ids = "tw4jkyfY4HE","CT9p9nj34FQ"; python -I projects/reel/scripts/fetch.py',
    'python scripts/scaffold.py reel; Get-ChildItem projects/reel | Select Name',
    'cd remotion-composer && npx remotion render Main out.mp4',
    'npm run build',
    'git status',
    ".venv/Scripts/python.exe -m pytest tests -q",
])
def test_everyday_commands_run_without_a_card(command):
    assert approvals.everyday(ps(command)), command
    assert approvals.everyday({"tool_name": "Bash", "input": {"command": command}}) or "$" in command


@pytest.mark.parametrize("command", [
    "python -m pip install yt-dlp",                                   # installs
    "npm install left-pad",
    "npx some-package",
    '$d = "x"; Remove-Item -Recurse $d',                              # deletes
    "rm -rf projects/reel",
    "curl https://example.com -o x.sh",                               # internet
    "git push",                                                       # git changes
    "git checkout -- .",
    '$x = Remove-Item foo',                                           # a command hidden as a value
    '$x = (Remove-Item foo)',
    'foreach ($i in "a","b") { python x.py $i }',                     # a loop can run anything
    'Get-ChildItem | ForEach-Object { Remove-Item $_ }',
    'python x.py $(whoami)',                                          # hidden steps
    "echo hi > C:/Windows/x.txt",                                     # writes a file
    "python -c \"open('.env').read()\"",                              # API keys
    "Get-Content $env:LOCALAPPDATA/OpenMontageDesktop/secrets.env",
    "powershell -c whoami",                                           # another shell
    "& $prog --version",                                              # a variable as the program
    "yt-dlp -f best https://youtu.be/x",                              # not an everyday program
    "",
])
def test_risky_or_unknown_commands_still_ask(command):
    assert not approvals.everyday(ps(command)), command


def test_only_shell_tools():
    assert not approvals.everyday({"tool_name": "Write", "input": {"command": "python x.py"}})


@pytest.mark.skipif(not hasattr(subprocess, "CREATE_NO_WINDOW"), reason="Windows only")
def test_claude_starts_without_a_console_window():
    flags = proc.popen_kwargs()["creationflags"]
    assert flags & subprocess.CREATE_NO_WINDOW and flags & subprocess.CREATE_NEW_PROCESS_GROUP
