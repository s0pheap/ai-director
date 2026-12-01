"""Files the person attaches to a message: slides, PDFs, documents, pictures.

They go into the project's own folder, ``projects/<project>/inputs/``, which the agent may already
read. PDFs, pictures and plain text the agent reads as they are. Slides (.pptx) and Word documents
(.docx) it cannot read directly, so their text is also written next to them as ``<name>.txt``
(standard library only: they are zip files of XML).

The message then tells the agent which files came with it and where they are.
"""

from __future__ import annotations

import html
import re
import zipfile
from pathlib import Path

MAX_SIZE = 100 * 1024 * 1024        # per file
MAX_PER_MESSAGE = 10
MAX_XML = 30 * 1024 * 1024          # per part inside a .pptx/.docx (zip bombs)
MAX_TEXT = 2_000_000                # characters written to the .txt

KINDS = {
    ".pdf": "a PDF",
    ".pptx": "a slide deck",
    ".docx": "a Word document",
    ".txt": "a text file", ".md": "a text file", ".csv": "a table (CSV)", ".json": "a JSON file",
    ".png": "a picture", ".jpg": "a picture", ".jpeg": "a picture", ".webp": "a picture", ".gif": "a picture",
}
INPUTS = "inputs"
_UNSAFE = re.compile(r"[^\w.\- ()]+", re.UNICODE)


class AttachmentError(ValueError):
    """Something the person can fix (wrong type, too big): shown as it is."""


def clean_name(name: str) -> str:
    """A safe file name with an allowed extension, or AttachmentError."""
    base = Path(str(name).replace("\\", "/")).name.strip()
    stem, ext = Path(base).stem, Path(base).suffix.lower()
    if ext not in KINDS:
        if ext in (".ppt", ".doc", ".key", ".pages"):
            raise AttachmentError(f"{base}: save it as .pptx, .docx or PDF first, then attach that")
        raise AttachmentError(f"{base or 'that file'}: attach slides (.pptx), PDFs, Word (.docx), text or pictures")
    stem = _UNSAFE.sub("_", stem).strip(" ._")[:80] or "file"
    return stem + ext


def target(project_dir: Path, name: str) -> Path:
    """Where an upload goes: inputs/<name>, or <name>-2 ... when that is taken."""
    folder = project_dir / INPUTS
    folder.mkdir(parents=True, exist_ok=True)
    name = clean_name(name)
    stem, ext = Path(name).stem, Path(name).suffix
    path, n = folder / name, 2
    while path.exists() or path.with_name(path.name + ".part").exists():
        path, n = folder / f"{stem}-{n}{ext}", n + 1
    return path


