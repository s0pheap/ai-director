"""Contract tests for the BAZE API Gateway tools (baze_image, baze_script_review).

Every HTTP call is faked; no key or network is needed.

Run: pytest tests/contracts/test_baze_tools.py -v
"""

from __future__ import annotations

import base64
import json

import pytest

from tools import baze_gateway as baze
from tools.analysis.baze_script_review import BazeScriptReview
from tools.base_tool import ToolStatus
from tools.graphics.baze_image import BazeImage

PNG = b"\x89PNG\r\n\x1a\nfake"
DATA_URL = "data:image/png;base64," + base64.b64encode(PNG).decode()


class FakeResponse:
    def __init__(self, status_code=200, body=None, headers=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.text = json.dumps(body) if body is not None else ""
        self.reason = "x"

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeRequests:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)


@pytest.fixture
def fake_http(monkeypatch):
    import requests

    def install(*responses):
        fake = FakeRequests(responses)
        monkeypatch.setattr(requests, "request", fake.request)
        monkeypatch.setattr(baze.time, "sleep", lambda s: None)
        return fake

    monkeypatch.setenv(baze.ENV_KEY, "test-key")
    monkeypatch.delenv(baze.ENV_BASE, raising=False)
    return install


def test_unavailable_without_key(monkeypatch):
    monkeypatch.delenv(baze.ENV_KEY, raising=False)
    assert BazeImage().get_status() == ToolStatus.UNAVAILABLE
    assert BazeScriptReview().get_status() == ToolStatus.UNAVAILABLE
    assert "BAZE_API_KEY" in BazeImage().execute({"prompt": "x"}).error


def test_registry_and_selector_discover_baze_image(monkeypatch):
    from tools.tool_registry import registry

    registry.discover()
    assert registry.get("baze_image").capability == "image_generation"
    assert registry.get("baze_script_review").capability == "script_review"


def test_cost_is_quote_required():
    assert BazeImage().dry_run({"prompt": "x"})["cost_status"] == "quote_required"
    assert BazeScriptReview().dry_run({"operation": "review", "text": "x"})["cost_status"] == "quote_required"


def test_image_generate_payload_and_decode(fake_http, tmp_path):
    ref = tmp_path / "ref.png"
    ref.write_bytes(PNG)
    fake = fake_http(FakeResponse(200, {"data": [{"url": DATA_URL}], "credits_charged": 37,
                                        "billing": {"cost_usd": 0.025}}))
    out = tmp_path / "out" / "hero.png"
    result = BazeImage().execute({"prompt": "a fox", "model": "gemini-nano-banana-2.1", "aspect_ratio": "16:9",
                                  "reference_image_paths": [str(ref)], "output_path": str(out)})
    assert result.success, result.error
    call = fake.calls[0]
    assert call["url"] == "https://factchat-cloud.mindlogic.ai/v1/gateway/images/generate/"
    assert call["headers"]["Authorization"] == "Bearer test-key"
    assert call["headers"]["User-Agent"]
    body = call["json"]
    assert body["model"] == "gemini-nano-banana-2.1"
    assert body["aspect_ratio"] == "16:9"
    assert body["input_images"][0].startswith("data:image/png;base64,")
    assert "n" not in body and "size" not in body
    assert out.read_bytes() == PNG
    assert result.cost_usd == pytest.approx(0.025)
    assert result.data["credits_charged"] == 37


def test_image_multiple_outputs_numbered(fake_http, tmp_path):
    fake_http(FakeResponse(200, {"data": [{"url": DATA_URL}, {"url": DATA_URL}]}))
    result = BazeImage().execute({"prompt": "x", "number_of_images": 2, "output_path": str(tmp_path / "a.png")})
    assert result.success
    assert [p.split("\\")[-1].split("/")[-1] for p in result.data["outputs"]] == ["a_1.png", "a_2.png"]


def test_image_async_operation_polls(fake_http, tmp_path):
    fake = fake_http(
        FakeResponse(200, {"operation_id": "op1", "status": "processing"}),
        FakeResponse(200, {"status": "processing"}),
        FakeResponse(200, {"status": "completed", "data": [{"url": DATA_URL}]}),
    )
    result = BazeImage().execute({"prompt": "x", "model": "fal-ai/flux-2-pro", "output_path": str(tmp_path / "f.png")})
    assert result.success, result.error
    assert fake.calls[1]["url"].endswith("/images/generate/op1/")
    assert fake.calls[1]["params"] == {"model": "fal-ai/flux-2-pro"}


