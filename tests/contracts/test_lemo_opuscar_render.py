"""Contract tests for the Lemo-Opuscar bridge (external style library).

The library is faked in a temp folder and every subprocess call is stubbed,
so the suite needs neither the real install nor Node.

Run: pytest tests/contracts/test_lemo_opuscar_render.py -v
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from tools.base_tool import ToolStatus
from tools.video import lemo_opuscar_render as module
from tools.video.lemo_opuscar_render import LemoOpuscarRender

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def fake_lib(tmp_path, monkeypatch):
    lib = tmp_path / "lemo-opuscar"
    (lib / "core" / "render").mkdir(parents=True)
    (lib / "core" / "tts").mkdir(parents=True)
    for name in ("video.mjs", "still.mjs", "events.mjs", "readcheck.mjs", "mux.sh"):
        (lib / "core" / "render" / name).write_text("// fake", encoding="utf-8")
    (lib / "core" / "tts" / "tts.py").write_text("# fake", encoding="utf-8")
    for slug, meta in {
        "chalkboard": {"en": "Chalkboard", "category_en": "Sketch & Board", "uses": ["Lessons", "Myth-busting"],
                       "line": "Chalk writes a claim.", "dur": 49.3},
        "neon-tubes": {"en": "Neon Tubes", "category_en": "Light", "uses": ["Launches"], "needs": []},
    }.items():
        folder = lib / "styles" / slug
        folder.mkdir(parents=True)
        (folder / "style.json").write_text(json.dumps({"slug": slug, **meta}), encoding="utf-8")
        (folder / "STYLE.md").write_text("# style", encoding="utf-8")
    for doc in ("AGENTS.md", "DIRECTOR.md", "TECHNIQUE.md"):
        (lib / doc).write_text("# doc", encoding="utf-8")
    monkeypatch.setenv(module.ENV_VAR, str(lib))
    monkeypatch.setattr(module.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    return lib


@pytest.fixture
def project(tmp_path):
    proj = tmp_path / "projects" / "demo" / "opuscar"
    proj.mkdir(parents=True)
    (proj / "index.html").write_text("<script>window.READY=true</script>", encoding="utf-8")
    return proj


class FakeRun:
    """Records commands; creates the file named by --out (or mux's 3rd arg)."""

    def __init__(self, returncode=0):
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if self.returncode == 0:
            if "--out" in cmd:
                out = Path(cmd[cmd.index("--out") + 1])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"mp4")
            elif str(cmd[1]).endswith("mux.sh"):
                Path(cmd[4]).write_bytes(b"mastered")
        return subprocess.CompletedProcess(cmd, self.returncode, stdout="ok", stderr="")


def test_unavailable_without_library(tmp_path, monkeypatch):
    monkeypatch.setenv(module.ENV_VAR, str(tmp_path / "missing"))
    tool = LemoOpuscarRender()
    assert tool.get_status() == ToolStatus.UNAVAILABLE
    result = tool.execute({"operation": "list_styles"})
    assert not result.success
    assert "not found" in result.error


def test_registry_discovers_tool():
    from tools.tool_registry import registry

    registry.discover()
    tool = registry.get("lemo_opuscar_render")
    assert tool is not None
    assert tool.provider == "lemo_opuscar"
    assert tool.agent_skills == []


def test_list_styles_reads_catalog_and_filters(fake_lib):
    blank = fake_lib / "styles" / "_template"  # the library's blank style is not listed
    blank.mkdir(parents=True)
    (blank / "style.json").write_text(json.dumps({"slug": "my-style", "en": "My style"}), encoding="utf-8")
    tool = LemoOpuscarRender()
    all_styles = tool.execute({"operation": "list_styles"})
    assert all_styles.success
    assert [s["slug"] for s in all_styles.data["styles"]] == ["chalkboard", "neon-tubes"]
    lessons = tool.execute({"operation": "list_styles", "query": "lessons"})
    assert [s["slug"] for s in lessons.data["styles"]] == ["chalkboard"]
    light = tool.execute({"operation": "list_styles", "category": "light"})
    assert [s["slug"] for s in light.data["styles"]] == ["neon-tubes"]


def test_style_info_points_at_docs_in_place(fake_lib):
    result = LemoOpuscarRender().execute({"operation": "style_info", "style": "chalkboard"})
    assert result.success
    read_first = [Path(p) for p in result.data["read_first"]]
    assert read_first == [fake_lib / "AGENTS.md", fake_lib / "DIRECTOR.md", fake_lib / "styles/chalkboard/STYLE.md"]
    assert all(str(p).startswith(str(fake_lib)) for p in read_first)


def test_style_info_unknown_style_suggests(fake_lib):
    result = LemoOpuscarRender().execute({"operation": "style_info", "style": "chalk"})
    assert not result.success
    assert "chalkboard" in result.error


