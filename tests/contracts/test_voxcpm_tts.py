"""Contract tests for voxcpm_tts (the team's lab VoxCPM2 narration + aligner). No network."""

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
    def __init__(self, content=b"", payload=None, status=200):
        self.content, self._payload, self.status_code = content, payload, status
        self.ok = status < 400
        self.text = str(payload)

    def json(self):
        return self._payload


@pytest.fixture
def server(monkeypatch):
    import requests

    calls: list[dict] = []

    def post(url, timeout=None, **kw):
        calls.append({"url": url, **kw})
        if url.endswith("/tts") or url.endswith("/tts/clone"):
            return Resp(make_wav(1.0))
        if url.endswith("/align"):
            return Resp(payload={"avg_score": 0.9, "passed": True, "words": [{"word": "x", "start": 0.1, "end": 0.4}]})
        return Resp(status=404)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda url, timeout=None: Resp())
    monkeypatch.setenv(vox.ENV_TTS, "http://lab.test:8808/")
    monkeypatch.setenv(vox.ENV_ALIGN, "http://lab.test:8809")
    monkeypatch.setenv(vox.ENV_TAU, "0.42")
    VoxCPMTTS._health = None
    return calls


def test_split_text_khmer_sentences():
    text = "ក" * 300 + "។ " + "ខ" * 300 + "។"
    chunks = split_text(text, limit=400)
    assert len(chunks) == 2 and all(len(c) <= 400 for c in chunks)
    assert split_text("សួស្តី") == ["សួស្តី"] and split_text("  ") == []
    assert all(len(c) <= 100 for c in split_text("ក" * 450, limit=100))


def test_join_wavs(tmp_path):
    out = tmp_path / "a.wav"
    assert join_wavs([make_wav(1.0), make_wav(0.5)], out) == pytest.approx(1.5)
    with pytest.raises(ValueError):
        join_wavs([make_wav(1.0), make_wav(1.0, rate=24000)], tmp_path / "b.wav")


def test_status_needs_url_and_server(monkeypatch, server):
    assert VoxCPMTTS().get_status() == ToolStatus.AVAILABLE
    monkeypatch.delenv(vox.ENV_TTS)
    VoxCPMTTS._health = None
    assert VoxCPMTTS().get_status() == ToolStatus.UNAVAILABLE
    monkeypatch.setenv(vox.ENV_TTS, "file:///etc/passwd")  # only http(s)
    assert VoxCPMTTS().get_status() == ToolStatus.UNAVAILABLE


def test_generate_with_alignment_offsets_chunks(server, tmp_path):
    text = "ក" * 300 + "។ " + "ខ" * 300 + "។"
    r = VoxCPMTTS().execute({"text": text, "align": True, "seed": 7, "output_path": str(tmp_path / "n.wav")})
    assert r.success, r.error
    assert r.data["chunks"] == 2 and r.data["duration_seconds"] == pytest.approx(2.0) and r.cost_usd == 0.0
    tts = [c for c in server if c["url"].endswith("/tts")]
    assert tts[0]["url"] == "http://lab.test:8808/tts"
    assert tts[0]["json"] == {"text": "ក" * 300 + "។", "model": "base", "seed": 7, "normalize": True}
    align = [c for c in server if c["url"].endswith("/align")]
    assert align[0]["data"]["tau"] == "0.42" and "audio" in align[0]["files"]
    words = r.data["alignment"]["words"]
    assert [w["start"] for w in words] == [0.1, 1.1] and r.data["alignment"]["passed"]


def test_clone_sends_reference_form(server, tmp_path):
    clip = tmp_path / "ref.wav"
    clip.write_bytes(make_wav(7.0))
    r = VoxCPMTTS().execute({"operation": "clone", "text": "សួស្តី", "reference_audio": str(clip),
                             "output_path": str(tmp_path / "c.wav")})
    assert r.success, r.error
    call = server[-1]
    assert call["url"].endswith("/tts/clone") and call["data"]["denoise"] == "true"
    assert "reference_audio" in call["files"]
    assert not VoxCPMTTS().execute({"operation": "clone", "text": "x", "reference_audio": str(tmp_path / "no.wav")}).success


def test_align_needs_tau_and_errors(monkeypatch, server, tmp_path):
    take = tmp_path / "t.wav"
    take.write_bytes(make_wav(1.0))
    assert VoxCPMTTS().execute({"operation": "align", "audio_path": str(take), "text": "x"}).data["passed"]
    monkeypatch.delenv(vox.ENV_TAU)
    r = VoxCPMTTS().execute({"operation": "align", "audio_path": str(take), "text": "x"})
    assert not r.success and "VOXCPM_ALIGN_TAU" in r.error
    monkeypatch.delenv(vox.ENV_TTS)
    assert "VOXCPM_TTS_URL" in VoxCPMTTS().execute({"text": "x"}).error


def test_free_and_discovered():
    from tools.audio.tts_selector import TTSSelector
    from tools.base_tool import ToolRuntime

    assert VoxCPMTTS.runtime == ToolRuntime.LOCAL  # the desktop app runs it without a paid-step card
    assert "voxcpm_tts" in [t.name for t in TTSSelector()._providers()]