def test_rate_limit_retries_then_succeeds(fake_http, tmp_path):
    fake = fake_http(FakeResponse(429, {"detail": {"code": 429, "message": "slow"}}, {"Retry-After": "1"}),
                     FakeResponse(200, {"data": [{"url": DATA_URL}]}))
    assert BazeImage().execute({"prompt": "x", "output_path": str(tmp_path / "r.png")}).success
    assert len(fake.calls) == 2


def test_gateway_error_detail_surfaces(fake_http):
    fake_http(FakeResponse(403, {"detail": {"code": 8016, "message": "model not enabled"}}))
    result = BazeImage().execute({"prompt": "x"})
    assert not result.success
    assert "8016" in result.error and "model not enabled" in result.error


def _chat(content):
    return FakeResponse(200, {"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 10}})


def test_polish_returns_structured_changes(fake_http, tmp_path):
    reply = {"polished": "Coffee starts on a hillside.", "changes": [
        {"before": "Coffee is originating from hills.", "after": "Coffee starts on a hillside.", "why": "natural"}]}
    fake = fake_http(_chat(json.dumps(reply)))
    out = tmp_path / "polished.md"
    result = BazeScriptReview().execute({"operation": "polish", "text": "Coffee is originating from hills.",
                                         "notes": "warm, 30s", "output_path": str(out)})
    assert result.success, result.error
    payload = fake.calls[0]["json"]
    assert fake.calls[0]["url"].endswith("/chat/completions/")
    assert payload["model"] == "gpt-6.1-terra"
    assert payload["response_format"]["type"] == "json_schema"
    assert "NOTES: warm, 30s" in payload["messages"][1]["content"]
    assert result.data["polished"] == "Coffee starts on a hillside."
    assert result.data["advisory"] is True
    assert out.read_text(encoding="utf-8") == "Coffee starts on a hillside."


def test_review_falls_back_when_json_schema_rejected(fake_http):
    reply = {"overall": "ok", "score": 7, "issues": []}
    fake = fake_http(FakeResponse(400, {"detail": {"code": 400, "message": "response_format unsupported"}}),
                     _chat("Here you go:\n" + json.dumps(reply)))
    result = BazeScriptReview().execute({"operation": "review", "text": "Hello.", "model": "kimi-k3"})
    assert result.success, result.error
    assert "response_format" not in fake.calls[1]["json"]
    assert result.data["score"] == 7


def test_review_reads_script_artifact_sections(fake_http, tmp_path):
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"sections": [{"id": "hook", "text": "Line one."}, {"text": "Line two."}]}),
                      encoding="utf-8")
    fake = fake_http(_chat(json.dumps({"overall": "", "score": 5, "issues": []})))
    assert BazeScriptReview().execute({"operation": "review", "script_path": str(script)}).success
    sent = fake.calls[0]["json"]["messages"][1]["content"]
    assert "[hook] Line one." in sent and "[s2] Line two." in sent


def test_review_rejects_non_json_reply(fake_http):
    fake_http(_chat("I think it's great!"))
    result = BazeScriptReview().execute({"operation": "review", "text": "Hi."})
    assert not result.success
    assert result.data["raw"] == "I think it's great!"


def test_base_url_override(fake_http, monkeypatch):
    monkeypatch.setenv(baze.ENV_BASE, "https://other.example/v1/gateway/")
    fake = fake_http(FakeResponse(200, {"data": [{"id": "gpt-image-2"}, {"id": "z-image-turbo"}]}))
    result = BazeImage().execute({"prompt": "x", "operation": "list_models"})
    assert result.data["models"] == ["gpt-image-2", "z-image-turbo"]
    assert fake.calls[0]["url"] == "https://other.example/v1/gateway/models/"
    assert fake.calls[0]["params"] == {"type": "image"}


# ------------------------------------------------------------------
# baze_tts
# ------------------------------------------------------------------

import wave as _wave

from tools.audio import baze_tts as tts_module
from tools.audio.baze_tts import BazeTTS, split_text


class FakeAudio(FakeResponse):
    def __init__(self, pcm=b"\x01\x00" * 2400, headers=None):
        super().__init__(200, None, {"Content-Type": "audio/pcm", "X-Input-Tokens": "210",
                                     "X-Output-Tokens": "50", **(headers or {})})
        self.content = pcm


