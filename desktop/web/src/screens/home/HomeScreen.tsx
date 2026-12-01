// OWNER: agent "look" (see desktop/web/CONTRACT.md).
// Home: one calm prompt, the kind of video and its format, then the recent projects.
// Send stores the draft and goes to Pick a look; nothing is started from here.

import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { urls } from "../../api/client";
import { slugFor, useApp } from "../../app/store";
import type { Draft, ProjectItem } from "../../app/store";
import { Button, Dot, Frame, Icon, IconButton, Segmented, ago, label, useToast } from "../../ui";
import { AttachButton, AttachChips, checkFiles, useDropFiles } from "../project/studio/Attach";
import "./home.css";

type Format = Draft["format"];

/** The kinds of video offered as chips, with a sample request shown as the placeholder. */
const KINDS: { id: string; path: string; idea: string }[] = [
  { id: "Anything", path: "M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z", idea: "Describe your video, paste a script or a link…" },
  { id: "Product ad", path: "M4 7h16v10H4zM8 21h8M12 17v4", idea: "A 30-second ad for our coffee brand Ritual: warm dawn mood, five scenes, calm voice-over, end on the logo." },
  { id: "Explainer", path: "M3 4h18M5 4v10h14V4M12 14v3M8.5 21l3.5-4 3.5 4", idea: "Explain how our app turns meeting notes into tasks in 60 seconds, friendly voice, clean diagrams." },
  { id: "Short story", path: "M5 4h10l4 4v12H5zM14 4v5h5M8 13h8M8 17h5", idea: "A two-minute animated story about a lighthouse keeper who befriends a storm." },
  { id: "Social reel", path: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2", idea: "A 20-second vertical reel for our product launch: bold type, hook in the first two seconds." },
];
const FORMATS: { id: Format; label: string }[] = [
  { id: "16:9", label: "16:9" },
  { id: "9:16", label: "9:16" },
  { id: "1:1", label: "1:1" },
];

export function HomeScreen() {
  const { go, projects, ready, draft, setDraft } = useApp();
  const [text, setText] = useState(draft?.text ?? "");
  const [pipeline, setPipeline] = useState(draft?.pipeline ?? "Anything");
  const [format, setFormat] = useState<Format>(draft?.format ?? "16:9");
  const box = useRef<HTMLTextAreaElement>(null);
  const toast = useToast();
  // kept here until Pick a look starts the project, which uploads them into it
  const [files, setFiles] = useState<File[]>(draft?.files ?? []);
  const addFiles = (picked: File[]) => {
    const { ok, problems } = checkFiles(picked, files.length);
    problems.forEach((p) => toast(p, "bad"));
    if (ok.length) setFiles((list) => [...list, ...ok]);
  };
  const drop = useDropFiles(addFiles, !ready);

  useEffect(() => {
    if (ready) box.current?.focus();
  }, [ready]);

  const canSend = ready && (text.trim().length > 0 || files.length > 0);
  const send = () => {
    if (!canSend) return;
    const t = text.trim() || "Make a video from the attached files.";
    // Coming back from "Edit request" keeps the id picked before, unless the request changed.
    const project = draft && draft.text === t ? draft.project : slugFor(t, projects.map((p) => p.id));
    setDraft({ text: t, pipeline, format, project, files });
    go({ view: "look" });
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };
  const kind = KINDS.find((k) => k.id === pipeline) ?? KINDS[0];

  return (
    <div className="home">
      <div className="home-hero">
        <h1 className="home-title">What are we making?</h1>
        <p className="home-sub">Tell the agent what to make. It plans, generates and edits; you approve each step.</p>

        <form className={`home-composer ${drop.over ? "attach-drop" : ""}`} onSubmit={(e) => { e.preventDefault(); send(); }} {...drop.props}>
          <div className="home-bar">
            {ready ? (
              <>
                <span><Icon name="sparkle" size={13} />You pick the look next</span>
              </>
            ) : (
              <span className="home-bar-warn">
                <Dot tone="wait" />A few things still need setting up before the first video.
                <Button size="sm" variant="ghost" onClick={() => go({ view: "setup" })}>Open Setup</Button>
              </span>
            )}
          </div>
          <label className="sr-only" htmlFor="home-text">Describe your video</label>
          <textarea
            id="home-text"
            ref={box}
            className="home-text"
            value={text}
            placeholder={kind.idea}
            disabled={!ready}
            rows={3}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
          />
          <AttachChips
            items={files.map((f, i) => ({ key: `${i}-${f.name}`, name: f.name, state: "ready" as const }))}
            onRemove={(key) => setFiles((list) => list.filter((f, i) => `${i}-${f.name}` !== key))}
          />
          <div className="home-row">
            <AttachButton onFiles={addFiles} disabled={!ready} />
            <span className="home-row-label">Format</span>
            <Segmented options={FORMATS} value={format} onChange={setFormat} />
            <span className="home-hint">Enter to continue · Shift+Enter for a new line</span>
            <IconButton type="submit" icon="send" label="Next: pick a look" solid disabled={!canSend} className="home-send" />
          </div>
        </form>

        <div className="home-chips" role="radiogroup" aria-label="Kind of video">
          {KINDS.map((k) => (
            <button
              key={k.id}
              type="button"
              role="radio"
              aria-checked={k.id === pipeline}
              className={`chip ${k.id === pipeline ? "on" : ""}`}
              onClick={() => { setPipeline(k.id); box.current?.focus(); }}
            >
              <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d={k.path} /></svg>
              {k.id}
            </button>
          ))}
        </div>
      </div>

      <section className="home-recent" aria-label="Recent projects">
        <h2>Recent projects <span>poster frames from each production</span></h2>
        {projects.length === 0 ? (
          <div className="home-none">Nothing yet. Your first video will show up here.</div>
        ) : (
          <div className="home-grid">
            {projects.slice(0, 12).map((p) => <Poster key={p.id} p={p} onOpen={() => go({ view: "project", project: p.id, tab: "studio" })} />)}
          </div>
        )}
      </section>
    </div>
  );
}

function Poster({ p, onOpen }: { p: ProjectItem; onOpen: () => void }) {
  const tag = p.pending > 0
    ? { text: <span className="home-tag"><Dot tone="wait" />Needs you · {p.pending}</span> }
    : p.busy
      ? { text: <span className="home-tag"><Dot tone="run" />Working</span> }
      : null;
  const sub = p.busy ? "Working now" : p.activeStage ? label(p.activeStage) : ago(p.lastActivity);
  return (
    <button type="button" className={`home-poster ${p.pending > 0 ? "hot" : ""}`} onClick={onOpen} title={p.title}>
      <Frame src={p.poster ? urls.thumb(p.id, p.poster, 480) : null} tags={tag ? [tag] : undefined} className="home-frame">
        {!p.poster && <div className="frame-center"><Icon name="film" size={22} /></div>}
      </Frame>
      <span className="home-cap">
        <b>{p.title}</b>
        <small>{p.pipeline ? `${label(p.pipeline)} · ` : ""}{sub}</small>
      </span>
    </button>
  );
}
