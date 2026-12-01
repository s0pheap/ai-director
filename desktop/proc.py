"""Process-tree control for Claude Code turns (Windows first).

On Windows a turn's ``claude`` process is started *suspended* in its own process
group, put into a Job Object with KILL_ON_JOB_CLOSE (and below-normal priority),
then resumed. Stopping the turn terminates the job, which ends everything it
started: the MCP server, tool child processes, ffmpeg, node, headless browsers;
even grandchildren whose parent already exited. A render also can't freeze the
PC, because every process in the job runs below normal priority.

Elsewhere the process leads its own session and is ended with ``killpg``.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading

WINDOWS = sys.platform == "win32"

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _CREATE_SUSPENDED = 0x00000004
    _KILL_ON_JOB_CLOSE = 0x00002000
    _LIMIT_PRIORITY_CLASS = 0x00000020
    _BELOW_NORMAL = 0x00004000
    _EXTENDED_LIMIT_INFORMATION = 9
    _THREAD_TERMINATE = 0x0001

    class _IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _BASIC(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _EXTENDED(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BASIC), ("IoInfo", _IO),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.OpenThread.restype = wintypes.HANDLE
    _k32.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.CancelSynchronousIo.restype = wintypes.BOOL
    _k32.CancelSynchronousIo.argtypes = (wintypes.HANDLE,)
    _ntdll.NtResumeProcess.restype = ctypes.c_long
    _ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)


def popen_kwargs() -> dict:
    """Own process group; on Windows also suspended until ``contain`` resumes it, and with a hidden
    console: the app runs without one (pythonw), so Windows would otherwise open a console window
    for claude, and every program it starts (bash, python, ffmpeg...) shares that hidden one."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | _CREATE_SUSPENDED
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {"start_new_session": True}


def contain(proc: subprocess.Popen, low_priority: bool = True) -> int | None:
    """Put ``proc`` in a kill-on-close Job Object and resume it. Returns the job handle (Windows)
    or None. The process is resumed either way, so it never stays suspended."""
    if not WINDOWS:
        return None
    process = int(proc._handle)  # noqa: SLF001 - the Popen handle is the documented way in
    job = _k32.CreateJobObjectW(None, None)
    if job:
        info = _EXTENDED()
        flags = _KILL_ON_JOB_CLOSE
        if low_priority:
            info.BasicLimitInformation.PriorityClass = _BELOW_NORMAL
            flags |= _LIMIT_PRIORITY_CLASS
        info.BasicLimitInformation.LimitFlags = flags
        ok = _k32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info))
        if not ok and low_priority:  # some systems refuse the priority limit: keep kill-on-close
            info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
            info.BasicLimitInformation.PriorityClass = 0
            ok = _k32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info),
                                              ctypes.sizeof(info))
        if not ok or not _k32.AssignProcessToJobObject(job, process):
            _k32.CloseHandle(job)
            job = None
    _ntdll.NtResumeProcess(process)
    return job or None


def terminate(job: int | None) -> None:
    if WINDOWS and job:
        _k32.TerminateJobObject(job, 1)


def close(job: int | None) -> None:
    """Close the job handle: with kill-on-close, anything still in the job ends now."""
    if WINDOWS and job:
        _k32.CloseHandle(job)


def interrupt(pid: int) -> bool:
    """Ask the group to stop (Ctrl+Break on Windows, SIGTERM elsewhere). False if it could not."""
    if pid <= 1 or pid == os.getpid():
        return False
    try:
        if WINDOWS:
            os.kill(pid, signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def kill_tree(pid: int) -> None:
    """Force-kill ``pid`` and its children (fallback when there is no job handle)."""
    if pid <= 1 or pid == os.getpid():
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)
        return
    for send in (lambda: os.killpg(pid, signal.SIGKILL), lambda: os.kill(pid, signal.SIGKILL)):
        try:
            send()
        except (ProcessLookupError, PermissionError):
            pass


def cancel_blocking_read(thread: threading.Thread) -> None:
    """Abort a reader thread blocked on a pipe that a leftover child still holds (Windows)."""
    if not WINDOWS or thread.native_id is None:
        return
    handle = _k32.OpenThread(_THREAD_TERMINATE, False, thread.native_id)
    if handle:
        try:
            _k32.CancelSynchronousIo(handle)
        finally:
            _k32.CloseHandle(handle)
