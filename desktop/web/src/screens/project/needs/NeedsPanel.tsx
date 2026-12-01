// OWNER: agent "studio" (see desktop/web/CONTRACT.md).
// The "Needs you" column: the agent's open questions, permission requests (paid or risky tools)
// and stage checkpoints. Answering removes the card at once; it comes back if the answer fails.

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { TabProps } from "../ProjectScreen";
import { api, errorText, urls } from "../../../api/client";
import { useLive } from "../../../api/live";
import type { Board, CardAnswer, CheckpointCard, PendingCard, PermissionCard, QuestionCard, StageEntry } from "../../../api/types";
import type { ProjectTab } from "../../../app/store";
import { useApp } from "../../../app/store";
import { Badge, Button, Frame, Icon, IconButton, Progress, ago, label, useToast } from "../../../ui";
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

  const steps = stepsOf(board);
  const answer: Answer = (card, a) => {
    setHidden((s) => new Set(s).add(card.id));
    api.answer(project, card.id, a)
      .then(() => {
        if (card.kind === "checkpoint" && "status" in a) {
          const next = nextStep(steps, card.stage);
          toast(a.status === "changes_requested"
            ? `Sent your changes for ${label(card.stage)}: the agent reworks it and asks again.`
            : `${label(card.stage)} approved.${next ? ` Next: ${label(next.name)}.` : " That was the last step."}`);
        }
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

  // "Go to it" in the chat: bring the first card into view and make it blink once
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const focus = () => {
      const first = list.current?.querySelector<HTMLElement>(".needs-card");
      if (!first) return;
      first.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "start" });
      first.classList.remove("flash");
      void first.offsetWidth; // restart the animation
      first.classList.add("flash");
      first.querySelector<HTMLElement>("button, textarea, input")?.focus({ preventScroll: true });
    };
    window.addEventListener(NEEDS_FOCUS, focus);
    return () => window.removeEventListener(NEEDS_FOCUS, focus);
  }, []);

  return (
    <div className="needs">
      <Steps steps={steps} waiting={open.length > 0} />
      <header className="needs-head">
        <h2>Needs you</h2>
        <Badge n={open.length} />
      </header>
      {open.length > 0 && (
        <p className="needs-paused">
          <Icon name="pause" size={11} />The agent is paused until you answer{open.length > 1 ? ` (${open.length} things)` : ""}.
        </p>
      )}
      {cards !== null && open.length === 0 ? (
        <div className="needs-calm">
          <span className="needs-calm-mark"><Icon name="check" size={15} /></span>
          <div>
            <b>Nothing needs you right now</b>
            <span>Questions, approvals and paid steps show up here.</span>
          </div>
        </div>
      ) : (
        <div className="needs-list" ref={list}>
          {open.map((c) =>
            c.kind === "question" ? <Question key={c.id} card={c} onAnswer={answer} />
              : c.kind === "permission" ? <Permission key={c.id} card={c} onAnswer={answer} />
                : <Checkpoint key={c.id} card={c} onAnswer={answer} project={project} steps={steps} hasStoryboard={!!board?.storyboard?.scenes.length} />,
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

// ---------------------------------------------------------------- progress
const stepsOf = (board: Board | null): StageEntry[] => (board?.stages || []).filter((s) => !s.undeclared);
const nextStep = (steps: StageEntry[], stage: string) => steps[steps.findIndex((s) => s.name === stage) + 1] || null;

function stepState(s: StageEntry): { text: string; tone: "done" | "now" | "wait" | "bad" | "todo" } {
  if (s.status === "completed") return { text: s.human_approved ? "Approved by you" : "Done", tone: "done" };
  if (s.status === "awaiting_human") return { text: "Waiting for your review", tone: "wait" };
  if (s.status === "in_progress") {
    return s.stalled
      ? { text: `No news for ${s.stalled_minutes ?? "a few"} min`, tone: "bad" }
      : { text: "Working on it", tone: "now" };
  }
  if (s.status === "failed") return { text: "Failed", tone: "bad" };
  return { text: s.gated ? "You review it" : "", tone: "todo" };
}

/** Where the video is: "3 of 8 steps done", the current step, and every step with its state. */
function Steps({ steps, waiting }: { steps: StageEntry[]; waiting: boolean }) {
  const [open, setOpen] = useState<boolean | null>(null); // null: open only while nothing needs you
  if (!steps.length) return null;
  const done = steps.filter((s) => s.status === "completed").length;
  const current = steps.find((s) => s.status === "awaiting_human") || steps.find((s) => s.status === "in_progress")
    || steps.find((s) => s.status === "failed") || steps.find((s) => s.status !== "completed");
  const shown = open ?? !waiting;
  const now = current ? stepState(current) : null;
  return (
    <section className="needs-steps" aria-label="Progress">
      <button className="needs-steps-head" onClick={() => setOpen(!shown)} aria-expanded={shown}>
        <span className="needs-steps-count">{done === steps.length ? "All steps done" : `${done} of ${steps.length} steps done`}</span>
        <span className="needs-steps-toggle">{shown ? "Hide steps" : "Show steps"}</span>
      </button>
      <Progress value={done / steps.length} />
      {current && now && !shown && (
        <p className={`needs-steps-now ${now.tone}`}>
          <b>Step {steps.indexOf(current) + 1}: {label(current.name)}</b>{now.text ? ` · ${now.text}` : ""}
        </p>
      )}
      {shown && (
        <ol className="needs-steps-list">
          {steps.map((s, i) => {
            const st = stepState(s);
            return (
              <li key={s.name} className={st.tone}>
                <i>{st.tone === "done" ? <Icon name="check" size={11} /> : i + 1}</i>
                <span>{label(s.name)}</span>
                {st.text && <small>{st.text}</small>}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- pieces
/** The chat's "Go to it" sends this: the panel shows its first card. */
export const NEEDS_FOCUS = "needs:focus";

/** What the person has to do, in plain words: the first line of every card. */
export function askOf(card: PendingCard): string {
  if (card.kind === "question") return card.options?.length ? "Pick an answer" : "Type your answer";
  if (card.kind === "permission") return "Allow or deny";
  return "Approve or ask for changes";
}

function Shell({ icon, kind, created, ask, children }: { icon: IconName; kind: ReactNode; created: number; ask: string; children: ReactNode }) {
  return (
    <article className="card needs-card hot">
      <div className="needs-ask"><Icon name="bell" size={13} /><b>Your turn</b><span>{ask}</span></div>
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
    <Shell icon="question" kind="Question" created={card.created} ask={askOf(card)}>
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
    <Shell icon="shield" kind={<>Permission · {name}</>} created={card.created} ask={askOf(card)}>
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
/** The tab where a stage's work can be read in full. */
function tabFor(stage: string, hasStoryboard: boolean): ProjectTab | null {
  if (/brief|research|idea|proposal|script|narrat/.test(stage)) return "script";
  if (/render|compose|edit|publish|final|export/.test(stage)) return "media";
  return hasStoryboard ? "storyboard" : null;
}

/** "Intro. 1. a 2. b 3. c" -> intro + numbered items (only when they count up 1, 2, 3...). */
function splitBeats(text: string): { intro: string; items: string[] } {
  const marks: number[] = [];
  const re = /(^|\s)(\d{1,2})\.\s/g;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (Number(m[2]) === marks.length + 1) marks.push(m.index + m[1].length);
  }
  if (marks.length < 3) return { intro: text, items: [] };
  const items = marks.map((at, i) => text.slice(at, marks[i + 1] ?? text.length).replace(/^\d{1,2}\.\s*/, "").trim());
  return { intro: text.slice(0, marks[0]).trim(), items };
}

function Summary({ text }: { text: string }) {
  const [all, setAll] = useState(false);
  const { intro, items } = splitBeats(text || "");
  const long = items.length ? items.length > 4 : text.length > 420;
  const cut = long && !all;
  return (
    <div className="needs-summary">
      {intro && <p className={`needs-text ${cut && !items.length ? "needs-clamp" : ""}`}>{intro}</p>}
      {items.length > 0 && (
        <ol className="needs-beats">
          {(cut ? items.slice(0, 3) : items).map((b, i) => <li key={i}>{b}</li>)}
        </ol>
      )}
      {long && (
        <button className="needs-more" onClick={() => setAll(!all)}>
          {all ? "Show less" : items.length ? `Show all ${items.length}` : "Show all"}
        </button>
      )}
    </div>
  );
}

function Checkpoint({ card, onAnswer, project, steps, hasStoryboard }: { card: CheckpointCard; onAnswer: Answer; project: string; steps: StageEntry[]; hasStoryboard: boolean }) {
  const { go } = useApp();
  const [notes, setNotes] = useState("");
  const [need, setNeed] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const at = steps.findIndex((s) => s.name === card.stage);
  const next = at >= 0 ? steps[at + 1] || null : null;
  const tab = tabFor(card.stage, hasStoryboard);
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
    <Shell icon="check" kind={<>{at >= 0 ? `Step ${at + 1} of ${steps.length}` : "Review"} · {label(card.stage)}</>} created={card.created} ask={askOf(card)}>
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
      <Summary text={card.summary} />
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
        {tab && (
          <Button size="sm" variant="ghost" onClick={() => go({ view: "project", project, tab })}>Open {tab}</Button>
        )}
      </div>
      {at >= 0 && (
        <p className="needs-next">
          {next ? <>Approving moves on to <b>{label(next.name)}</b>.</> : "This is the last step."}
        </p>
      )}
    </Shell>
  );
}
