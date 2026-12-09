"""The Timeline tab's data: scene times that fit the finished video, captions, voice and music in time."""

from __future__ import annotations

import json
import math
import shutil
import struct
import wave

import pytest

from desktop import timeline


def write_wav(path, seconds, loud_from=0.0, rate=8000):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(16000 * math.sin(i / 3)) if i / rate >= loud_from else 0) for i in range(int(seconds * rate))))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project folder whose "videos" are text files holding their length in seconds."""
    root = tmp_path / "projects" / "film"
    (root / "artifacts").mkdir(parents=True)
    (root / "renders").mkdir()
    real = timeline.duration_of
    monkeypatch.setattr(timeline, "duration_of",
                        lambda p: float(p.read_text()) if p.suffix == ".mp4" and p.is_file() else real(p))

    class Project:
        dir = root

        def artifact(self, name, data):
            (root / "artifacts" / f"{name}.json").write_text(json.dumps({"version": "1.0", **data}), encoding="utf-8")

        def plan(self, *times):
            self.artifact("scene_plan", {"scenes": [
                {"id": f"s{i}", "type": "generated", "description": f"Scene {i}", "start_seconds": a, "end_seconds": b}
                for i, (a, b) in enumerate(times, 1)]})

        def cuts(self, *cuts, **extra):
            self.artifact("edit_decisions", {"render_runtime": "ffmpeg", "cuts": [
                {"id": i, "source": "x", "in_seconds": a, "out_seconds": b, **(more[0] if more else {})}
                for i, a, b, *more in cuts], **extra})

        def video(self, seconds, name="final.mp4"):
            (root / "renders" / name).write_text(str(seconds))

        def build(self, render=None):
            return timeline.build(root, render)

    return Project()


def times(data):
    return [(s["start"], s["end"]) for s in data["scenes"]]


# ---------------------------------------------------------------- scenes
def test_edit_times_win_over_a_plan_that_differs(project):
    project.plan((0, 5), (5, 10))
    project.cuts(("c01-hook", 0, 8), ("shot2", 8, 14))
    project.video(14.02)
    data = project.build()
    assert (data["source"], data["matches"], data["planned"]) == ("edit", True, 10)
    assert times(data) == [(0, 8), (8, 14)]
    assert [s["title"] for s in data["scenes"]] == ["Hook", "Shot 2"]  # the plan's clock is another one: no borrowed titles


def test_source_clip_cuts_are_laid_end_to_end(project):
    project.cuts(("a", 3, 5), ("b", 10, 14, {"speed": 2}), ("logo", 0, 9, {"layer": "overlay"}), ("c", 1, 2))
    project.video(5)
    assert times(project.build()) == [(0, 2), (2, 4), (4, 5)]


def test_cuts_that_do_not_add_up_fall_back_to_the_plan_and_say_so(project):
    project.plan((0, 20), (20, 52))
    project.cuts(("a", 1, 4), ("b", 2, 9))
    project.video(57.2)
    data = project.build()
    assert (data["source"], data["matches"]) == ("plan", False)
    assert times(data) == [(0, 20), (20, 52)]  # never stretched to the video's length
    assert data["duration"] == 57.2


def test_plan_longer_than_the_video_is_still_shown_whole(project):
    project.plan((0, 30), (30, 60))
    project.video(40)
    assert project.build()["duration"] == 60


def test_before_the_first_video_the_plan_is_the_timeline(project):
    project.plan((0, 4), (4, 9))
    data = project.build()
    assert (data["render"], data["source"], data["duration"]) == (None, "plan", 9)


def test_empty_and_odd_projects_do_not_fail(project):
    data = project.build()
    assert data["scenes"] == [] and data["duration"] == 0 and data["captions"] == []
    project.artifact("edit_decisions", {"cuts": [None, {"id": 3}], "audio": "later", "subtitles": []})
    project.artifact("asset_manifest", {"assets": ["x", {"type": "narration"}]})
    project.artifact("script", {"sections": [None, {"text": 4}]})
    project.video("12")
    assert project.build()["render"]["duration"] == 12


def test_the_silent_picture_is_not_the_default_and_a_video_can_be_chosen(project):
    import os

    project.video(10, "final.mp4")
    project.video(10, "final.picture.mp4")
    os.utime(project.dir / "renders" / "final.mp4", (1, 1))  # the picture file is newer
    assert project.build()["render"]["path"] == "renders/final.mp4"
    assert project.build("renders/final.picture.mp4")["render"]["path"] == "renders/final.picture.mp4"
    assert project.build("../../secret.mp4")["render"]["path"] == "renders/final.mp4"


# ---------------------------------------------------------------- captions
SRT = "1\r\n00:00:00,500 --> 00:00:02,000\r\nHello <i>there</i>\r\nsecond line\r\n\r\n2\r\n00:00:02,500 --> 00:00:04,000\r\nសួស្តី\r\n"


def test_captions_are_read_and_written_back(project):
    items = timeline.parse_captions(SRT)
    assert items == [{"start": 0.5, "end": 2.0, "text": "Hello there second line"}, {"start": 2.5, "end": 4.0, "text": "សួស្តី"}]
    assert timeline.parse_captions(timeline.to_srt(items)) == items
    assert timeline.parse_captions("WEBVTT\n\n01:05.250 --> 01:06.000 align:start\nShort stamps") == [
        {"start": 65.25, "end": 66.0, "text": "Short stamps"}]


def test_only_captions_of_this_video_are_used(project):
    project.video(5)
    (project.dir / "renders" / "subtitles_km.srt").write_bytes(SRT.encode())
    (project.dir / "renders" / "long_cut.srt").write_text("1\n00:01:00,000 --> 00:01:02,000\nAnother film\n")
    (project.dir / "research").mkdir()
    (project.dir / "research" / "source.srt").write_bytes(SRT.encode())
    assert [c["path"] for c in project.build()["captions"]] == ["renders/subtitles_km.srt"]


def test_script_times_stand_in_for_captions_only_when_they_fit(project):
    project.artifact("script", {"title": "T", "total_duration_seconds": 9, "sections": [
        {"id": "a", "text": "One\n line", "start_seconds": 0, "end_seconds": 4}, {"id": "b", "text": "Two", "start_seconds": 4, "end_seconds": 9}]})
    project.video(9)
    assert project.build()["captions"][0]["items"][0] == {"start": 0, "end": 4, "text": "One line"}
    project.video(14)
    assert project.build()["captions"] == []


# ---------------------------------------------------------------- voice and music
def voices(project, *seconds):
    for i, s in enumerate(seconds, 1):
        write_wav(project.dir / "voices" / f"L{i}.wav", s)
    return [{"id": f"vo-L{i}", "type": "narration", "scene_id": "s1", "path": f"voices/L{i}.wav"} for i in range(1, len(seconds) + 1)]


def spans(clips):
    return [(c["start"], c["end"]) for c in clips]


def test_voice_where_the_edit_puts_it(project):
    project.artifact("asset_manifest", {"assets": voices(project, 1, 2)})
    project.cuts(("a", 0, 8), audio={"narration": {"segments": [
        {"asset_id": "vo-L1", "start_seconds": 0.5}, {"asset_id": "vo-L2", "start_seconds": 3, "end_seconds": 4}, {"asset_id": "gone", "start_seconds": 5}]}})
    project.video(8)
    assert spans(project.build()["voice"]) == [(0.5, 1.5), (3, 4)]


def test_voice_from_saved_starts_or_from_matching_captions(project):
    project.artifact("asset_manifest", {"assets": voices(project, 1, 1.5)})
    project.video(5)
    assert project.build()["voice"] == []  # nothing says where they play: no guess
    (project.dir / "renders" / "a.srt").write_bytes(SRT.encode())
    assert spans(project.build()["voice"]) == [(0.5, 1.5), (2.5, 4.0)]
    (project.dir / "opuscar").mkdir()
    (project.dir / "opuscar" / "timeline.json").write_text('{"vo": {"L1": 0.2, "L2": 3}}')
    assert spans(project.build()["voice"]) == [(0.2, 1.2), (3, 4.5)]


def test_music_only_when_it_covers_the_video(project, monkeypatch):
    monkeypatch.setattr("desktop.sound.in_film", lambda film, sound: True)  # tests/contracts/test_desktop_sound.py listens for real
    write_wav(project.dir / "assets" / "music" / "short.wav", 2)
    write_wav(project.dir / "assets" / "music" / "bed.wav", 7)
    project.artifact("asset_manifest", {"assets": [
        {"id": "m1", "type": "music", "path": "assets/music/short.wav"}, {"id": "m2", "type": "music", "path": "assets/music/bed.wav"}]})
    project.video(6)
    (clip,) = project.build()["music"]
    assert (clip["path"], clip["start"], clip["end"]) == ("assets/music/bed.wav", 0, 6)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_waveform_shows_where_the_sound_is(tmp_path):
    write_wav(tmp_path / "a.wav", 2, loud_from=1)
    got = timeline.peaks(tmp_path / "a.wav")
    assert got["duration"] == 2 and got["per_second"] == 20
    assert 38 <= len(got["peaks"]) <= 42
    assert max(got["peaks"][:18]) <= 2 and min(got["peaks"][22:38]) > 30


# ---------------------------------------------------------------- exports and routes
def test_script_file_uses_what_is_said_in_each_scene(project):
    project.plan((0, 2.2), (2.2, 5))
    project.video(5)
    (project.dir / "renders" / "a.srt").write_bytes(SRT.encode())
    text = timeline.script_md(project.build())
    assert "## 2. Scene 2 (0:02.2 – 0:05.0)" in text and "> សួស្តី" in text
    assert "from the plan" not in text
    project.video(9)
    assert "from the plan" in timeline.script_md(project.build())


def test_routes(project, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import backlot.server
    from desktop.board_routes import add_board_routes

    monkeypatch.setattr(backlot.server, "PROJECTS_DIR", tmp_path / "projects")
    app = FastAPI()
    add_board_routes(app, tmp_path / "state", tmp_path / "projects")
    client = TestClient(app)
    project.video(5)
    (project.dir / "renders" / "a.srt").write_bytes(SRT.encode())
    (project.dir / "notes.txt").write_text("x")
    (tmp_path / "outside.wav").write_bytes(b"x")
    base = "/api/projects/film"

    assert client.get(f"{base}/timeline").json()["render"]["path"] == "renders/final.mp4"
    assert client.get("/api/projects/nope/timeline").status_code == 404
    assert client.get(f"{base}/peaks", params={"path": "notes.txt"}).status_code == 400
    assert client.get(f"{base}/peaks", params={"path": "../../outside.wav"}).status_code == 403

    saved = client.get(f"{base}/export/captions.srt", params={"path": "renders/a.srt"})
    assert saved.status_code == 200 and "សួស្តី" in saved.content.decode("utf-8")
    assert "film-captions.srt" in saved.headers["content-disposition"]
    assert client.get(f"{base}/export/captions.srt", params={"path": "../x.srt"}).status_code == 404
    assert client.get(f"{base}/export/script.md").status_code == 404  # no scenes yet
    assert client.get(f"{base}/export/other.txt").status_code == 404
    assert client.get("/thumb/film/renders/final.mp4", params={"t": -1}).status_code == 422
