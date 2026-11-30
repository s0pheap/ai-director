// OWNER: agent "studio" (see desktop/web/CONTRACT.md).
// The "Needs you" column: the agent's open questions, permission requests (paid or risky tools)
// and stage checkpoints. Answering removes the card at once; it comes back if the answer fails.

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { TabProps } from "../ProjectScreen";
import { api, errorText, urls } from "../../../api/client";
import { useLive } from "../../../api/live";
import type { CardAnswer, CheckpointCard, PendingCard, PermissionCard, QuestionCard } from "../../../api/types";
import { useApp } from "../../../app/store";
import { Badge, Button, Frame, Icon, IconButton, ago, label, useToast } from "../../../ui";
import type { IconName } from "../../../ui";
import "./needs.css";

type Answer = (card: PendingCard, answer: CardAnswer) => void;

export function NeedsPanel({ project, board, reloadBoard }: TabProps) {
  const { refreshProjects } = useApp();
  const toast = useToast();
  const tick = useLive(project, ["cards"]);
  const [cards, setCards] = useState<PendingCard[] | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const live = useRef(true);

  const load = useCallback(() => {
    api.pending(project).then(setCards).catch(() => setCards((c) => c ?? []));
  }, [project]);
  useEffect(load, [load, tick]);
  useEffect(() => {
    live.current = true;
    return () => void (live.current = false);
  }, []);

  const answer: Answer = (card, a) => {
    setHidden((s) => new Set(s).add(card.id));
    api.answer(project, card.id, a)
      .then(() => {
        refreshProjects();
        if (card.kind === "checkpoint") reloadBoard();
        load();
      })
      .catch((e) => {
        if (!live.current) return;
        setHidden((s) => {
          const next = new Set(s);
          next.delete(card.id);
          return next;
        });
        toast(`Couldn't send your answer: ${errorText(e)}`, "bad");
      });
  };

  const open = (cards || []).filter((c) => !hidden.has(c.id));
  return (
    <div className="needs">
      <header className="needs-head">
        <h2>Needs you</h2>
        <Badge n={open.length} />
      </header>
      {cards !== null && open.length === 0 ? (
        <div className="needs-calm">
          <span className="needs-calm-mark"><Icon name="check" size={15} /></span>
          <div>
            <b>Nothing needs you right now</b>
            <span>Questions, approvals and paid steps show up here.</span>
          </div>
        </div>
      ) : (
        <div className="needs-list">
          {open.map((c) =>
            c.kind === "question" ? <Question key={c.id} card={c} onAnswer={answer} />
              : c.kind === "permission" ? <Permission key={c.id} card={c} onAnswer={answer} />
                : <Checkpoint key={c.id} card={c} onAnswer={answer} project={project} hasStoryboard={!!board?.storyboard?.scenes.length} />,
          )}
        </div>
      )}
      <ForgetAlways project={project} tick={cards} />
    </div>
  );
}

/** "Always allow" answers this project remembers, and a way to forget them. */
function ForgetAlways({ project, tick }: { project: string; tick: unknown }) {
  const toast = useToast();
  const [count, setCount] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.approvals(project).then((r) => setCount(r.rules.length)).catch(() => {});
  }, [project, tick]);
  if (!count) return null;
  const forget = async () => {
    setBusy(true);
    try {
      await api.forgetApprovals(project);
      setCount(0);
      toast("Forgotten: the agent asks again next time.");
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="needs-always">
      <Icon name="shield" size={13} />
      <span>{count === 1 ? "1 thing is" : `${count} things are`} always allowed in this project.</span>
      <Button size="sm" variant="ghost" busy={busy} onClick={forget}>Forget</Button>
    </div>
  );
}

// ---------------------------------------------------------------- pieces
function Shell({ icon, kind, created, hot, children }: { icon: IconName; kind: ReactNode; created: number; hot?: boolean; children: ReactNode }) {
  return (
    <article className={`card needs-card ${hot ? "hot" : ""}`}>
      <div className="needs-kind">
        <span className="card-kind"><Icon name={icon} size={13} />{kind}</span>
        <span className="needs-when">{ago(created)}</span>
      </div>
      {children}
    </article>
  );
}

const toolName = (n: string) => n.replace(/^mcp__openmontage__/, "").replace(/^mcp__[^_]+__/, "");

// ---- question: options as buttons + your own words
function Question({ card, onAnswer }: { card: QuestionCard; onAnswer: Answer }) {
  const [own, setOwn] = useState("");
  const submit = () => {
    const t = own.trim();
    if (t) onAnswer(card, { text: t.slice(0, 2000) });
  };
  return (
    <Shell icon="question" kind="Question" created={card.created}>
      <h3 className="needs-title">{card.question}</h3>
      {card.context && <p className="needs-text">{card.context}</p>}
      {!!card.options?.length && (
        <div className="needs-opts">
          {card.options.map((o) => (
            <button key={o.label} className="needs-opt" onClick={() => onAnswer(card, { text: o.label })}>
              <span>{o.label}</span>
              {o.description && <small>{o.description}</small>}
            </button>
          ))}
        </div>
      )}
      <form className="needs-own" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <input
          className="input needs-input"
          value={own}
          maxLength={2000}
          placeholder={card.options?.length ? "Or answer in your own words" : "Your answer"}
          aria-label="Your answer"
          onChange={(e) => setOwn(e.target.value)}
        />
        <IconButton type="submit" icon="send" label="Send answer" size="sm" solid disabled={!own.trim()} />
      </form>
    </Shell>
  );
}

