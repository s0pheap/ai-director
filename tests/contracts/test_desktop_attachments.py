"""Files attached to a message: saved in projects/<id>/inputs/, slide/Word text extracted, the agent told."""

from __future__ import annotations

import zipfile
from types import SimpleNamespace

import pytest

import desktop.server as srv
from desktop import attachments

H = {"X-OpenMontage": "1"}


def make_pptx(path, reorder=True):
    """Two slides whose file numbers run opposite to the deck order, with speaker notes on one."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/presentation.xml",
                   '<p:presentation><p:sldIdLst><p:sldId id="256" r:id="rId3"/><p:sldId id="257" r:id="rId2"/>'
                   "</p:sldIdLst></p:presentation>" if reorder else "<p:presentation/>")
        z.writestr("ppt/_rels/presentation.xml.rels",
                   '<Relationships><Relationship Id="rId2" Target="slides/slide1.xml"/>'
                   '<Relationship Id="rId3" Target="slides/slide2.xml"/></Relationships>')
        z.writestr("ppt/slides/slide1.xml", "<p:sld><a:p><a:r><a:t>Second &amp; last</a:t></a:r></a:p></p:sld>")
        z.writestr("ppt/slides/slide2.xml",
                   "<p:sld><a:p><a:r><a:t>Ritual </a:t></a:r><a:r><a:t>Coffee</a:t></a:r></a:p>"
                   "<a:p><a:r><a:t>Warm dawn</a:t></a:r></a:p></p:sld>")
        z.writestr("ppt/slides/_rels/slide2.xml.rels",
                   '<Relationships><Relationship Id="rId1" Target="../notesSlides/notesSlide7.xml"/></Relationships>')
        z.writestr("ppt/notesSlides/notesSlide7.xml",
                   "<p:notes><a:p><a:r><a:t>Open on the mug</a:t></a:r></a:p><a:p><a:r><a:t>2</a:t></a:r></a:p></p:notes>")


def test_pptx_text_follows_deck_order_with_notes(tmp_path):
    deck = tmp_path / "deck.pptx"
    make_pptx(deck)
    text = attachments.extract_text(deck)
    assert text.index("Ritual Coffee") < text.index("Second & last")
    assert "--- Slide 1 ---\nRitual Coffee\nWarm dawn\nSpeaker notes: Open on the mug" in text
    assert "Speaker notes: Open on the mug 2" not in text  # slide numbers in notes are dropped


def test_docx_text_and_bad_files(tmp_path):
    doc = tmp_path / "brief.docx"
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Line one</w:t></w:r></w:p>"
                                        "<w:p><w:r><w:t xml:space=\"preserve\">Line </w:t></w:r><w:r><w:t>two</w:t></w:r></w:p>"
                                        "</w:body></w:document>")
    assert attachments.extract_text(doc) == "Line one\n\nLine two"
    fake = tmp_path / "fake.pptx"
    fake.write_bytes(b"not a zip")
    with pytest.raises(attachments.AttachmentError):
        attachments.extract_text(fake)
    assert attachments.extract_text(tmp_path / "x.pdf") is None


@pytest.mark.parametrize("name, ok", [
    ("Q3 deck.pptx", "Q3 deck.pptx"), ("../../evil.pdf", "evil.pdf"), ("C:\\x\\notes.MD", "notes.md"),
    ("a<b>|c.png", "a_b_c.png"), ("old.ppt", None), ("run.exe", None), (".env", None),
])
def test_clean_name(name, ok):
    if ok is None:
        with pytest.raises(attachments.AttachmentError):
            attachments.clean_name(name)
    else:
        assert attachments.clean_name(name) == ok


class Worker:
    current, claude = None, ["claude"]

    def __init__(self):
        self.sent = []

    def busy(self, project): return None
    def refresh_tools(self): ...
    def apply_settings(self, **kw): ...
    def shutdown(self): ...

    def submit(self, session, text, context="", shown=None):
        self.sent.append((text, context, shown))
        return SimpleNamespace(id="t1")


@pytest.fixture
def app(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(srv, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True, "message": None})
    worker = Worker()
    with TestClient(srv.create_app(tmp_path / "state", worker=worker), base_url="http://127.0.0.1") as client:
        yield client, worker, tmp_path / "projects"


def test_attach_then_send_tells_the_agent(app, tmp_path):
    client, worker, projects = app
    make_pptx(tmp_path / "src.pptx")
    up = client.post("/api/projects/coffee-ad/attachments?name=Pitch deck.pptx", headers=H,
                     content=(tmp_path / "src.pptx").read_bytes())
    assert up.status_code == 200, up.text
    assert up.json()["path"] == "inputs/Pitch deck.pptx" and up.json()["text"] is True
    assert (projects / "coffee-ad" / "inputs" / "Pitch deck.pptx.txt").read_text(encoding="utf-8").startswith("--- Slide 1")
    pdf = client.post("/api/projects/coffee-ad/attachments?name=brief.pdf", headers=H, content=b"%PDF-1.4 x").json()
    again = client.post("/api/projects/coffee-ad/attachments?name=brief.pdf", headers=H, content=b"%PDF-1.4 y").json()
    assert again["path"] == "inputs/brief-2.pdf"  # never overwrites

    r = client.post("/api/projects/coffee-ad/send", headers=H,
                    json={"text": "Make it from these", "attachments": [up.json()["path"], pdf["path"]]})
    assert r.status_code == 200, r.text
    text, context, shown = worker.sent[-1]
    assert text == "Make it from these"
    assert "projects/coffee-ad/inputs/Pitch deck.pptx.txt" in context and "projects/coffee-ad/inputs/brief.pdf" in context
    assert shown == {"attachments": ["Pitch deck.pptx", "brief.pdf"]}

    client.post("/api/projects/coffee-ad/send", headers=H, json={"text": "", "attachments": [pdf["path"]]})
    assert worker.sent[-1][0] == "(See the attached files.)"


def test_attach_refusals(app):
    client, worker, projects = app
    assert client.post("/api/projects/coffee-ad/attachments?name=x.pdf", content=b"x").status_code == 403  # no header
    assert client.post("/api/projects/coffee-ad/attachments?name=run.exe", headers=H, content=b"x").status_code == 400
    assert client.post("/api/projects/coffee-ad/attachments?name=x.pdf", headers=H, content=b"").status_code == 400
    assert client.post("/api/projects/..%2Fstate/attachments?name=x.pdf", headers=H, content=b"x").status_code in (400, 404)
    bad = client.post("/api/projects/coffee-ad/attachments?name=x.pptx", headers=H, content=b"not a zip")
    assert bad.status_code == 400 and not list((projects / "coffee-ad" / "inputs").iterdir())
    # only files in this project's inputs/ can be named in a message
    (projects / "coffee-ad" / "notes.md").write_text("x", encoding="utf-8")
    for rel in ("notes.md", "inputs/../notes.md", "../other/inputs/a.pdf", "inputs/missing.pdf"):
        r = client.post("/api/projects/coffee-ad/send", headers=H, json={"text": "hi", "attachments": [rel]})
        assert r.status_code == 400, rel
    assert not worker.sent


def test_remove_before_sending(app):
    client, worker, projects = app
    path = client.post("/api/projects/coffee-ad/attachments?name=a.png", headers=H, content=b"png").json()["path"]
    assert client.delete(f"/api/projects/coffee-ad/attachments?path={path}", headers=H).json() == {"ok": True}
    assert not (projects / "coffee-ad" / "inputs" / "a.png").exists()
    assert client.delete("/api/projects/coffee-ad/attachments?path=../x", headers=H).status_code == 404
