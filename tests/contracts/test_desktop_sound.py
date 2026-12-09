"""The Timeline tab's volume: known sounds are found in the finished video, taken out, and mixed again."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import wave
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

import desktop.server as srv  # noqa: E402
from desktop import sound, timeline  # noqa: E402

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
H = {"X-OpenMontage": "1"}
URL = "/api/projects/film/sound"
RATE, LENGTH = sound.RATE, 12


def noise(seed, seconds, low, high, beat):
    """A sound with its own pitches and rhythm, the same on both sides."""
    n = int(seconds * RATE)
    spec = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    hz = np.fft.rfftfreq(n, 1 / RATE)
    spec[(hz < low) | (hz > high)] = 0
    x = np.fft.irfft(spec, n)
    x *= 0.15 + np.abs(np.sin(np.arange(n) / RATE * np.pi * beat))
    return np.repeat((x / np.abs(x).max())[:, None], 2, 1)


def write_wav(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def ffmpeg(*args):
    return subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, args)], check=True, capture_output=True, text=True).stdout


def write_video(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    mix = path.with_suffix(".mix.wav")
    write_wav(mix, x)
    ffmpeg("-f", "lavfi", "-i", f"testsrc=s=64x64:r=10:d={LENGTH}", "-i", mix, "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", path)
    mix.unlink()


def db(x):
    return 10 * np.log10(np.mean(np.square(x)) + 1e-15)


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """A project with two voice clips, music that is quieter under them, and effects nobody kept."""
    root = tmp_path_factory.mktemp("made") / "film"
    clips = [(1.0, noise(1, 3, 120, 6000, 3.1)), (6.5, noise(2, 4, 120, 6000, 2.3))]
    music = noise(3, LENGTH + 1, 60, 9000, 0.7)
    voice, duck = np.zeros((LENGTH * RATE, 2)), np.ones(LENGTH * RATE)
    for i, (start, clip) in enumerate(clips, 1):
        write_wav(root / "assets" / "audio" / f"v{i}.wav", clip)
        at = int((start + 0.05) * RATE)  # a little later than the captions say
        voice[at: at + len(clip)] = 0.5 * clip
        duck[at: at + len(clip)] = 0.5
    duck = np.convolve(duck, np.ones(RATE // 5) / (RATE // 5), "same")[:, None]
    write_wav(root / "assets" / "music" / "bed.wav", music)
    write_wav(root / "assets" / "music" / "unused.wav", noise(4, LENGTH + 1, 60, 9000, 0.9))
    parts = {"voice": voice, "music": 0.2 * duck * music[: LENGTH * RATE],
             "other": 0.05 * noise(5, LENGTH, 200, 10000, 5)}
    write_video(root / "renders" / "final.mp4", sum(parts.values()))
    write_video(root / "renders" / "old.mp4", noise(6, LENGTH, 100, 8000, 1))
    os.utime(root / "renders" / "old.mp4", (1_700_000_000,) * 2)
    (root / "renders" / "a.srt").write_text("1\n00:00:01,000 --> 00:00:04,000\nOne\n\n2\n00:00:06,500 --> 00:00:10,500\nTwo\n")
    (root / "artifacts").mkdir()
    (root / "artifacts" / "asset_manifest.json").write_text(json.dumps({"version": "1.0", "assets": [
        {"id": "m0", "type": "music", "path": "assets/music/unused.wav"}, {"id": "m1", "type": "music", "path": "assets/music/bed.wav"},
        *({"id": f"v{i}", "type": "narration", "path": f"assets/audio/v{i}.wav", "duration_seconds": n} for i, n in ((1, 3), (2, 4)))]}))
    return SimpleNamespace(dir=root, parts=parts)


@pytest.fixture
def project(film, tmp_path):
    shutil.copytree(film.dir, tmp_path / "projects" / "film")
    return tmp_path / "projects" / "film"


def layers_of(project, cache, render=None):
    info = sound.open_layers(project, cache, timeline.build(project, render))
    data = sound._decode(sound.layer_file(cache, info["key"]), RATE, 2 * len(info["layers"])) / sound.SCALE if info["layers"] else None
    return info, {n: data[:, 2 * i: 2 * i + 2] for i, n in enumerate(info["layers"])}


# ---------------------------------------------------------------- what is in the film
def test_music_the_video_does_not_have_is_not_shown(project):
    assert [c["path"] for c in timeline.build(project)["music"]] == ["assets/music/bed.wav"]
    assert timeline.build(project, "renders/old.mp4")["music"] == []


def test_layers_are_the_sounds_that_were_mixed(film, project, tmp_path):
    info, layers = layers_of(project, tmp_path / "s" / "film" / "sound")
    assert info["layers"] == info["audible"] == ["voice", "music", "other"]
    assert abs(sum(map(sum, info["table"])) - 1) < 1e-6
    whole = sound._decode(project / "renders" / "final.mp4", RATE, 2)
    assert db(sum(layers.values()) - whole) < db(whole) - 55  # nothing added, nothing lost
    for name, least in (("voice", 20), ("music", 15)):  # how far what is wrong lies under the sound
        truth = film.parts[name]
        n = min(len(truth), len(layers[name]))
        assert db(truth[:n]) - db(layers[name][:n] - truth[:n]) > least, name


def test_sounds_that_do_not_match_give_nothing_to_balance(project, tmp_path):
    info, _ = layers_of(project, tmp_path / "s" / "film" / "sound", "renders/old.mp4")
    assert info["layers"] == info["audible"] == []


def test_layers_are_made_once_and_only_a_few_are_kept(project, tmp_path, monkeypatch):
    cache = tmp_path / "s" / "film" / "sound"
    other = tmp_path / "s" / "film" / "inputs" / "mine.wav"
    write_wav(other, np.zeros((10, 2)))
    info, _ = layers_of(project, cache)
    monkeypatch.setattr(sound, "_make", lambda *a: pytest.fail("made again"))
    assert layers_of(project, cache)[0] == info
    for i in range(5):
        path = tmp_path / "s" / f"p{i}" / "sound" / "x.wav"
        write_wav(path, np.zeros((10, 2)))
        os.utime(path, (1_700_000_000 + i,) * 2)
    sound._prune(cache)
    left = sorted(p.relative_to(tmp_path / "s").parts[0] for p in (tmp_path / "s").glob("*/sound/*.wav"))
    assert left == ["film", "p3", "p4"] and other.is_file()


def test_long_videos_are_refused_in_words(project, tmp_path):
    data = timeline.build(project)
    data["render"]["duration"] = 3600
    with pytest.raises(sound.SoundError, match="up to 10 minutes"):
        sound.open_layers(project, tmp_path / "c", data)


def test_louder_layers_do_not_make_the_film_louder():
    table = [[0.8, 0.0], [0.0, 0.2]]
    assert sound.gains(table, [0, 0]) == pytest.approx([1, 1])
    up = np.array(sound.gains(table, [6, 0]))
    assert up @ np.array(table) @ up == pytest.approx(1) and up[0] / up[1] == pytest.approx(10 ** 0.3)
    assert sound.gains(table, [0, -6]) == pytest.approx([1, 10 ** -0.3])  # quieter stays quieter


# ---------------------------------------------------------------- the app
@pytest.fixture
def app(project, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from desktop.runner import Worker

    monkeypatch.setattr(srv, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True, "message": None})
    sent = []

    class Fake(Worker):
        working = None

        def busy(self, _project):
            return self.working

        def submit(self, _session, prompt, context="", shown=None):
            sent.append((prompt, context))
            return SimpleNamespace(id="t")

    worker = Fake(tmp_path / "state")
    with TestClient(srv.create_app(tmp_path / "state", worker=worker), base_url="http://127.0.0.1") as client:
        yield SimpleNamespace(client=client, worker=worker, sent=sent, dir=project,
                              post=lambda url, **body: client.post(url, json=body, headers=H))


def picture(path):
    return ffmpeg("-i", path, "-map", "0:v", "-c", "copy", "-f", "md5", "-")


def test_save_a_new_video_and_open_it_again(film, app):
    render = "renders/final.mp4"
    before = (app.dir / render).read_bytes()
    got = app.post(URL, render=render).json()
    assert (got["from"], got["levels"], got["audible"]) == (render, {}, ["voice", "music", "other"])
    part = app.client.get(f"{URL}/{got['key']}.wav", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content[:4] == b"RIFF"

    levels = {"voice": 0, "music": -12}
    assert app.post(f"{URL}/save", render=render, key=got["key"], levels=levels).json() == {"path": "renders/final_sound.mp4"}
    new = app.dir / "renders" / "final_sound.mp4"
    assert (app.dir / render).read_bytes() == before
    assert picture(new) == picture(app.dir / render)
    assert not list(app.dir.glob("renders/.*")) and not list(app.dir.glob("renders/*.part"))
    heard, wanted = sound._decode(new, RATE, 2), film.parts["voice"] + 10 ** (-12 / 20) * film.parts["music"] + film.parts["other"]
    n = min(len(heard), len(wanted))
    assert db(wanted[:n]) - db(heard[:n] - wanted[:n]) > 18

    # the new one is the newest video; its volumes start from the original, not from a copy of a copy
    assert timeline.build(app.dir)["render"]["path"] == "renders/final_sound.mp4"
    again = app.post(URL, render="renders/final_sound.mp4").json()
    assert (again["from"], again["levels"], again["key"]) == (render, {"music": -12}, got["key"])
    saved = app.post(f"{URL}/save", render="renders/final_sound.mp4", key=again["key"], levels={"music": 3}).json()
    assert saved == {"path": "renders/final_sound2.mp4"}
    note = json.loads((app.dir / "renders" / "final_sound2.mp4.sound.json").read_text())
    assert note["from"] == render and "music +3 dB" in note["note"]

    # an original made again is another film: then the copy stands for itself
    os.utime(app.dir / render, (1_800_000_000,) * 2)
    assert app.post(URL, render="renders/final_sound2.mp4").json()["from"] == "renders/final_sound2.mp4"


def test_the_agent_hears_about_the_volumes(app):
    (app.dir / "artifacts" / "scene_plan.json").write_text(json.dumps({"version": "1.0", "scenes": [
        {"id": f"s{i}", "type": "generated", "description": f"Scene {i}", "start_seconds": 6 * i, "end_seconds": 6 * i + 6} for i in (0, 1)]}))
    key = app.post(URL, render="renders/final.mp4").json()["key"]
    app.post(f"{URL}/save", render="renders/final.mp4", key=key, levels={"voice": 2, "other": -3})
    draft = app.client.put("/api/projects/film/scene-draft", headers=H, json={
        "render": "renders/final_sound.mp4", "ids": ["s0", "s1"], "scenes": [{"from": 0, "note": "Darker"}, {"from": 1}]}).json()["draft"]
    assert app.post("/api/projects/film/scene-draft/send", rev=draft["rev"]).status_code == 200
    ((prompt, context),) = app.sent
    assert "voice +2 dB, everything else -3 dB" in context and "dB" not in prompt


def test_what_is_refused(app):
    key = app.post(URL, render="renders/final.mp4").json()["key"]
    files = sorted(app.dir.rglob("*"))

    def save(**body):
        return app.post(f"{URL}/save", **{"render": "renders/final.mp4", "key": key, "levels": {"voice": 3}, **body}).status_code

    for body in ({"key": "other"}, {"render": "renders/none.mp4"}, {"render": "../../x.mp4"}, {"render": None}, {"levels": {}},
                 {"levels": None}, {"levels": {"voice": 0}}, {"levels": {"voice": 7}}, {"levels": {"voice": -13}},
                 {"levels": {"voice": "3"}}, {"levels": {"voice": True}}, {"levels": {"drums": 1}}):
        assert save(**body) == 409, body
    app.worker.working = "running"
    assert save() == 409
    assert sorted(app.dir.rglob("*")) == files
    assert app.client.post(f"{URL}/save", json={}).status_code == 403
    assert app.post("/api/projects/none/sound", render="a.mp4").status_code == 404
    for bad in ("nothere", "..%2F..%2Fx", "a.b"):
        assert app.client.get(f"{URL}/{bad}.wav").status_code == 404


def test_a_video_that_cannot_be_written_leaves_nothing(app, monkeypatch):
    key = app.post(URL, render="renders/final.mp4").json()["key"]
    files = sorted(app.dir.rglob("*"))
    monkeypatch.setattr(sound.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stderr="No space left on device"))
    got = app.post(f"{URL}/save", render="renders/final.mp4", key=key, levels={"voice": 3})
    assert got.status_code == 409 and "No space left" in got.json()["detail"]
    assert sorted(app.dir.rglob("*")) == files
