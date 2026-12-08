// Changing scenes: the strip to order them, the form for one of them, and sending the list to the agent.
// Nothing here touches the video. The changes are a list the agent works through once it is sent.
import { useEffect, useRef, useState } from "react";
import type { DragEvent } from "react";
import { errorText } from "../../../api/client";
import type { SceneDraft, Timeline, TimelineScene } from "../../../api/types";
import { useApp } from "../../../app/store";
import { Button, Field, IconButton, Modal, clock } from "../../../ui";
import { secs } from "../board/common";
import { scenePicture } from "./Tracks";
import { newItem } from "./useSceneDraft";
import type { Item } from "./useSceneDraft";

const MIN_S = 0.5;
const MAX_S = 600;
const tenth = (n: number) => Math.round(n * 10) / 10;
const lengthOf = (s: TimelineScene) => tenth(s.end - s.start);
const flat = (s: string | null | undefined) => (s ?? "").split(/\s+/).filter(Boolean).join(" ");

/** What is different about one scene, in a word or two each. */
function marks(item: Item, scene: TimelineScene | null, moved: boolean): string[] {
  if (item.removed) return ["Removed"];
  if (!scene) return ["New"];
  return [
    moved && "Moved",
    item.words != null && flat(item.words) !== flat(scene.words) && "Words",
    item.seconds != null && item.seconds !== lengthOf(scene) && secs(item.seconds),
    !!item.note?.trim() && "Note",
  ].filter((m): m is string => !!m);
}

