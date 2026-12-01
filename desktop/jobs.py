"""Background jobs the page can follow: installing Lemo-Opuscar, Remotion packages, updating.

A job is a fixed list of steps (program + arguments + folder), run one after another in a thread
with no window (CREATE_NO_WINDOW). The page polls ``status(name)``: running / done / failed, the
step it is on, and the last lines of output, instead of a terminal window. Nothing from a request
reaches a command line except the job's name.

A step may be a Python callable instead of a command: it gets ``say(text)`` for progress lines and
returns nothing, or raises ``JobError`` with a sentence for the person.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Union

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
KEEP_LINES = 40


class JobError(RuntimeError):
    """A step failed in a way the person should read as it is."""


@dataclass
class Step:
    label: str                                   # "Downloading Lemo-Opuscar"
    run: Union[list[str], Callable[[Callable[[str], None]], None]]
    cwd: Path | None = None
    env: dict[str, str] | None = None
    skip: Callable[[], bool] | None = None       # checked when the step is reached
    timeout: float = 3600


@dataclass
class _State:
    title: str
    steps: list[str]
    status: str = "running"                      # running | done | failed
    step: int = 0
    lines: deque = field(default_factory=lambda: deque(maxlen=KEEP_LINES))
    error: str | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None
    result: dict[str, Any] = field(default_factory=dict)


_jobs: dict[str, _State] = {}
_lock = threading.Lock()


def status(name: str) -> dict[str, Any] | None:
    with _lock:
        s = _jobs.get(name)
        if s is None:
            return None
        return {"name": name, "title": s.title, "status": s.status, "steps": list(s.steps), "step": s.step,
                "lines": list(s.lines), "error": s.error, "started": s.started, "finished": s.finished,
                **s.result}


def running(name: str) -> bool:
    with _lock:
        return name in _jobs and _jobs[name].status == "running"


def start(name: str, title: str, steps: list[Step], on_done: Callable[[_State], None] | None = None) -> dict[str, Any]:
    """Start ``steps`` unless the same job is already running; returns its status either way."""
    with _lock:
        if name in _jobs and _jobs[name].status == "running":
            pass
        else:
            state = _State(title, [s.label for s in steps])
            _jobs[name] = state
            threading.Thread(target=_run, args=(state, steps, on_done), name=f"job-{name}", daemon=True).start()
    return status(name) or {}


def _run(state: _State, steps: list[Step], on_done) -> None:
    def say(text: str) -> None:
        for line in str(text).replace("\r", "\n").splitlines():
            if line.strip():
                with _lock:
                    state.lines.append(line.rstrip()[:300])

    try:
        for i, step in enumerate(steps):
            with _lock:
                state.step = i
            if step.skip and step.skip():
                say(f"{step.label}: nothing to do")
                continue
            say(f"== {step.label}")
            if callable(step.run):
                step.run(say)
                continue
            try:
                proc = subprocess.Popen(step.run, cwd=str(step.cwd) if step.cwd else None, env=step.env,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        creationflags=NO_WINDOW)
            except OSError as exc:
                raise JobError(f"{step.label}: could not start {Path(step.run[0]).name} ({exc})") from exc
            deadline = time.monotonic() + step.timeout
            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, b""):
                say(raw.decode("utf-8", "replace"))
                if time.monotonic() > deadline:
                    proc.kill()
                    raise JobError(f"{step.label}: took too long and was stopped")
            if proc.wait() != 0:
                raise JobError(f"{step.label} failed (see the last lines)")
        with _lock:
            state.status, state.step = "done", len(steps)
    except JobError as exc:
        with _lock:
            state.status, state.error = "failed", str(exc)
    except Exception as exc:  # noqa: BLE001 - a job never takes the app down
        with _lock:
            state.status, state.error = "failed", f"{type(exc).__name__}: {exc}"
    finally:
        with _lock:
            state.finished = time.time()
        if on_done:
            try:
                on_done(state)
            except Exception:  # noqa: BLE001
                pass