def test_render_without_audio(fake_lib, project, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(module.subprocess, "run", fake)
    out = project / "out" / "film.mp4"
    result = LemoOpuscarRender().execute({"operation": "render", "project_dir": str(project),
                                          "output_path": str(out), "fps": 30, "size": "1080x1920"})
    assert result.success, result.error
    cmd = fake.calls[0]
    assert cmd[0] == "node" and cmd[1].endswith("video.mjs")
    assert cmd[cmd.index("--fps") + 1] == "30"
    assert cmd[cmd.index("--size") + 1] == "1080x1920"
    assert result.data["render_runtime"] == "opuscar"
    assert result.data["mastered"] is False
    assert out.is_file()


def test_render_with_audio_muxes(fake_lib, project, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(module.subprocess, "run", fake)
    monkeypatch.setattr(module, "find_sh", lambda: "sh")
    mix = project / "out" / "mix.wav"
    mix.parent.mkdir(parents=True)
    mix.write_bytes(b"wav")
    out = project / "final.mp4"
    result = LemoOpuscarRender().execute({"operation": "render", "project_dir": str(project),
                                          "output_path": str(out), "audio_path": str(mix)})
    assert result.success, result.error
    assert fake.calls[1][1].endswith("mux.sh")
    assert result.data["mastered"] is True
    assert out.read_bytes() == b"mastered"
    assert not (project / "final.picture.mp4").exists()


def test_render_failure_reports_exit(fake_lib, project, monkeypatch):
    monkeypatch.setattr(module.subprocess, "run", FakeRun(returncode=1))
    result = LemoOpuscarRender().execute({"operation": "render", "project_dir": str(project)})
    assert not result.success
    assert "exit 1" in result.error


def test_render_requires_index_html(fake_lib, tmp_path):
    result = LemoOpuscarRender().execute({"operation": "render", "project_dir": str(tmp_path)})
    assert not result.success
    assert "index.html" in result.error


def test_mix_script_must_stay_in_project(fake_lib, project, tmp_path):
    venv = fake_lib / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text("", encoding="utf-8")
    outside = tmp_path / "evil.py"
    outside.write_text("", encoding="utf-8")
    result = LemoOpuscarRender().execute({"operation": "mix", "project_dir": str(project), "script": str(outside)})
    assert not result.success
    assert "inside project_dir" in result.error


def test_video_compose_routes_opuscar(fake_lib, project, monkeypatch):
    from tools.video.video_compose import VideoCompose

    seen = {}

    def fake_execute(self, inputs):
        seen.update(inputs)
        return module.ToolResult(success=True, data={"render_runtime": "opuscar"})

    monkeypatch.setattr(LemoOpuscarRender, "execute", fake_execute)
    result = VideoCompose().execute({
        "operation": "render",
        "edit_decisions": {"version": "1.0", "cuts": [], "render_runtime": "opuscar",
                           "opuscar": {"project_dir": str(project), "style": "chalkboard", "fps": 30}},
        "output_path": str(project / "out.mp4"),
    })
    assert result.success, result.error
    assert seen["project_dir"] == str(project)
    assert seen["fps"] == 30


def test_video_compose_opuscar_needs_project_dir():
    from tools.video.video_compose import VideoCompose

    result = VideoCompose().execute({
        "operation": "render",
        "edit_decisions": {"version": "1.0", "cuts": [], "render_runtime": "opuscar"},
    })
    assert not result.success
    assert "opuscar.project_dir" in result.error


@pytest.mark.parametrize("schema", ["edit_decisions", "proposal_packet", "final_review"])
def test_schemas_accept_opuscar_runtime(schema):
    text = (REPO_ROOT / "schemas" / "artifacts" / f"{schema}.schema.json").read_text(encoding="utf-8")
    assert '"opuscar"' in text


def test_edit_decisions_opuscar_block_validates():
    schema = json.loads((REPO_ROOT / "schemas/artifacts/edit_decisions.schema.json").read_text(encoding="utf-8"))
    block = schema["properties"]["opuscar"]
    jsonschema.validate({"project_dir": "projects/x/opuscar", "style": "chalkboard", "fps": 24}, block)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"style": "chalkboard"}, block)


def test_no_library_docs_vendored():
    """Licence boundary: CC BY-NC library docs must never be copied into this repo."""
    assert not (REPO_ROOT / "lemo-opuscar").exists()
    assert not list((REPO_ROOT / "styles").glob("*/STYLE.md"))
    for path in REPO_ROOT.glob("**/DIRECTOR.md"):
        if "node_modules" in path.parts:
            continue
        assert "Directing a Lemo-Opuscar film" not in path.read_text(encoding="utf-8", errors="ignore"), path