def test_tts_generate_writes_wav_from_pcm(fake_http, tmp_path):
    fake = fake_http(FakeAudio(headers={"X-Billing": json.dumps({"cost_usd": 0.001})}))
    out = tmp_path / "vo.wav"
    result = BazeTTS().execute({"text": "Hello there.", "voice_id": "Charon",
                                "instructions": "calm documentary narrator", "output_path": str(out)})
    assert result.success, result.error
    call = fake.calls[0]
    assert call["url"] == "https://factchat-cloud.mindlogic.ai/v1/gateway/audio/speech/"
    assert call["json"] == {"model": "gemini-3.8-flash-tts", "input": "Hello there.", "voice": "Charon",
                            "instructions": "calm documentary narrator"}
    with _wave.open(str(out)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (24000, 1, 2)
        assert wav.getnframes() == 2400
    assert result.data["duration_seconds"] == pytest.approx(0.1)
    assert result.data["input_tokens"] == 210
    assert result.cost_usd == pytest.approx(0.001)


def test_tts_long_text_is_chunked_and_joined(fake_http, tmp_path):
    sentence = "This sentence is about forty characters. "
    text = sentence * 200  # ~8.4k chars
    chunks = split_text(text)
    assert len(chunks) >= 3 and all(len(c) <= 4000 for c in chunks)
    fake = fake_http(*[FakeAudio() for _ in chunks])
    result = BazeTTS().execute({"text": text, "output_path": str(tmp_path / "long.wav")})
    assert result.success, result.error
    assert result.data["chunks"] == len(chunks) == len(fake.calls)
    assert result.data["duration_seconds"] == pytest.approx(0.1 * len(chunks))


def test_split_text_handles_overlong_sentence():
    chunks = split_text("word " * 2000)
    assert all(0 < len(c) <= 4000 for c in chunks)
    assert " ".join(chunks).split() == ["word"] * 2000


def test_tts_dialogue_builds_speaker_lines(fake_http, tmp_path):
    fake = fake_http(FakeAudio())
    result = BazeTTS().execute({
        "turns": [{"speaker": "Alice", "text": "Hi Bob,\nready?"}, {"speaker": "Bob", "text": "Always. <laugh>"}],
        "speakers": [{"speaker": "Alice", "voice": "Aoede"}, {"speaker": "Bob", "voice": "Puck"}],
        "output_path": str(tmp_path / "dlg.wav"),
    })
    assert result.success, result.error
    body = fake.calls[0]["json"]
    assert body["input"] == "Alice: Hi Bob, ready?\nBob: Always. <laugh>"
    assert body["speakers"] == {"Alice": "Aoede", "Bob": "Puck"}
    assert "voice" not in body


@pytest.mark.parametrize("inputs, message", [
    ({"turns": [{"speaker": "A", "text": "x"}], "speakers": [
        {"speaker": "A", "voice": "Kore"}, {"speaker": "B", "voice": "Puck"}, {"speaker": "C", "voice": "Orus"}]},
     "at most 2"),
    ({"turns": [{"speaker": "Z", "text": "x"}], "speakers": [{"speaker": "A", "voice": "Kore"}]}, "without a voice"),
    ({"text": "x", "model_id": "gemini-3.1-flash-tts-preview", "instructions": "warm"}, "only supported"),
    ({"text": "x", "model_id": "gemini-2.5-flash-preview-tts"}, "Unknown BAZE TTS model"),
    ({"text": "  "}, "text is required"),
])
def test_tts_validation_errors(fake_http, inputs, message):
    fake = fake_http()
    result = BazeTTS().execute(inputs)
    assert not result.success
    assert message in result.error
    assert fake.calls == []


def test_tts_list_voices_needs_no_key(monkeypatch):
    monkeypatch.delenv(baze.ENV_KEY, raising=False)
    result = BazeTTS().execute({"operation": "list_voices"})
    assert result.success
    assert "Charon" in result.data["voices"]["male"] and "Aoede" in result.data["voices"]["female"]


def test_tts_selector_discovers_and_routes(fake_http, tmp_path):
    from tools.audio.tts_selector import TTSSelector

    fake = fake_http(FakeAudio())
    selector = TTSSelector()
    assert "baze_tts" in [t.name for t in selector._providers()]
    result = selector.execute({"text": "Hi.", "preferred_provider": "baze", "model": "gemini-3.8-flash-tts",
                               "output_path": str(tmp_path / "sel.wav")})
    assert result.success, result.error
    assert result.data["selected_tool"] == "baze_tts"
    assert fake.calls[0]["json"]["model"] == "gemini-3.8-flash-tts"


def test_billing_header_base64():
    encoded = base64.b64encode(json.dumps({"cost_usd": 0.5}).encode()).decode()
    assert baze.billing_from_header({"x-billing": encoded}) == {"cost_usd": 0.5}
    assert baze.billing_from_header({}) is None
