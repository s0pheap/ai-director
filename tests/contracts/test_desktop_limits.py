"""The agent's run can't freeze the PC: a memory cap (leaving room) and a CPU ceiling on its job."""

from __future__ import annotations

import subprocess
import sys

import pytest

from desktop import proc

GB = proc.GB


@pytest.mark.parametrize("total_gb, cap_gb", [(4, 2), (8, 5), (16, 12), (32, 24), (64, 48)])
def test_memory_cap_leaves_room(monkeypatch, total_gb, cap_gb):
    monkeypatch.delenv("DESKTOP_JOB_MEMORY_GB", raising=False)
    assert proc.memory_cap(total_gb * GB) == cap_gb * GB


def test_overrides(monkeypatch):
    monkeypatch.setenv("DESKTOP_JOB_MEMORY_GB", "6")
    assert proc.memory_cap(32 * GB) == 6 * GB
    monkeypatch.setenv("DESKTOP_JOB_MEMORY_GB", "0")
    assert proc.memory_cap(32 * GB) == 0          # no cap
    monkeypatch.delenv("DESKTOP_JOB_CPU_PCT", raising=False)
    assert proc.cpu_cap() == proc.JOB_CPU_PCT
    for value, pct in (("70", 70), ("0", 0), ("100", 0), ("junk", proc.JOB_CPU_PCT)):
        monkeypatch.setenv("DESKTOP_JOB_CPU_PCT", value)
        assert proc.cpu_cap() == pct, value
    monkeypatch.delenv("DESKTOP_JOB_MEMORY_GB")
    assert proc.memory_cap(0) == 0                  # memory unknown: no cap rather than a wrong one


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects")
def test_job_stops_a_program_that_wants_too_much_memory(monkeypatch):
    monkeypatch.setenv("DESKTOP_JOB_MEMORY_GB", "1")
    code = ("import sys\ntry:\n    b = bytearray(2 * 1024 ** 3); print('allocated')\n"
            "except MemoryError:\n    print('stopped')")
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, **proc.popen_kwargs())
    job = proc.contain(child)
    try:
        assert child.communicate(timeout=60)[0].decode().strip() == "stopped"
    finally:
        proc.close(job)