// ---- permission: allow once / always / deny (with an optional note)
function Permission({ card, onAnswer }: { card: PermissionCard; onAnswer: Answer }) {
  const k = card.card;
  const [noting, setNoting] = useState(false);
  const [note, setNote] = useState("");
  const name = toolName(card.tool_name);
  const what = k.what || (card.input != null ? JSON.stringify(card.input) : "");
  return (
    <Shell icon="shield" kind={<>Permission · {name}</>} created={card.created} hot={!!k.risk}>
      <h3 className="needs-title">{k.title || `Allow ${name}?`}</h3>
      {k.why && <p className="needs-text"><span className="needs-said">The agent says</span> {k.why}</p>}
      {what && <code className="needs-code">{what}{k.cut ? "\n… (shortened)" : ""}</code>}
      {k.risk && <div className="needs-risk"><Icon name="shield" size={13} />{k.risk}. It asks every time.</div>}
      <div className="needs-acts">
        <Button size="sm" variant="primary" onClick={() => onAnswer(card, { decision: "allow" })}>Allow once</Button>
        {k.can_always && (
          <Button size="sm" title={k.always_covers ? `Remembered for: ${k.always_covers}` : undefined} onClick={() => onAnswer(card, { decision: "always" })}>
            Always allow{k.always_covers ? ` ${short(k.always_covers, 28)}` : ""}
          </Button>
        )}
        <Button size="sm" onClick={() => onAnswer(card, note.trim() ? { decision: "deny", notes: note.trim() } : { decision: "deny" })}>Deny</Button>
        {!noting && <Button size="sm" variant="ghost" onClick={() => setNoting(true)}>Add a note</Button>}
      </div>
      {noting && (
        <textarea
          className="textarea needs-note"
          rows={2}
          autoFocus
          value={note}
          placeholder="Tell the agent why, or what to do instead (sent with Deny)"
          aria-label="Note for the agent"
          onChange={(e) => setNote(e.target.value)}
        />
      )}
    </Shell>
  );
}

const MEDIA = /\.(png|jpe?g|webp|gif|bmp|mp4|mov|webm|m4v|mkv)$/i;
const VIDEO = /\.(mp4|mov|webm|m4v|mkv)$/i;
const base = (p: string) => p.split("/").pop() || p;
const short = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

// ---- checkpoint: stage review
function Checkpoint({ card, onAnswer, project, hasStoryboard }: { card: CheckpointCard; onAnswer: Answer; project: string; hasStoryboard: boolean }) {
  const { go } = useApp();
  const [notes, setNotes] = useState("");
  const [need, setNeed] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const media = (card.artifacts || []).filter((a) => MEDIA.test(a));
  const files = (card.artifacts || []).filter((a) => !MEDIA.test(a));
  const approve = () => {
    const n = notes.trim();
    onAnswer(card, n ? { status: "approved_with_changes", notes: n } : { status: "approved" });
  };
  const change = () => {
    const n = notes.trim();
    if (!n) {
      setNeed(true);
      box.current?.focus();
      return;
    }
    onAnswer(card, { status: "changes_requested", notes: n });
  };
  return (
    <Shell icon="check" kind={<>Checkpoint · {label(card.stage)}</>} created={card.created} hot>
      <h3 className="needs-title">{label(card.stage)} ready for review</h3>
      {media.length > 0 && (
        <div className={`needs-thumbs n${Math.min(media.length, 3)}`}>
          {media.slice(0, 6).map((a) => (
            <a key={a} href={urls.media(project, a)} target="_blank" rel="noopener noreferrer" title={base(a)} className="needs-thumb">
              <Frame src={urls.thumb(project, a, 320)} alt={base(a)} tags={VIDEO.test(a) ? [{ text: "▶", at: "bottom" }] : undefined} />
            </a>
          ))}
        </div>
      )}
      <p className="needs-text">{card.summary}</p>
      {!!card.decisions?.length && (
        <ul className="needs-decisions">
          {card.decisions.map((d) => <li key={d}>{d}</li>)}
        </ul>
      )}
      {files.length > 0 && (
        <div className="needs-files">
          {files.map((f) => <span key={f} className="needs-file" title={f}><Icon name="folder" size={12} />{base(f)}</span>)}
        </div>
      )}
      <textarea
        ref={box}
        className={`textarea needs-note ${need ? "need" : ""}`}
        rows={2}
        value={notes}
        placeholder={need ? "Say what to change first" : "Notes or changes (optional)"}
        aria-label="Notes for the agent"
        onChange={(e) => { setNotes(e.target.value); if (e.target.value.trim()) setNeed(false); }}
      />
      <div className="needs-acts">
        <Button size="sm" variant="primary" icon="check" onClick={approve}>{notes.trim() ? "Approve with notes" : "Approve"}</Button>
        <Button size="sm" onClick={change}>Ask for changes</Button>
        {hasStoryboard && (
          <Button size="sm" variant="ghost" onClick={() => go({ view: "project", project, tab: "storyboard" })}>Open storyboard</Button>
        )}
      </div>
    </Shell>
  );
}