// ---------------------------------------------------------------- the strip
export function SceneStrip({ project, data, items, moved, selected, onSelect, onChange }: {
  project: string; data: Timeline; items: Item[]; moved: number[]; selected: string | null;
  onSelect: (item: Item) => void; onChange: (items: Item[]) => void;
}) {
  const [drag, setDrag] = useState<string | null>(null);
  const [drop, setDrop] = useState<number | null>(null); // the gap before this card
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    list.current?.querySelector<HTMLElement>(".tl-card.on")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [selected, items.length]);

  const over = (e: DragEvent<HTMLLIElement>, i: number) => {
    if (!drag) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const box = e.currentTarget.getBoundingClientRect();
    setDrop(e.clientX < box.left + box.width / 2 ? i : i + 1);
  };
  const end = () => {
    setDrag(null);
    setDrop(null);
  };
  const put = (e: DragEvent) => {
    e.preventDefault();
    const at = items.findIndex((x) => x.key === drag);
    if (at >= 0 && drop != null && drop !== at && drop !== at + 1) {
      const rest = items.filter((_, i) => i !== at);
      rest.splice(drop > at ? drop - 1 : drop, 0, items[at]);
      onChange(rest);
    }
    end();
  };
  const add = () => {
    const item = newItem();
    onChange([...items, item]);
    onSelect(item);
  };

  return (
    <section className="tl-edit" aria-label="Scenes to change">
      <ol className="tl-strip" ref={list} onDrop={put} onDragOver={(e) => drag && e.preventDefault()}>
        {items.map((item, i) => {
          const scene = item.from == null ? null : data.scenes[item.from] ?? null;
          const pic = scene && scenePicture(project, data, scene);
          const name = scene?.title ?? (item.note?.trim() || "New scene");
          const tags = marks(item, scene, item.from != null && moved.includes(item.from));
          const length = item.seconds ?? (scene ? lengthOf(scene) : null);
          return (
            <li key={item.key} draggable onDragStart={(e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", name); setDrag(item.key); }}
              onDragEnd={end} onDragOver={(e) => over(e, i)}
              className={[drag === item.key && "drag", drop === i && "before", drop === i + 1 && i === items.length - 1 && "after"].filter(Boolean).join(" ")}>
              <button type="button" className={["tl-card", item.key === selected && "on", item.removed && "gone", !scene && "new"].filter(Boolean).join(" ")}
                aria-pressed={item.key === selected} onClick={() => onSelect(item)} title={name}>
                <span className="tl-card-pic">
                  {pic && <img key={pic} src={pic} alt="" loading="lazy" draggable={false} onError={(e) => (e.currentTarget.style.display = "none")} />}
                  {tags.length > 0 && <span className="tl-card-tags">{tags.map((t) => <i key={t}>{t}</i>)}</span>}
                </span>
                <span className="tl-card-name"><b>{scene ? item.from! + 1 : "+"}</b> {name}</span>
                <span className="tl-card-time">{length != null ? secs(length) : "Any length"}</span>
              </button>
            </li>
          );
        })}
        <li className="tl-add"><Button icon="plus" size="sm" onClick={add}>Add a scene</Button></li>
      </ol>
      <p className="tl-tip">Drag scenes into the order you want. The video changes only after you send your changes to the agent.</p>
    </section>
  );
}

// ---------------------------------------------------------------- one scene
export function SceneForm({ data, items, selected, onSelect, onChange }: {
  data: Timeline; items: Item[]; selected: string | null; onSelect: (item: Item | null) => void; onChange: (items: Item[]) => void;
}) {
  const at = items.findIndex((x) => x.key === selected);
  const item = items[at];
  if (!item) return <aside className="tl-info"><p className="muted">Pick a scene below to change it.</p></aside>;
  const scene = item.from == null ? null : data.scenes[item.from];

  const set = (more: Partial<Item>) => onChange(items.map((x) => (x.key === item.key ? { ...x, ...more } : x)));
  const move = (to: number) => {
    const rest = items.filter((_, i) => i !== at);
    rest.splice(to, 0, item);
    onChange(rest);
  };
  const addAfter = () => {
    const next = newItem();
    onChange([...items.slice(0, at + 1), next, ...items.slice(at + 1)]);
    onSelect(next);
  };
  const remove = () => {
    if (scene) return set({ removed: true });
    onChange(items.filter((x) => x.key !== item.key));
    onSelect(items[at - 1] ?? items[at + 1] ?? null);
  };

  const words = item.words ?? scene?.words ?? "";
  const length = item.seconds ?? (scene ? lengthOf(scene) : null);
  const talk = item.words != null || item.seconds != null ? talkTime(data, words) : null;
  return (
    <aside className="tl-info tl-form" aria-label="Change this scene">
      <div className="tl-form-top">
        <small>{scene ? `Scene ${item.from! + 1} · ${clock(scene.start)}–${clock(scene.end)}` : "New scene"}</small>
        <span>
          <IconButton icon="back" size="sm" label="Move earlier" disabled={at === 0} onClick={() => move(at - 1)} />
          <IconButton icon="next" size="sm" label="Move later" disabled={at === items.length - 1} onClick={() => move(at + 1)} />
          <IconButton icon="plus" size="sm" label="Add a scene after this one" onClick={addAfter} />
          {!item.removed && <IconButton icon="trash" size="sm" label={scene ? "Remove this scene" : "Remove this new scene"} onClick={remove} />}
        </span>
      </div>
      {scene && <h3>{scene.title}</h3>}
      {item.removed ? (
        <>
          <p>This scene will be taken out of the video.</p>
          <p><Button size="sm" icon="refresh" onClick={() => set({ removed: undefined })}>Keep it</Button></p>
        </>
      ) : (
        <>
          {!scene && (
            <Field label="What it shows" htmlFor="tl-note">
              <textarea id="tl-note" className="textarea" rows={3} maxLength={2000} value={item.note ?? ""} autoFocus
                placeholder="For example: the team in the lab, waving at the camera" onChange={(e) => set({ note: e.target.value })} />
            </Field>
          )}
          <Field label="Words" htmlFor="tl-words">
            <textarea id="tl-words" className="textarea" rows={5} maxLength={4000} value={words}
              placeholder="What is said. Leave empty for a scene without words." onChange={(e) => set({ words: e.target.value })} />
          </Field>
          {scene && item.words != null && flat(item.words) !== flat(scene.words) && (
            <button type="button" className="tl-undo" onClick={() => set({ words: undefined })}>Put the old words back</button>
          )}
          <Field label="Length" htmlFor="tl-secs">
            <Seconds key={item.key} value={length} old={scene ? lengthOf(scene) : null} onChange={(seconds) => set({ seconds })} />
          </Field>
          {talk != null && length != null && talk > length * 1.1 + 0.5 && (
            <p className="tl-long">These words take about {Math.round(talk)} s to say. Use fewer words or make the scene longer.</p>
          )}
          {scene && (
            <Field label="Anything else to change" htmlFor="tl-note">
              <textarea id="tl-note" className="textarea" rows={3} maxLength={2000} value={item.note ?? ""}
                placeholder="For example: a darker sky, slower zoom" onChange={(e) => set({ note: e.target.value })} />
            </Field>
          )}
        </>
      )}
    </aside>
  );
}

/** How long these words take at this video's own speaking speed (null: it has no voice to measure). */
function talkTime(data: Timeline, words: string): number | null {
  if (!data.voice.length || !data.captions.length) return null;
  const letters = (s: string) => s.replace(/\s/g, "").length;
  const items = data.captions[0].items;
  const said = items.reduce((n, c) => n + letters(c.text), 0);
  // one clip per line: the clips are the talking; one long voice track: the captions are the best guess
  const spoken = (data.voice.length > 1 ? data.voice : items).reduce((n, c) => n + c.end - c.start, 0);
  return said > 20 && spoken > 2 ? (letters(words) * spoken) / said : null;
}

/** Seconds as typed; only a length that makes sense is taken. */
function Seconds({ value, old, onChange }: { value: number | null; old: number | null; onChange: (s: number | undefined) => void }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  const n = tenth(Number(text.replace(",", ".")));
  const ok = text.trim() !== "" && n >= MIN_S && n <= MAX_S;
  useEffect(() => { // changed from outside (cleared); not while the box is empty to type a new number
    setText((now) => (now.trim() && tenth(Number(now.replace(",", "."))) !== value ? String(value ?? "") : now));
  }, [value]);
  const type = (t: string) => {
    setText(t);
    const v = tenth(Number(t.replace(",", ".")));
    if (!t.trim()) onChange(undefined);
    else if (v >= MIN_S && v <= MAX_S) onChange(v === old ? undefined : v);
  };
  return (
    <span className="tl-secs">
      <input id="tl-secs" className="input" inputMode="decimal" autoComplete="off" value={text} onChange={(e) => type(e.target.value)}
        onBlur={() => !ok && setText(value == null ? "" : String(value))} aria-invalid={text.trim() !== "" && !ok} />
      <span>seconds{old != null && ok && n !== old ? ` (now ${old})` : old == null ? " (empty: the agent decides)" : ""}</span>
    </span>
  );
}

// ---------------------------------------------------------------- the changes so far
const changes = (n: number) => `${n} ${n === 1 ? "change" : "changes"}`;

export function DraftBar({ draft, editing, saving, error, onEdit, onSend, onClear, onShow }: {
  draft: SceneDraft | null; editing: boolean; saving: boolean; error: string | null;
  onEdit: () => void; onSend: () => void; onClear: () => void; onShow: (render: string) => void;
}) {
  const [look, setLook] = useState(false);
  const [asking, setAsking] = useState(false);
  const other = draft?.state === "other";
  const stale = draft?.state === "stale";
  if (!draft && !editing) return null;
  return (
    <div className="tl-draft" role="status">
      <span className="tl-draft-text">
        {error ? <span className="bad">Not saved: {error}</span>
          : !draft ? "No changes yet"
            : other ? `You have ${changes(draft.count)} on ${draft.render?.split("/").pop()} that you haven't sent.`
              : stale ? `The scenes are different now, so your ${changes(draft.count)} can't be sent any more.`
                : <><b>{changes(draft.count)}</b> {draft.count === 1 ? "isn't" : "aren't"} sent yet{editing && <i>{saving ? "Saving…" : "Saved"}</i>}</>}
      </span>
      {draft && <Button size="sm" variant="ghost" onClick={() => (stale ? setLook(true) : setAsking(true))}>{stale ? "See them" : "Clear"}</Button>}
      {other && <Button size="sm" onClick={() => onShow(draft!.render!)}>Show them</Button>}
      {stale && <Button size="sm" onClick={() => setAsking(true)}>Clear</Button>}
      {draft?.state === "here" && !editing && <Button size="sm" onClick={onEdit}>Keep editing</Button>}
      {(!draft || draft.state === "here") && (
        <Button size="sm" variant="primary" icon="send" disabled={!draft} onClick={onSend}>Send to the agent</Button>
      )}
      {asking && draft && (
        <Modal title={`Clear ${changes(draft.count)}?`} onClose={() => setAsking(false)} actions={<>
          <Button variant="ghost" onClick={() => setAsking(false)}>Keep them</Button>
          <Button variant="danger" icon="trash" onClick={() => { setAsking(false); onClear(); }}>Clear</Button>
        </>}>
          <p className="muted">The video stays as it is. This can't be undone.</p>
        </Modal>
      )}
      {look && draft && (
        <Modal title="Your changes" onClose={() => setLook(false)} actions={<Button onClick={() => setLook(false)}>Close</Button>}>
          <p className="muted">The scene numbers are the old ones. Copy what you still want, then tell the agent in the Studio tab or change the new scenes.</p>
          <pre className="tl-message">{draft.message}</pre>
        </Modal>
      )}
    </div>
  );
}

/** The last look before the agent starts: the message, word for word. */
export function SendDialog({ project, draft, onClose, onSend }: { project: string; draft: SceneDraft; onClose: () => void; onSend: () => Promise<void> }) {
  const { projects, ready, status } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const item = projects.find((p) => p.id === project);
  const stop = !ready ? "Finish Setup first." : draft.problem
    ?? (item?.pending ? "The agent is waiting for your answer. Answer it first. Your changes stay here."
      : item?.busy ? "The agent is working on this project. Send this when it's done. Your changes stay here." : null);
  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      await onSend();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return (
    <Modal title="Send these changes?" onClose={() => !busy && onClose()} actions={<>
      <Button variant="ghost" onClick={onClose} disabled={busy}>Not yet</Button>
      <Button variant="primary" icon="send" busy={busy} disabled={!!stop} onClick={send}>Send to the agent</Button>
    </>}>
      <p className="muted">
        This starts the agent, which uses your Claude plan. It remakes the parts you changed, and that can take a while.{" "}
        {status?.app.approvals === "full" ? "Approvals are on Full auto, so it won't ask before steps that cost money." : "It asks before steps that cost money, unless you chose Always for them."}
      </p>
      <pre className="tl-message">{draft.message}</pre>
      {(error || stop) && <p className="field-error">{error || stop}</p>}
    </Modal>
  );
}
