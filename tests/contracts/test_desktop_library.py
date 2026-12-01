"""Desktop style library, board routes, live-update classification and the picked look."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from desktop import approvals as ap
from desktop import library
from desktop.board_routes import Hub, classify

FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <entry><yt:videoId>pfTXyPhPLrE</yt:videoId><title>Make an Ad for Your Game</title><published>2026-11-20T10:00:00+00:00</published>
  <media:group><media:description>Describe your game.</media:description></media:group></entry>
 <entry><yt:videoId>bad id!</yt:videoId><title>skipped</title></entry>
 <entry><yt:videoId>0Hg9nVUDe4Q</yt:videoId><title>The Forest Remembers</title><published>2026-10-01T10:00:00+00:00</published></entry>
</feed>"""


@pytest.fixture
def lemo(tmp_path, monkeypatch):
    lib = tmp_path / "lemo"
    for slug, name in (("chalkboard", "Chalkboard"), ("neon-tubes", "Neon tubes")):
        folder = lib / "styles" / slug
        folder.mkdir(parents=True)
        (folder / "style.json").write_text(json.dumps({"slug": slug, "en": name, "dur": 49.3, "film": "A film",
                                                       "uses": ["Lessons"]}), encoding="utf-8")
        (folder / "poster.jpg").write_bytes(b"\xff\xd8poster")
        (folder / "STYLE.md").write_text("rules", encoding="utf-8")
    monkeypatch.setattr(library, "lemo_home", lambda: lib)
    return lib


def test_parse_feed_and_sync(tmp_path, monkeypatch):
    videos = library.parse_feed(FEED, "@OpenMontage")
    assert [v["video_id"] for v in videos] == ["pfTXyPhPLrE", "0Hg9nVUDe4Q"]
    pages = {"https://www.youtube.com/@OpenMontage": b'..."externalId":"UCqyjmPuKk_gWN4yI85-i8Ew"...'}
    monkeypatch.setattr(library, "_get", lambda url, limit=0: pages.get(url, FEED))
    assert library.sync_youtube(tmp_path)["added"] == 2
    assert library.sync_youtube(tmp_path)["added"] == 0  # merged, not duplicated
    listed = library.youtube_videos(tmp_path)
    assert listed[0]["title"] == "Make an Ad for Your Game" and listed[0]["thumb"].endswith("/pfTXyPhPLrE/hqdefault.jpg")
    library.tag_video("pfTXyPhPLrE", "lemo:chalkboard", tmp_path)
    with pytest.raises(library.LibraryError):
        library.tag_video("pfTXyPhPLrE", "rm -rf", tmp_path)


def test_sync_offline_keeps_list(tmp_path, monkeypatch):
    def offline(url, limit=0):
        raise OSError("no network")

    monkeypatch.setattr(library, "_get", offline)
    result = library.sync_youtube(tmp_path)
    assert result["added"] == 0 and "no network" in result["errors"][0]


@pytest.mark.parametrize("link,vid", [
    ("https://www.youtube.com/watch?v=pfTXyPhPLrE", "pfTXyPhPLrE"),
    ("https://youtu.be/0Hg9nVUDe4Q?t=3", "0Hg9nVUDe4Q"),
    ("https://youtube.com/shorts/RX-ZNb_hjc4", "RX-ZNb_hjc4"),
    ("https://www.youtube.com/watch?feature=x&v=tmWfWPaCw1w", "tmWfWPaCw1w"),
    ("https://vimeo.com/123", None), ("not a link", None),
])
def test_youtube_id(link, vid):
    assert library.youtube_id(link) == vid


def test_lemo_styles_and_files(tmp_path, lemo):
    styles = library.lemo_styles(tmp_path)
    assert [s["slug"] for s in styles] == ["chalkboard", "neon-tubes"]
    assert styles[0]["poster"] and not styles[0]["film_cached"] and styles[0]["film_title"] == "A film"
    assert library.lemo_file("chalkboard", "poster").name == "poster.jpg"
    assert library.lemo_file("chalkboard", "STYLE.md") is None  # only the poster and subtitles
    assert library.lemo_file("../chalkboard", "poster") is None


def test_download_film_once(tmp_path, lemo, monkeypatch):
    source = tmp_path / "chalkboard.mp4"
    source.write_bytes(b"film" * 1000)
    monkeypatch.setattr(library, "FILM_URL", source.as_uri().replace("chalkboard", "{slug}"))
    with pytest.raises(library.LibraryError):
        library.download_film("not-installed", tmp_path)
    library.download_film("chalkboard", tmp_path)
    for _ in range(100):
        if library.film_file("chalkboard", tmp_path):
            break
        time.sleep(0.05)
    assert library.film_file("chalkboard", tmp_path).read_bytes() == source.read_bytes()
    assert library.download_film("chalkboard", tmp_path) == {"cached": True}
    assert not list(library.films_dir(tmp_path).glob("*.part"))


