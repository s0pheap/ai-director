"""The programs bundled in AI Director Setup (<install folder>\\runtime) go first on PATH."""

import os
from pathlib import Path

from desktop import RUNTIME_PARTS, runtime_dir, use_runtime


def test_bundled_folders_go_first_once(tmp_path: Path) -> None:
    for part in ("node", "ffmpeg/bin", "git/cmd"):
        (tmp_path / part).mkdir(parents=True)
    env = {"PATH": os.pathsep.join([str(tmp_path / "node"), r"C:\Windows\system32"])}

    added = use_runtime(tmp_path, env)

    assert added == [str(tmp_path / "node"), str(tmp_path / "ffmpeg/bin"), str(tmp_path / "git/cmd")]
    parts = env["PATH"].split(os.pathsep)
    assert parts[:3] == added
    assert parts.count(str(tmp_path / "node")) == 1
    assert parts[-1] == r"C:\Windows\system32"


def test_no_runtime_leaves_path_alone(tmp_path: Path) -> None:
    env = {"PATH": "a" + os.pathsep + "b"}
    assert use_runtime(tmp_path / "missing", env) == []
    assert env["PATH"] == "a" + os.pathsep + "b"


def test_override_and_default_location(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENMONTAGE_RUNTIME", str(tmp_path))
    assert runtime_dir() == tmp_path
    monkeypatch.delenv("OPENMONTAGE_RUNTIME")
    assert runtime_dir().name == "runtime"
    assert "git/bin" in RUNTIME_PARTS  # sh.exe for Lemo-Opuscar's setup
