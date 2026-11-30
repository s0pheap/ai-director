// One card per library entry, the "add a reference" cards, and the detail panel beside the grid.

import { useRef, useState } from "react";
import type { DragEvent, KeyboardEvent, ReactNode } from "react";
import { api, errorText, urls } from "../../api/client";
import type { Library } from "../../api/types";
import { Button, Frame, Icon, IconButton, ago, bytes, clock, label, useToast } from "../../ui";
import { familyOf, nameOf, shortDate, styleName, ytThumb } from "./items";
import type { Item } from "./items";

// ---------------------------------------------------------------- the grid card
export function Card({ item, lib, on, onPick, onPlay }: {
  item: Item; lib: Library | null; on: boolean; onPick: () => void; onPlay?: () => void;
}) {
  const key = (e: KeyboardEvent) => {
    if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      onPick();
    }
  };
  return (
    <div className={`look-card ${on ? "on" : ""}`} role="button" tabIndex={0} aria-pressed={on} onClick={onPick} onKeyDown={key}>
      <div className="look-card-media">
        <Media item={item} lib={lib} />
        {onPlay && (
          <IconButton icon="play" label={`Play ${nameOf(item)}`} className="look-play" solid
            onClick={(e) => { e.stopPropagation(); onPlay(); }} />
        )}
        {on && <span className="look-card-check"><Icon name="check" size={13} /></span>}
      </div>
      <div className="look-card-body">
        <b>{nameOf(item)}</b>
        <CardLine item={item} lib={lib} />
      </div>
    </div>
  );
}

function Media({ item, lib }: { item: Item; lib: Library | null }) {
  switch (item.tab) {
    case "lemo": {
      const s = item.v;
      return (
        <Frame src={s.poster ? urls.lemoPoster(s.slug) : null} alt=""
          tags={[...(s.category ? [{ text: s.category }] : []), ...(s.duration_s ? [{ text: clock(s.duration_s), at: "bottom" as const }] : [])]}>
          {!s.poster && <div className="frame-center"><Icon name="film" size={22} /></div>}
        </Frame>
      );
    }
    case "openmontage":
      return (
        <Frame tags={[{ text: "Playbook" }]}>
          <Palette colors={item.v.palette} />
        </Frame>
      );
    case "youtube": {
      const tagged = styleName(lib, item.v.style);
      return (
        <Frame src={item.v.thumb} alt="" tags={[{ text: <><Icon name="play" size={9} /> YouTube</>, at: "right", yt: true }, ...(tagged ? [{ text: tagged }] : [])]} />
      );
    }
    case "references": {
      const r = item.v;
      const tags = [{ text: "Reference" }, ...(r.saved ? [{ text: "Saved", at: "right" as const }] : [])];
      if (r.kind === "youtube" && r.video_id) return <Frame src={ytThumb(r.video_id)} alt="" tags={[...tags, { text: "YouTube", at: "bottom" as const, yt: true }]} />;
      return (
        <Frame tags={tags}>
          <div className="frame-center look-upload-art"><Icon name="film" size={24} /><span>{r.file || r.name}</span></div>
        </Frame>
      );
    }
  }
}

function CardLine({ item, lib }: { item: Item; lib: Library | null }) {
  switch (item.tab) {
    case "lemo":
      return (
        <>
          {item.v.line && <small className="look-clamp">{item.v.line}</small>}
          {item.v.uses.length > 0 && <small className="look-uses">{item.v.uses.slice(0, 3).join(" · ")}</small>}
        </>
      );
    case "openmontage":
      return (
        <>
          <small className="look-clamp">{item.v.mood ? label(item.v.mood) : ""}</small>
          {item.v.pace && <small className="look-uses">{label(item.v.pace)} pace</small>}
        </>
      );
    case "youtube": {
      const tagged = styleName(lib, item.v.style);
      return <small>{shortDate(item.v.published)}{tagged ? ` · ${tagged} look` : ""}</small>;
    }
    case "references":
      return <small>{item.v.kind === "upload" ? `Uploaded${item.v.size ? ` · ${bytes(item.v.size)}` : ""}` : "YouTube link"} · {ago(item.v.added)}</small>;
  }
}

export function Palette({ colors, big }: { colors: string[]; big?: boolean }) {
  const list = colors.length ? colors : ["transparent"];
  return (
    <div className={`look-palette ${big ? "big" : ""}`} aria-hidden="true">
      {list.map((c, i) => <i key={i} style={{ background: c }} />)}
    </div>
  );
}

// ---------------------------------------------------------------- "Let the agent propose"
export function AgentOption({ on, onPick }: { on: boolean; onPick: () => void }) {
  return (
    <button type="button" className={`look-agent ${on ? "on" : ""}`} aria-pressed={on} onClick={onPick}>
      <span className="look-agent-icon"><Icon name="sparkle" size={18} /></span>
      <span className="look-agent-text">
        <b>Let the agent propose</b>
        <small>It reads your request and suggests two or three looks that fit, then asks you.</small>
      </span>
      <span className={`look-radio ${on ? "on" : ""}`} aria-hidden="true">{on && <Icon name="check" size={12} />}</span>
    </button>
  );
}