def test_openmontage_playbooks():
    styles = {s["slug"]: s for s in library.openmontage_styles()}
    assert styles["anime-ghibli"]["name"] == "Anime Ghibli" and "#2D5016" in styles["anime-ghibli"]["palette"]
    assert styles["sky-spectrum"]["name"] == "Sky Spectrum"


def test_references(tmp_path):
    yt = library.add_youtube_reference("https://youtu.be/0Hg9nVUDe4Q", state_dir=tmp_path)
    with pytest.raises(library.LibraryError):
        library.add_youtube_reference("https://example.com/v", state_dir=tmp_path)
    up = library.add_upload("my ad <final>.mp4", iter([b"abc", b"def"]), tmp_path)
    assert up["name"] == "my ad _final_.mp4" and up["size"] == 6
    assert library.reference_file(up["id"], tmp_path).read_bytes() == b"abcdef"
    with pytest.raises(library.LibraryError):
        library.add_upload("notes.txt", iter([b"x"]), tmp_path)
    with pytest.raises(library.LibraryError):
        library.add_upload("empty.mp4", iter([]), tmp_path)
    assert not list(library.references_dir(tmp_path).glob("*.part"))
    library.update_reference(up["id"], saved=True, state_dir=tmp_path)
    assert library.reference(up["id"], tmp_path)["saved"] is True
    path = library.reference_file(up["id"], tmp_path)
    library.update_reference(up["id"], remove=True, state_dir=tmp_path)
    assert not path.exists() and [r["id"] for r in library.references(tmp_path)] == [yt["id"]]
    assert library.reference_file("../../etc", tmp_path) is None


def test_look_instruction(tmp_path, lemo, monkeypatch):
    monkeypatch.setattr(library, "PROJECTS_DIR", tmp_path / "repo" / "projects")
    assert "`chalkboard`" in library.look_instruction({"kind": "lemo", "id": "chalkboard"}, "demo", tmp_path)
    assert "`anime-ghibli`" in library.look_instruction({"kind": "openmontage", "id": "anime-ghibli"}, "demo", tmp_path)
    assert "watch?v=pfTXyPhPLrE" in library.look_instruction({"kind": "youtube", "id": "pfTXyPhPLrE"}, "demo", tmp_path)
    up = library.add_upload("ref.mov", iter([b"video"]), tmp_path)
    text = library.look_instruction({"kind": "reference", "id": up["id"]}, "demo", tmp_path)
    assert f"projects/demo/references/{up['id']}.mov" in text
    assert (tmp_path / "repo" / "projects" / "demo" / "references" / f"{up['id']}.mov").read_bytes() == b"video"
    for bad in ({"kind": "lemo", "id": "../x"}, {"kind": "lemo", "id": "not-installed"}, {"kind": "shell", "id": "x"},
                {"kind": "reference", "id": "ref-000000000000"}):
        with pytest.raises(library.LibraryError):
            library.look_instruction(bad, "demo", tmp_path)


def test_classify_changes(tmp_path):
    projects, sessions = tmp_path / "projects", tmp_path / "state" / "sessions"
    j = lambda *p: str(Path(*p))  # noqa: E731
    assert classify(j(projects, "film", "artifacts", "script.json"), projects, sessions) == {"type": "files", "project": "film"}
    assert classify(j(sessions, "film", "events.jsonl"), projects, sessions) == {"type": "chat", "project": "film"}
    assert classify(j(sessions, "film", "inbox", "requests", "a.json"), projects, sessions) == {"type": "cards", "project": "film"}
    assert classify(j(sessions, "film", "mcp.json"), projects, sessions) is None
    assert classify(j(projects, "film", "node_modules", "x.js"), projects, sessions) is None
    assert classify(j(tmp_path, "other", "x"), projects, sessions) is None


def test_hub_fanout():
    import asyncio

    async def run():
        hub = Hub()
        a, b = hub.subscribe(), hub.subscribe()
        hub.publish({"type": "chat", "project": "x"})
        hub.unsubscribe(b)
        hub.publish({"type": "files", "project": "x"})
        return a.qsize(), b.qsize()

    assert asyncio.run(run()) == (2, 1)


def test_backlot_open_denied(tmp_path):
    deny = ap.settings(tmp_path, tmp_path / "state", [])["permissions"]["deny"]
    assert "Bash(python -m backlot*)" in deny


