"""Desktop Settings / Setup: .env.example reader, app-kept keys, app settings, routes."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from desktop import appsettings, envspec, secrets
from desktop import approvals as ap

EXAMPLE = """\
# ---- Image gateway ----
# FLUX images and more. Get a key: https://fal.ai/dashboard/keys
FAL_KEY=
# Alias for FAL_KEY
# FAL_AI_API_KEY=

# --- Local ---
# Set to "true" to enable local video
VIDEO_GEN_LOCAL_ENABLED=false
MINIMAX_REGION=global   # Optional: global or cn
GOOGLE_APPLICATION_CREDENTIALS=
"""


@pytest.fixture
def example(tmp_path):
    path = tmp_path / ".env.example"
    path.write_text(EXAMPLE, encoding="utf-8")
    return path


def test_envspec_sections_fields_kinds(example):
    sections = envspec.sections(example)
    assert [s["title"] for s in sections] == ["Image gateway", "Local"]
    fal = sections[0]["fields"][0]
    assert fal["key"] == "FAL_KEY" and fal["kind"] == "secret"
    assert "https://fal.ai/dashboard/keys" in sections[0]["help"]  # the section's first comment
    alias = sections[0]["fields"][1]
    assert alias["key"] == "FAL_AI_API_KEY" and alias["optional"] and "Alias" in alias["help"]
    f = envspec.fields(example)
    assert f["VIDEO_GEN_LOCAL_ENABLED"]["kind"] == "bool"
    assert f["MINIMAX_REGION"]["default"] == "global" and "Optional" in f["MINIMAX_REGION"]["help"]
    assert f["GOOGLE_APPLICATION_CREDENTIALS"]["kind"] == "path"


def test_envspec_real_file_has_baze():
    assert "BAZE_API_KEY" in envspec.keys()


def test_secrets_write_status_apply(tmp_path):
    allowed = {"FAL_KEY", "MINIMAX_REGION"}
    secrets.write({"FAL_KEY": "sk-abcdefghijkl1234", "MINIMAX_REGION": "cn"}, allowed, tmp_path)
    assert secrets.read(tmp_path) == {"FAL_KEY": "sk-abcdefghijkl1234", "MINIMAX_REGION": "cn"}
    status = secrets.status({"FAL_KEY": {"kind": "secret"}, "MINIMAX_REGION": {"kind": "text"}, "X_KEY": {}}, tmp_path)
    assert status["FAL_KEY"] == {"set": True, "hint": "…1234"}  # never the value
    assert "abcdef" not in json.dumps(status)
    assert status["MINIMAX_REGION"] == {"set": True, "value": "cn"} and status["X_KEY"] == {"set": False}
    env: dict[str, str] = {"FAL_KEY": "stale"}
    assert secrets.apply(env, tmp_path) == 2 and env["FAL_KEY"] == "sk-abcdefghijkl1234"
    secrets.write({"FAL_KEY": None}, allowed, tmp_path)
    assert "FAL_KEY" not in secrets.read(tmp_path)


@pytest.mark.parametrize("changes", [{"NOT_LISTED": "x"}, {"FAL_KEY": "a\nB=c"}, {"FAL_KEY": 5}, {"FAL_KEY": "x" * 5000}])
def test_secrets_rejects_bad_input(tmp_path, changes):
    with pytest.raises(secrets.SecretError):
        secrets.write(changes, {"FAL_KEY"}, tmp_path)
    assert secrets.read(tmp_path) == {}


def test_secrets_values_with_spaces_round_trip(tmp_path):
    secrets.write({"FAL_KEY": "a b # c"}, {"FAL_KEY"}, tmp_path)
    assert secrets.read(tmp_path)["FAL_KEY"] == "a b # c"


def test_export_and_import_env(tmp_path):
    repo, state = tmp_path / "repo", tmp_path / "state"
    repo.mkdir()
    (repo / ".env").write_text("# mine\nFAL_KEY=old\nOTHER=keep\n", encoding="utf-8")
    assert secrets.import_env({"FAL_KEY", "MINIMAX_REGION"}, repo, state) == ["FAL_KEY"]  # OTHER isn't a setting
    secrets.write({"FAL_KEY": "new", "MINIMAX_REGION": "cn"}, {"FAL_KEY", "MINIMAX_REGION"}, state)
    secrets.export_env(repo, state)
    text = (repo / ".env").read_text(encoding="utf-8")
    assert "# mine" in text and "OTHER=keep" in text and "FAL_KEY=new" in text and "MINIMAX_REGION=cn" in text
    assert "old" not in text and text.count("FAL_KEY=") == 1


def test_appsettings_defaults_bounds_and_bad_file(tmp_path):
    assert "budget_usd" not in appsettings.load(tmp_path)
    (tmp_path / "app.json").write_text("{broken", encoding="utf-8")
    assert appsettings.load(tmp_path)["stall_min"] == 15
    saved = appsettings.save({"timeout_min": 99999, "model": "sonnet; rm -rf"}, tmp_path)
    assert "budget_usd" not in saved and saved["timeout_min"] == 24 * 60 and saved["model"] == "" and "backlot" not in saved
    with pytest.raises(ValueError):
        appsettings.save({"nope": 1}, tmp_path)
    limits = appsettings.limits(appsettings.save({"timeout_min": 10}, tmp_path))
    assert limits.budget_usd is None and limits.timeout_s == 600
    assert appsettings.server_env(saved)["DESKTOP_PERSON_WAIT_S"] == "600"


@pytest.mark.parametrize("command", [
    "type %LOCALAPPDATA%\\OpenMontageDesktop\\secrets.env",
    "cat ~/AppData/Local/OpenMontageDesktop/app.json",
    "python -c \"print(open('secrets.env').read())\"",
])
def test_key_file_commands_are_secret(command):
    assert ap.risk({"tool_name": "Bash", "input": {"command": command}}) == "secret"


def test_settings_deny_key_file(tmp_path):
    deny = ap.settings(tmp_path, tmp_path / "state", [])["permissions"]["deny"]
    assert "Bash(*secrets.env*)" in deny and "Bash(*OpenMontageDesktop*)" in deny


def test_setup_actions_are_fixed(tmp_path):
    from desktop import setup

    with pytest.raises(ValueError):
        setup.run_action("rm -rf /", tmp_path)
    assert {"install_claude", "claude_login", "python_env", "install_node", "install_ffmpeg",
            "npm_install", "opuscar_install"} <= set(setup._actions(tmp_path))  # noqa: SLF001


def test_settings_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import desktop.server as srv
    from desktop import setup

    class FakeWorker:
        current = None
        refreshed = 0
        applied: list = []

        def refresh_tools(self):
            FakeWorker.refreshed += 1

        def apply_settings(self, **kw):
            FakeWorker.applied.append(kw)

        def busy(self, _):
            return None

        def shutdown(self):
            pass

    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True})
    monkeypatch.setattr(setup, "summary", lambda state: {"ready": True, "checks": []})
    (tmp_path / "tools.json").write_text(json.dumps({"built": 1, "tools": [], "all": [
        {"name": "baze_image", "needs_env": ["BAZE_API_KEY"], "available": False, "capability": "image_generation"}]}))
    client = TestClient(srv.create_app(tmp_path, worker=FakeWorker()), base_url="http://127.0.0.1")
    h = {"X-OpenMontage": "1"}

    got = client.get("/api/settings").json()
    assert any(f["key"] == "BAZE_API_KEY" for s in got["sections"] for f in s["fields"])
    assert got["status"]["BAZE_API_KEY"] == {"set": False}
    assert client.post("/api/settings/keys", json={"changes": {"BAZE_API_KEY": "zz-secret-value-9876"}}).status_code == 403
    r = client.post("/api/settings/keys", json={"changes": {"BAZE_API_KEY": "zz-secret-value-9876"}}, headers=h)
    assert r.status_code == 200 and r.json()["status"]["BAZE_API_KEY"] == {"set": True, "hint": "…9876"}
    assert FakeWorker.refreshed == 1
    assert "zz-secret" not in client.get("/api/settings").text
    assert client.post("/api/settings/keys", json={"changes": {"PATH": "x"}}, headers=h).status_code == 400
    assert client.post("/api/settings/check", json={"key": "PATH"}, headers=h).status_code == 400
    assert client.post("/api/setup/run", json={"action": "calc"}, headers=h).status_code == 400

    r = client.post("/api/settings/app", json={"timeout_min": 20, "model": "haiku"}, headers=h)
    assert r.json()["app"]["timeout_min"] == 20
    last = FakeWorker.applied[-1]
    assert last["model"] == "haiku" and last["limits"].budget_usd is None and last["limits"].timeout_s == 1200

    tools = client.get("/api/tools").json()
    assert tools["unlocks"]["BAZE_API_KEY"] == [{"name": "baze_image", "available": False}] and tools["total"] == 1
    assert client.get("/api/setup").json()["ready"] is True
    assert client.post("/api/window/show", headers=h).json() == {"ok": False}
    assert client.post("/api/window/attention", json={"text": "x"}, headers=h).json() == {"ok": False}  # no window
    assert os.environ.get("BAZE_API_KEY") != "zz-secret-value-9876"  # the app process never loads keys

    # a .env file a teammate sent, chosen in Settings > Import / export
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF")
    sent = "\n".join([
        "# from the team",
        "BAZE_API_KEY=team-key-1234",
        "VOXCPM_TTS_URL=http://lab.test:8808",
        "VOXCPM_ALIGN_URL=",
        str(tmp_path / "someone-else" / "clip.wav").join(["VOXCPM_REFERENCE_AUDIO_PATH=", ""]),
        "NOT_A_SETTING=1",
    ])
    assert client.post("/api/settings/import", json={"text": sent}).status_code == 403
    r = client.post("/api/settings/import", json={"text": sent}, headers=h).json()
    assert r["imported"] == ["BAZE_API_KEY", "VOXCPM_TTS_URL"]
    assert r["missing_files"] == ["VOXCPM_REFERENCE_AUDIO_PATH"] and r["unknown"] == ["NOT_A_SETTING"]
    assert client.get("/api/settings").json()["status"]["BAZE_API_KEY"] == {"set": True, "hint": "…1234"}
    r = client.post("/api/settings/import", json={"text": f"VOXCPM_REFERENCE_AUDIO_PATH={clip}"}, headers=h).json()
    assert r["imported"] == ["VOXCPM_REFERENCE_AUDIO_PATH"]  # a path that exists on this PC is kept
    assert client.post("/api/settings/import", json={"text": "x" * 300_000}, headers=h).status_code == 400

    # the team voice clip sent with it
    import io
    import wave

    def wav(seconds: float) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            w.writeframes(b"\x00\x00" * int(seconds * 16000))
        return buf.getvalue()

    assert client.get("/api/settings").json()["voice_clip"] is None
    assert client.post("/api/settings/voice-clip", content=wav(9)).status_code == 403
    r = client.post("/api/settings/voice-clip", content=wav(9), headers=h)
    assert r.status_code == 200 and r.json()["voice_clip"] == {"seconds": 9.0}
    assert (tmp_path / "voice" / "reference.wav").read_bytes() == wav(9)
    assert client.get("/api/settings").json()["voice_clip"] == {"seconds": 9.0}
    assert client.post("/api/settings/voice-clip", content=b"not audio", headers=h).status_code == 400
    assert client.post("/api/settings/voice-clip", content=wav(60), headers=h).status_code == 400
    assert (tmp_path / "voice" / "reference.wav").read_bytes() == wav(9)  # a bad upload keeps the clip

    from tools.audio import voxcpm_tts
    monkeypatch.setenv("OPENMONTAGE_DESKTOP_HOME", str(tmp_path))
    assert voxcpm_tts.team_clip() == tmp_path / "voice" / "reference.wav"  # the tool clones what was uploaded