// ---------------------------------------------------------------- adding references
export function AddReference({ onAdded }: { onAdded: (id: string) => void }) {
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [uploading, setUploading] = useState<string | null>(null);
  const [link, setLink] = useState("");
  const [linkError, setLinkError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const upload = async (file: File | undefined) => {
    if (!file) return;
    if (!/^video\//.test(file.type) && !/\.(mp4|mov|webm|mkv|m4v)$/i.test(file.name)) {
      toast("That file isn't a video. Use MP4, MOV or WebM.", "bad");
      return;
    }
    setUploading(file.name);
    try {
      const ref = await api.uploadReference(file);
      toast(`Added ${ref.name}`);
      onAdded(ref.id);
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setUploading(null);
      if (input.current) input.current.value = "";
    }
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    upload(e.dataTransfer.files[0]);
  };
  const addLink = async () => {
    if (!link.trim()) return;
    setAdding(true);
    setLinkError(null);
    try {
      const ref = await api.addYoutubeReference(link.trim());
      setLink("");
      toast(`Added ${ref.name}`);
      onAdded(ref.id);
    } catch (e) {
      setLinkError(errorText(e));
    } finally {
      setAdding(false);
    }
  };

  return (
    <div className="look-adders">
      <div
        className={`look-add look-drop ${drag ? "drag" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={drop}
      >
        <Icon name="upload" size={20} />
        <b>Upload a reference video</b>
        <small>MP4, MOV or WebM. The agent studies its pacing, colour, type and camera and builds the look from it. Drop a file here or choose one.</small>
        <input ref={input} type="file" accept="video/*,.mkv,.m4v" hidden onChange={(e) => upload(e.target.files?.[0])} />
        <Button size="sm" icon="upload" busy={!!uploading} onClick={() => input.current?.click()}>
          {uploading ? `Uploading ${uploading}…` : "Choose a file"}
        </Button>
      </div>
      <form className="look-add" onSubmit={(e) => { e.preventDefault(); addLink(); }}>
        <Icon name="link" size={20} />
        <b>Paste a YouTube link</b>
        <small>Any video whose look you want, yours or a public one.</small>
        <label className="sr-only" htmlFor="look-yt">YouTube link</label>
        <input id="look-yt" className="input" type="url" inputMode="url" placeholder="https://youtube.com/watch?v=…" value={link}
          onChange={(e) => { setLink(e.target.value); setLinkError(null); }} />
        {linkError && <span className="field-error">{linkError}</span>}
        <Button size="sm" type="submit" busy={adding} disabled={!link.trim()}>Add reference</Button>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------- detail panel
export function Detail({ item, agent, lib, pick, onPlay, onReload, onRemoved }: {
  item: Item | null; agent: boolean; lib: Library | null; pick: boolean;
  onPlay: () => void; onReload: () => Promise<void>; onRemoved: () => void;
}) {
  if (agent) {
    return (
      <div className="look-detail-in">
        <div className="look-detail-agent"><Icon name="sparkle" size={28} /></div>
        <h3>The agent proposes</h3>
        <div className="look-src">No look picked</div>
        <p className="look-text">The agent reads your request, then suggests two or three looks from the library (OpenMontage playbooks or Lemo-Opuscar styles) and asks you to choose before it makes anything.</p>
      </div>
    );
  }
  if (!item) {
    return (
      <div className="look-detail-in look-detail-none">
        <Icon name="film" size={26} />
        <b>{pick ? "Pick a look to preview it" : "Choose a look to see it"}</b>
        <span>Each card is a finished video made in that style. Click one to see its palette, pace and what it suits; press play to watch it.</span>
      </div>
    );
  }
  return (
    <div className="look-detail-in">
      <DetailMedia item={item} onPlay={onPlay} />
      <h3>{nameOf(item)}</h3>
      <div className="look-src">{familyOf(item)}</div>
      <DetailBody item={item} lib={lib} onReload={onReload} onRemoved={onRemoved} />
    </div>
  );
}

function DetailMedia({ item, onPlay }: { item: Item; onPlay: () => void }) {
  if (item.tab === "openmontage") return <div className="look-detail-pal"><Palette colors={item.v.palette} big /></div>;
  const src = item.tab === "lemo" ? (item.v.poster ? urls.lemoPoster(item.v.slug) : null)
    : item.tab === "youtube" ? item.v.thumb
    : item.v.kind === "youtube" && item.v.video_id ? ytThumb(item.v.video_id) : null;
  return (
    <button type="button" className="look-preview" onClick={onPlay} aria-label={`Play ${nameOf(item)}`}>
      <Frame src={src}>
        {!src && <div className="frame-center look-upload-art"><Icon name="film" size={26} /></div>}
        <span className="look-preview-play"><Icon name="play" size={20} /></span>
      </Frame>
    </button>
  );
}

function Row({ k, children }: { k: string; children: ReactNode }) {
  return <><dt>{k}</dt><dd>{children}</dd></>;
}

function DetailBody({ item, lib, onReload, onRemoved }: { item: Item; lib: Library | null; onReload: () => Promise<void>; onRemoved: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const run = async (what: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(what);
    try {
      await fn();
      await onReload();
      if (done) toast(done);
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(null);
    }
  };

  switch (item.tab) {
    case "lemo": {
      const s = item.v;
      return (
        <>
          {s.line && <p className="look-text">{s.line}</p>}
          <dl className="look-dl">
            {s.duration_s ? <Row k="Demo film">{clock(s.duration_s)}{s.film_cached ? " · ready to play" : " · downloads on first play"}</Row> : null}
            {s.uses.length > 0 && <Row k="Good for">{s.uses.join(", ")}</Row>}
            {s.needs.length > 0 && <Row k="Needs">{s.needs.join(", ")}</Row>}
          </dl>
          <p className="look-hint">The agent follows this style's own rules. The demo film shows its techniques, never the story you'll get.</p>
          <p className="look-credit">{s.credit}</p>
        </>
      );
    }
    case "openmontage": {
      const s = item.v;
      return (
        <>
          <dl className="look-dl">
            {s.mood && <Row k="Mood">{label(s.mood)}</Row>}
            {s.pace && <Row k="Pace">{label(s.pace)}</Row>}
            {s.best_for && <Row k="Best for">{s.best_for}</Row>}
          </dl>
          <p className="look-hint">An OpenMontage style playbook: palette, type, motion and pacing rules the agent applies to every scene.</p>
        </>
      );
    }
    case "youtube": {
      const v = item.v;
      return (
        <>
          <dl className="look-dl">
            <Row k="Published">{shortDate(v.published)}</Row>
          </dl>
          <label className="field-label" htmlFor="look-tag">Tag a style
            <span className="field-help">The look this video was made in. Picking the video then uses that style.</span>
          </label>
          <select id="look-tag" className="select" value={v.style ?? ""} disabled={busy === "tag"}
            onChange={(e) => {
              const style = e.target.value || null;
              run("tag", () => api.tagVideo(v.video_id, style), style ? `Tagged as ${styleName(lib, style)}` : "Tag removed");
            }}>
            <option value="">No style tagged</option>
            {lib && lib.openmontage.length > 0 && (
              <optgroup label="OpenMontage">
                {lib.openmontage.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </optgroup>
            )}
            {lib && lib.lemo.length > 0 && (
              <optgroup label="Lemo-Opuscar">
                {lib.lemo.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </optgroup>
            )}
          </select>
          {v.description && <p className="look-text look-desc">{v.description}</p>}
          <p className="look-hint">
            {v.style ? "Tagged: picking this video uses its style." : "Not tagged yet: the agent picks the closest style and says why."}{" "}
            <a href={v.url} target="_blank" rel="noreferrer">Open on YouTube <Icon name="external" size={11} /></a>
          </p>
        </>
      );
    }
    case "references": {
      const r = item.v;
      return (
        <>
          <dl className="look-dl">
            <Row k="Added">{ago(r.added)}</Row>
            {r.kind === "upload" && r.size ? <Row k="Size">{bytes(r.size)}</Row> : null}
            {r.kind === "youtube" && r.url ? <Row k="Link"><a href={r.url} target="_blank" rel="noreferrer">{r.url.replace(/^https?:\/\/(www\.)?/, "")}</a></Row> : null}
          </dl>
          <p className="look-hint">The agent pulls frames and sound from this video, writes a style for this project only, and shows you stills before any render.</p>
          <div className="look-detail-acts">
            {r.saved ? (
              <Button size="sm" icon="check" busy={busy === "save"} onClick={() => run("save", () => api.updateReference(r.id, { saved: false }), "No longer kept for the team")}>
                Saved for the team
              </Button>
            ) : (
              <Button size="sm" icon="library" busy={busy === "save"} onClick={() => run("save", () => api.updateReference(r.id, { saved: true }), "Saved to the team library")}>
                Save to team library
              </Button>
            )}
            <Button size="sm" variant="danger" icon="trash" busy={busy === "remove"}
              onClick={() => run("remove", async () => { await api.updateReference(r.id, { remove: true }); onRemoved(); }, "Reference removed")}>
              Remove
            </Button>
          </div>
          {!r.saved && <p className="look-hint look-hint-quiet">Not saved: it stays in My references on this PC. Saving keeps it for everyone using this library.</p>}
        </>
      );
    }
  }
}