def test_routes(tmp_path, lemo, monkeypatch):
    from fastapi.testclient import TestClient

    import desktop.server as srv

    class FakeWorker:
        current, claude = None, ["claude"]
        submitted: list = []

        def refresh_tools(self): ...
        def apply_settings(self, **kw): ...
        def busy(self, _): return None
        def shutdown(self): ...

        def submit(self, session, text, context="", shown=None):
            FakeWorker.submitted.append((text, context, shown))
            return type("T", (), {"id": "t1"})()

    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True})
    monkeypatch.setattr(library, "PROJECTS_DIR", tmp_path / "repo" / "projects")
    h = {"X-OpenMontage": "1"}
    with TestClient(srv.create_app(tmp_path, worker=FakeWorker()), base_url="http://127.0.0.1") as client:
        data = client.get("/api/library").json()
        assert data["lemo_installed"] and [s["slug"] for s in data["lemo"]] == ["chalkboard", "neon-tubes"]
        assert client.get("/api/library/lemo/chalkboard/poster").content == b"\xff\xd8poster"
        assert client.get("/api/library/lemo/chalkboard/film").status_code == 404
        assert client.get("/api/library/lemo/x..y/poster").status_code == 404
        assert client.post("/api/library/lemo/nope/film", headers=h).status_code == 400

        r = client.post("/api/library/references/upload", params={"name": "ref.mp4"}, content=b"v" * 10, headers=h)
        ref = r.json()
        assert r.status_code == 200 and ref["size"] == 10
        assert client.get(f"/api/library/references/{ref['id']}/video").content == b"v" * 10
        assert client.post("/api/library/references/upload", params={"name": "x.exe"}, content=b"v", headers=h).status_code == 400
        assert client.post("/api/library/references/youtube", json={"url": "nope"}, headers=h).status_code == 400
        assert client.post("/api/library/references/youtube", json={"url": "https://youtu.be/0Hg9nVUDe4Q"}, headers=h).status_code == 200

        r = client.post("/api/projects/demo-film/send", headers=h,
                        json={"text": "make an ad", "look": {"kind": "reference", "id": ref["id"], "name": "ref.mp4"}})
        assert r.status_code == 200
        text, context, shown = FakeWorker.submitted[-1]
        assert text == "make an ad" and "references/" in context and shown["look"]["name"] == "ref.mp4"
        assert client.post("/api/projects/demo-film/send", headers=h,
                           json={"text": "x", "look": {"kind": "lemo", "id": "missing"}}).status_code == 400
        assert client.post("/api/projects/demo-film/send", headers=h,
                           json={"text": "x", "look": {"kind": "agent"}}).status_code == 200
        assert "propose" in FakeWorker.submitted[-1][1]

        assert client.get("/api/projects/a..b/board").status_code in (400, 404)
        assert client.get("/media/no-such-project-xyz/a.mp4").status_code == 404
        assert client.get("/api/status").json().get("backlot_url") is None


def test_worker_context_not_shown(tmp_path):
    from desktop.runner import ProjectSession, Worker

    worker = Worker.__new__(Worker)  # only submit(): no thread, no claude
    import threading
    import queue

    worker._closing, worker.claude, worker._lock = False, ["claude"], threading.Lock()
    worker.queued, worker.current, worker._queue = [], None, queue.Queue()
    session = ProjectSession("demo-film", tmp_path)
    turn = worker.submit(session, "make it", "Use chalkboard.", {"look": {"kind": "lemo", "id": "chalkboard"}})
    assert turn.prompt.startswith("(From the app) Use chalkboard.") and turn.prompt.endswith("make it")
    user = [e for e in session.events(0) if e["kind"] == "user"][0]
    assert user["text"] == "make it" and user["look"]["id"] == "chalkboard"
    os.environ.pop("UNUSED", None)


def test_card_pictures_any_path_form(tmp_path, monkeypatch):
    """Review cards name files from the project folder, from the repo or in full: all three show."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import backlot.server as bs
    from desktop import board_routes

    repo = tmp_path / "repo"
    still = repo / "projects" / "demo" / "renders" / "a.png"
    still.parent.mkdir(parents=True)
    still.write_bytes(b"png")
    (repo / "secret.txt").write_text("no", encoding="utf-8")
    monkeypatch.setattr(bs, "PROJECTS_DIR", repo / "projects")
    monkeypatch.setattr(board_routes, "REPO_ROOT", repo)
    app = FastAPI()
    board_routes.add_board_routes(app, tmp_path / "state", repo / "projects")
    with TestClient(app) as client:
        for path in ("renders/a.png", "projects/demo/renders/a.png", still.as_posix()):
            assert client.get(f"/media/demo/{path}").content == b"png", path
        assert client.get("/media/demo/renders/missing.png").status_code == 404
        assert client.get("/media/demo/projects/demo/renders/missing.png").status_code == 404
        assert client.get("/media/demo/../secret.txt").status_code in (403, 404)
        assert client.get("/media/demo/" + (repo / "secret.txt").as_posix()).status_code == 403