def _read(zf: zipfile.ZipFile, name: str) -> str:
    """One part of the zip as text ("" when missing); refuses parts that unpack huge."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        return ""
    if info.file_size > MAX_XML:
        raise AttachmentError("this file is too big inside to read its text")
    return zf.read(info).decode("utf-8", "replace")


def _rels(zf: zipfile.ZipFile, rels_name: str, base: str) -> dict[str, str]:
    """Relationship id -> part name, from a .rels file (Target is relative to ``base``)."""
    out = {}
    for tag in re.findall(r"<Relationship\b[^>]*>", _read(zf, rels_name)):
        rid, tgt = re.search(r'\bId="([^"]+)"', tag), re.search(r'\bTarget="([^"]+)"', tag)
        if rid and tgt:
            parts: list[str] = []
            for piece in (tgt.group(1).lstrip("/") if tgt.group(1).startswith("/") else f"{base}/{tgt.group(1)}").split("/"):
                if piece == "..":
                    if parts:
                        parts.pop()
                elif piece and piece != ".":
                    parts.append(piece)
            out[rid.group(1)] = "/".join(parts)
    return out


def _slide_parts(zf: zipfile.ZipFile) -> list[str]:
    """Slide part names in the order the deck shows them (presentation.xml), else by number."""
    rels = _rels(zf, "ppt/_rels/presentation.xml.rels", "ppt")
    ordered = [rels[r] for r in re.findall(r'<p:sldId\b[^>]*\br:id="([^"]+)"', _read(zf, "ppt/presentation.xml"))
               if r in rels]
    if ordered:
        return ordered
    found = [(int(m.group(1)), i.filename) for i in zf.infolist()
             if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", i.filename))]
    return [name for _, name in sorted(found)]


def _notes_part(zf: zipfile.ZipFile, slide: str) -> str:
    folder, name = slide.rsplit("/", 1)
    for target in _rels(zf, f"{folder}/_rels/{name}.rels", folder).values():
        if "/notesSlides/" in f"/{target}":
            return target
    return ""


def _paragraphs(xml: str, para: str, text: str) -> list[str]:
    lines = []
    for p in re.findall(rf"<{para}\b[^>]*>(.*?)</{para}>", xml, re.S):
        line = "".join(html.unescape(t) for t in re.findall(rf"<{text}\b[^>]*>(.*?)</{text}>", p, re.S)).strip()
        if line:
            lines.append(line)
    return lines


def extract_text(path: Path) -> str | None:
    """The text of a .pptx (slide by slide, with speaker notes) or .docx; None for other files."""
    ext = path.suffix.lower()
    if ext not in (".pptx", ".docx"):
        return None
    try:
        with zipfile.ZipFile(path) as zf:
            if ext == ".docx":
                lines = _paragraphs(_read(zf, "word/document.xml"), "w:p", "w:t")
                return "\n\n".join(lines)[:MAX_TEXT]
            out = []
            for n, slide in enumerate(_slide_parts(zf), start=1):
                out.append(f"--- Slide {n} ---")
                out.extend(_paragraphs(_read(zf, slide), "a:p", "a:t") or ["(no text on this slide)"])
                notes = _notes_part(zf, slide)
                spoken = [line for line in _paragraphs(_read(zf, notes) if notes else "", "a:p", "a:t")
                          if not line.isdigit()]
                if spoken:
                    out.append("Speaker notes: " + " ".join(spoken))
                out.append("")
            return "\n".join(out)[:MAX_TEXT]
    except zipfile.BadZipFile as exc:
        raise AttachmentError(f"{path.name} could not be opened: is it really a {ext} file?") from exc


def finish(project_dir: Path, part: Path, final: Path) -> dict:
    """An upload has arrived as ``part``: keep it as ``final``, write its text next to it."""
    part.replace(final)
    has_text = False
    try:
        text = extract_text(final)
    except AttachmentError:
        final.unlink(missing_ok=True)
        raise
    if text is not None:
        final.with_name(final.name + ".txt").write_text(text, encoding="utf-8")
        has_text = True
    return {"path": f"{INPUTS}/{final.name}", "name": final.name, "size": final.stat().st_size, "text": has_text}


def resolve(project_dir: Path, rel: str) -> Path:
    """An attachment path from the page, checked: a file directly in this project's inputs/."""
    path = (project_dir / str(rel)).resolve()
    folder = (project_dir / INPUTS).resolve()
    if path.parent != folder or not path.is_file() or path.suffix.lower() not in KINDS:
        raise AttachmentError(f"attachment not found: {rel}")
    return path


def remove(project_dir: Path, rel: str) -> None:
    path = resolve(project_dir, rel)
    path.with_name(path.name + ".txt").unlink(missing_ok=True)
    path.unlink(missing_ok=True)


def instruction(project: str, project_dir: Path, rels: list[str]) -> tuple[str, list[str]]:
    """What the agent is told about the attached files, and their names for the chat."""
    if not isinstance(rels, list) or len(rels) > MAX_PER_MESSAGE:
        raise AttachmentError(f"attach at most {MAX_PER_MESSAGE} files to one message")
    lines, names = [], []
    for rel in rels:
        path = resolve(project_dir, rel)
        where = f"projects/{project}/{INPUTS}/{path.name}"
        kind = KINDS[path.suffix.lower()]
        sidecar = path.with_name(path.name + ".txt")
        if sidecar.is_file():
            lines.append(f"- {where}: {kind}; its text (slide by slide for a deck) is in {where}.txt")
        elif path.suffix.lower() == ".pdf":
            lines.append(f"- {where}: {kind}; read it with the Read tool (in page ranges when it is long)")
        else:
            lines.append(f"- {where}: {kind}")
        names.append(path.name)
    if not lines:
        return "", []
    text = ("The person attached these files to this message. Read them before you answer and use them as the "
            "source for the video (content, facts, wording, brand); say if one cannot be read.\n" + "\n".join(lines))
    return text, names
