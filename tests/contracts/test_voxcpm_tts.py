"""Contract tests for voxcpm_tts (the team's Khmer VoxCPM2 server + forced aligner). No network."""

from __future__ import annotations

import io
import wave

import pytest

from tools.audio import voxcpm_tts as vox
from tools.audio.voxcpm_tts import VoxCPMTTS, join_wavs, split_text
from tools.base_tool import ToolStatus


def make_wav(seconds: float, rate: int = 48000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


class Resp:
    def __init__(self, content=b"", payload=None, status=200, headers=None):
        self.content, self._payload, self.status_code = content, payload, status
        self.ok = status < 400
        self.headers = headers or {}
        self.text = str(payload)

    def json(self):
        return self._payload


HEALTH = {"status": "ok", "models": ["base", "opal", "sopheap"], "default_model": "opal", "sample_rate": 48000}


@pytest.fixture
def server(monkeypatch, tmp_path):
    import requests

    calls: list[dict] = []
    script: list = []  # queued responses for the next posts (else the default answer)

    def post(url, headers=None, timeout=None, **kw):
        calls.append({"url": url, "headers": headers, "timeout": timeout, **kw})
        if script:
            nxt = script.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        if url.endswith("/tts") or url.endswith("/tts/clone"):
            return Resp(make_wav(1.0), headers={"X-Model": "opal", "X-Audio-Duration": "1.000"})
        if url.endswith("/align"):
            return Resp(payload={"text": "x", "duration": 1.0, "num_words": 2, "avg_score": 0.9, "passed": True, "words": [
                {"text": "a", "start": 0.0, "end": 0.5, "actual_start": 0.1, "actual_end": 0.4, "score": 0.95},
                {"text": "b", "start": 0.5, "end": 1.0, "actual_start": 0.6, "actual_end": 0.9, "score": 0.3}]})
        return Resp(status=404, payload={"detail": "nope"})

    def get(url, headers=None, timeout=None):
        calls.append({"url": url, "headers": headers, "get": True})
        return Resp(payload=HEALTH if headers else {"status": "ok"})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(vox, "BACKOFF", (0, 0, 0))
    monkeypatch.setenv(vox.ENV_TTS, "http://lab.test:8808/")
    monkeypatch.setenv(vox.ENV_TTS_KEY, "tts-key")
    monkeypatch.setenv(vox.ENV_ALIGN, "http://lab.test:8809")
    monkeypatch.setenv(vox.ENV_ALIGN_KEY, "align-key")
    monkeypatch.delenv(vox.ENV_TAU, raising=False)
    for name in (vox.ENV_VOICE, vox.ENV_REFERENCE):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENMONTAGE_DESKTOP_HOME", str(tmp_path / "app-data"))  # no team clip unless a test adds one
    VoxCPMTTS._health = None
    return calls, script


def test_split_text_only_over_the_request_limit():
    assert split_text("សួស្តី") == ["សួស្តី"] and split_text("  ") == []
    text = "ក" * 3000 + "។ " + "ខ" * 3000 + "។"
    parts = split_text(text)
    assert len(parts) == 2 and all(len(p) <= vox.MAX_CHARS for p in parts)


def test_join_wavs(tmp_path):
    assert join_wavs([make_wav(1.0), make_wav(0.5)], tmp_path / "a.wav") == pytest.approx(1.5)
    with pytest.raises(ValueError):
        join_wavs([make_wav(1.0), make_wav(1.0, rate=24000)], tmp_path / "b.wav")


def test_status_needs_http_url(monkeypatch, server):
    assert VoxCPMTTS().get_status() == ToolStatus.AVAILABLE
    for bad in ("", "file:///etc/passwd"):
        monkeypatch.setenv(vox.ENV_TTS, bad)
        VoxCPMTTS._health = None
        assert VoxCPMTTS().get_status() == ToolStatus.UNAVAILABLE


def test_generate_sends_key_and_lets_the_server_split(server, tmp_path):
    calls, _ = server
    short = VoxCPMTTS().execute({"text": "សួស្តី។", "output_path": str(tmp_path / "s.wav")})
    assert short.success, short.error
    body = calls[-1]["json"]
    assert calls[-1]["url"] == "http://lab.test:8808/tts" and calls[-1]["headers"] == {"X-API-Key": "tts-key"}
    assert body == {"text": "សួស្តី។", "normalize": True, "split_sentences": False, "model": "sopheap"}  # the team voice
    assert calls[-1]["timeout"] == (5, 300)
    assert short.data["model"] == "opal" and short.cost_usd == 0.0

    long = VoxCPMTTS().execute({"text": "ក" * 300 + "។", "voice": "sopheap", "seed": 7,
                                "output_path": str(tmp_path / "l.wav")})
    body = calls[-1]["json"]
    assert long.success and body["split_sentences"] and body["match_loudness"]
    assert body["model"] == "sopheap" and body["seed"] == 7


def test_alignment_uses_its_own_key_and_actual_times(server, tmp_path, monkeypatch):
    calls, _ = server
    monkeypatch.setenv(vox.ENV_TAU, "0.85")
    text = "ក" * 3000 + "។ " + "ខ" * 3000 + "។"  # two requests: times run on
    r = VoxCPMTTS().execute({"text": text, "align": True, "output_path": str(tmp_path / "n.wav")})
    assert r.success, r.error
    align = [c for c in calls if c["url"].endswith("/align")]
    assert len(align) == 2 and align[0]["headers"] == {"X-API-Key": "align-key"} and align[0]["data"]["tau"] == "0.85"
    a = r.data["alignment"]
    assert [w["actual_start"] for w in a["words"]] == [0.1, 0.6, 1.1, 1.6] and a["passed"] is True
    assert a["avg_score"] == 0.9 and [w["text"] for w in a["low_score_words"]] == ["b", "b"]


def test_no_tau_means_no_pass_mark(server, tmp_path):
    calls, _ = server
    take = tmp_path / "t.wav"
    take.write_bytes(make_wav(1.0))
    r = VoxCPMTTS().execute({"operation": "align", "audio_path": str(take), "text": "x"})
    assert r.success and "tau" not in calls[-1]["data"] and r.data["words"][1]["actual_end"] == 0.9


def test_clone_is_a_form(server, tmp_path):
    calls, _ = server
    clip = tmp_path / "ref.wav"
    clip.write_bytes(make_wav(5.0))
    r = VoxCPMTTS().execute({"operation": "clone", "text": "សួស្តី", "model": "base", "reference_audio": str(clip),
                             "output_path": str(tmp_path / "c.wav")})
    assert r.success, r.error
    call = calls[-1]
    assert call["url"].endswith("/tts/clone") and "json" not in call
    assert call["data"]["denoise"] == "true" and call["data"]["model"] == "base" and call["data"]["split_sentences"] == "false"
    assert "reference_audio" in call["files"]


def test_retries_a_restarting_server_but_not_bad_requests(server, tmp_path):
    import requests

    calls, script = server
    script += [requests.ConnectionError("refused"), Resp(status=503, payload={"detail": "starting"})]
    assert VoxCPMTTS().execute({"text": "x", "output_path": str(tmp_path / "a.wav")}).success
    assert len([c for c in calls if c["url"].endswith("/tts")]) == 3

    script += [Resp(status=401, payload={"detail": "invalid X-API-Key header"})]
    r = VoxCPMTTS().execute({"text": "x", "output_path": str(tmp_path / "b.wav")})
    assert not r.success and "VOXCPM_TTS_API_KEY" in r.error
    n = len(calls)
    script += [Resp(status=422, payload={"detail": [{"loc": ["body", "cfg_value"], "msg": "too big", "type": "x"}]})]
    r = VoxCPMTTS().execute({"text": "x", "cfg_value": 9, "output_path": str(tmp_path / "c.wav")})
    assert not r.success and "cfg_value: too big" in r.error and len(calls) == n + 1


def test_list_models_reads_the_server(server, monkeypatch):
    r = VoxCPMTTS().execute({"operation": "list_models"})
    assert r.success and r.data["models"] == ["base", "opal", "sopheap"] and r.data["default_model"] == "opal"
    monkeypatch.delenv(vox.ENV_TTS_KEY)  # without a key /health says only {"status": "ok"}
    r = VoxCPMTTS().execute({"operation": "list_models"})
    assert not r.success and "VOXCPM_TTS_API_KEY" in r.error


def test_alignment_failure_keeps_the_audio(server, tmp_path, monkeypatch):
    monkeypatch.delenv(vox.ENV_ALIGN)
    r = VoxCPMTTS().execute({"text": "x", "align": True, "output_path": str(tmp_path / "a.wav")})
    assert r.success and "VOXCPM_ALIGN_URL" in r.data["alignment_error"]


def test_free_and_discovered():
    from tools.audio.tts_selector import TTSSelector
    from tools.base_tool import ToolRuntime

    assert VoxCPMTTS.runtime == ToolRuntime.LOCAL  # the desktop app runs it without a paid-step card
    assert "voxcpm_tts" in [t.name for t in TTSSelector()._providers()]


def test_default_voice_and_voice_clip_from_settings(server, tmp_path, monkeypatch):
    calls, _ = server
    clip = tmp_path / "ref.wav"
    clip.write_bytes(make_wav(9.0))
    monkeypatch.setenv(vox.ENV_VOICE, "sopheap")
    monkeypatch.setenv(vox.ENV_REFERENCE, str(clip))
    r = VoxCPMTTS().execute({"text": "សួស្តី", "output_path": str(tmp_path / "a.wav")})
    assert r.success, r.error
    assert calls[-1]["url"].endswith("/tts/clone") and calls[-1]["data"]["model"] == "sopheap"
    assert r.data["operation"] == "clone" and r.data["voice_clip"] == "ref.wav"

    r = VoxCPMTTS().execute({"text": "x", "model": "opal", "use_default_reference": False,
                             "output_path": str(tmp_path / "b.wav")})
    assert calls[-1]["url"].endswith("/tts") and calls[-1]["json"]["model"] == "opal" and r.data["voice_clip"] is None

    monkeypatch.setenv(vox.ENV_REFERENCE, str(tmp_path / "missing.wav"))
    r = VoxCPMTTS().execute({"text": "x", "output_path": str(tmp_path / "c.wav")})
    assert not r.success and "missing.wav" in r.error


def test_team_clip_from_the_setup_is_the_default(server, tmp_path, monkeypatch):
    calls, _ = server
    clip = vox.team_clip()
    clip.parent.mkdir(parents=True)
    clip.write_bytes(make_wav(9.0))
    r = VoxCPMTTS().execute({"text": "x", "output_path": str(tmp_path / "a.wav")})
    assert r.success and calls[-1]["url"].endswith("/tts/clone") and calls[-1]["data"]["model"] == "sopheap"
    monkeypatch.setenv(vox.ENV_REFERENCE, "none")  # a PC can turn cloning off
    VoxCPMTTS().execute({"text": "x", "output_path": str(tmp_path / "b.wav")})
    assert calls[-1]["url"].endswith("/tts")


def test_selector_picks_the_team_voice_first(monkeypatch):
    """tts_selector on auto: VoxCPM2 whenever it is set up; another voice only when asked for or it is not."""
    from tools.audio.tts_selector import TTSSelector

    sel = TTSSelector()
    tools = sel._providers()
    up = {"voxcpm_tts", "elevenlabs_tts"}
    for t in tools:
        monkeypatch.setattr(t, "get_status", lambda name=t.name: ToolStatus.AVAILABLE if name in up else ToolStatus.UNAVAILABLE)
    ctx = sel._prepare_task_context({"text": "Hello there"})
    assert sel._select_best_tool({"text": "Hello"}, tools, ctx)[0].name == "voxcpm_tts"
    assert sel._select_best_tool({"text": "Hello", "preferred_provider": "elevenlabs"}, tools, ctx)[0].name == "elevenlabs_tts"
    up.discard("voxcpm_tts")
    assert sel._select_best_tool({"text": "Hello"}, tools, ctx)[0].name == "elevenlabs_tts"
