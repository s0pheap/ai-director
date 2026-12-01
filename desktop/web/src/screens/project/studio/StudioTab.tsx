// OWNER: agent "studio" (see desktop/web/CONTRACT.md).
// The conversation for one project: messages, the agent's tool calls as foldable rows, turn status
// lines, and the composer (Send / Stop). Events arrive incrementally: `n` is the cursor.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import type { TabProps } from "../ProjectScreen";
import { api, errorText } from "../../../api/client";
import { useLive } from "../../../api/live";
import type { Busy, ChatEvent, PendingCard, PickedLook, TurnStatus } from "../../../api/types";
import { useApp } from "../../../app/store";
import { Button, Icon, IconButton, Pill, Spinner, label, useToast } from "../../../ui";
import { Markdown } from "./markdown";
import { NEEDS_FOCUS, askOf } from "../needs/NeedsPanel";
import { ApprovalMode } from "./ApprovalMode";
import { AttachButton, AttachChips, checkFiles, kindOf, useDropFiles } from "./Attach";
import type { AttachItem } from "./Attach";
import "./studio.css";

type Ev<K extends ChatEvent["kind"]> = Extract<ChatEvent, { kind: K }>;

type Row =
  | { t: "user"; key: string; text: string; look?: PickedLook; files?: string[]; at: number }
  | { t: "text"; key: string; text: string; sub: boolean; who: boolean }
  | { t: "tool"; key: string; tool: Ev<"tool">; result?: Ev<"tool_result"> }
  | { t: "line"; key: string; text: string; tone: "ok" | "bad" | "muted"; end?: boolean };

const ENDED: Record<string, string> = {
  done: "Done",
  failed: "Something went wrong",
  cancelled: "Stopped",
  stalled: "Stopped: nothing happened for too long",
  timed_out: "Stopped: this turn ran too long",
  over_budget: "Stopped: this turn reached its budget",
  interrupted: "Interrupted",
  rate_limited: "Claude's usage limit was reached. Try again later",
};
const WORKING: Record<string, string> = { queued: "Waiting for its turn…", preparing: "Getting the tools ready…", running: "Working…" };
const LIVE: TurnStatus[] = ["queued", "preparing", "running"];
const LOOK_SOURCE: Record<string, string> = {
  lemo: "Lemo-Opuscar", openmontage: "OpenMontage", youtube: "From YouTube", reference: "Your reference", agent: "Agent's choice",
};

// what you typed but did not send yet, per project (kept while you look at other tabs)
const drafts = new Map<string, string>();


function buildRows(events: ChatEvent[]): Row[] {
  const rows: Row[] = [];
  const tools = new Map<string, Extract<Row, { t: "tool" }>>();
  let agentRun = false; // the "Agent" label goes on the first reply after you speak
  for (const e of events) {
    const key = `e${e.n}`;
    switch (e.kind) {
      case "user":
        rows.push({ t: "user", key, text: e.text, look: e.look, files: e.attachments, at: e.t });
        agentRun = false;
        break;
      case "text":
        if (!e.text.trim()) break;
        rows.push({ t: "text", key, text: e.text, sub: !!e.sub, who: !agentRun && !e.sub });
        if (!e.sub) agentRun = true;
        break;
      case "tool": {
        const row = { t: "tool" as const, key, tool: e };
        tools.set(e.id, row);
        rows.push(row);
        break;
      }
      case "tool_result": {
        const row = tools.get(e.id);
        if (row) row.result = e;
        break;
      }
      case "status": {
        if (LIVE.includes(e.status)) break;
        const tone = e.status === "done" ? "ok" : e.status === "cancelled" || e.status === "interrupted" ? "muted" : "bad";
        rows.push({ t: "line", key, end: true, tone, text: `${ENDED[e.status] || e.status}${e.error ? `: ${e.error}` : ""}` });
        agentRun = false;
        break;
      }
      case "notice":
        if (e.text.trim()) rows.push({ t: "line", key, tone: "muted", text: e.text });
        break;
      case "session": {
        const om = e.mcp?.openmontage;
        if (om && om !== "connected")
          rows.push({ t: "line", key, tone: "bad", text: `The video tools did not start (${om}). The agent can't make media in this turn.` });
        break;
      }
      case "result":
        if (e.is_error && e.text.trim()) rows.push({ t: "line", key, tone: "bad", text: e.text.trim() });
        break;
      default:
        break; // raw lines are for debugging, not shown
    }
  }
  return rows;
}

export function StudioTab({ project }: TabProps) {
  const { projects, ready, refreshProjects, go } = useApp();
  const toast = useToast();
  const tick = useLive(project, ["chat"]);

  const [events, setEvents] = useState<ChatEvent[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [stateBusy, setStateBusy] = useState<Busy | undefined>(undefined);
  const after = useRef(0);
  const inFlight = useRef(false);
  const again = useRef(false);

  const pull = useCallback(async () => {
    if (inFlight.current) {
      again.current = true;
      return;
    }
    inFlight.current = true;
    try {
      const [list, state] = await Promise.all([api.events(project, after.current), api.state(project)]);
      const fresh = list.filter((e) => e.n > after.current).sort((a, b) => a.n - b.n);
      if (fresh.length) {
        after.current = fresh[fresh.length - 1].n;
        setEvents((xs) => [...xs, ...fresh]);
      }
      setStateBusy(state.busy);
      setFailed(null);
    } catch (e) {
      setFailed(errorText(e));
    } finally {
      setLoaded(true);
      inFlight.current = false;
      if (again.current) {
        again.current = false;
        void pull();
      }
    }
  }, [project]);
  useEffect(() => {
    void pull();
  }, [pull, tick]);

  const item = projects.find((p) => p.id === project);
  const busy: Busy = stateBusy !== undefined ? stateBusy : item?.busy ?? null;

  // questions and approvals waiting for the person (the agent is paused until they answer)
  const cardTick = useLive(project, ["cards"]);
  const [waiting, setWaiting] = useState<PendingCard[]>([]);
  useEffect(() => {
    api.pending(project).then(setWaiting).catch(() => {});
  }, [project, cardTick, item?.pending]);
  const rows = useMemo(() => buildRows(events), [events]);

  // ---- scrolling: follow the bottom unless you scrolled up
  const logRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [away, setAway] = useState(false);
  const onScroll = () => {
    const el = logRef.current;
    if (!el) return;
    const atEnd = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    stick.current = atEnd;
    setAway(!atEnd);
  };
  const toBottom = useCallback((smooth = false) => {
    const el = logRef.current;
    if (!el) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth && !reduce ? "smooth" : "auto" });
  }, []);
  useLayoutEffect(() => {
    if (stick.current) toBottom();
  }, [rows.length, busy, loaded, toBottom]);

  // ---- composer
  const [text, setTextState] = useState(() => drafts.get(project) || "");
  const setText = (v: string) => {
    setTextState(v);
    if (v) drafts.set(project, v);
    else drafts.delete(project);
  };
  const [sending, setSending] = useState(false);
  const [stopping, setStopping] = useState(false);
  const boxRef = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [text]);

  const [files, setFiles] = useState<AttachItem[]>([]);
  const addFiles = (picked: File[]) => {
    const { ok, problems } = checkFiles(picked, files.length);
    problems.forEach((p) => toast(p, "bad"));
    for (const f of ok) {
      const key = `${f.name}-${Math.random().toString(36).slice(2, 8)}`;
      setFiles((list) => [...list, { key, name: f.name, state: "uploading" }]);
      api.attach(project, f)
        .then((a) => setFiles((list) => list.map((it) => (it.key === key ? { ...it, name: a.name, path: a.path, state: "ready" } : it))))
        .catch((e) => {
          setFiles((list) => list.map((it) => (it.key === key ? { ...it, state: "failed" } : it)));
          toast(`${f.name}: ${errorText(e)}`, "bad");
        });
    }
  };
  const removeFile = (key: string) => {
    const it = files.find((x) => x.key === key);
    setFiles((list) => list.filter((x) => x.key !== key));
    if (it?.path) api.detach(project, it.path).catch(() => {});
  };
  const ready_ = files.filter((f) => f.state === "ready" && f.path);
  const uploading = files.some((f) => f.state === "uploading");
  const drop = useDropFiles(addFiles, !ready);

  const canSend = ready && !busy && !sending && !uploading && (text.trim().length > 0 || ready_.length > 0);
  const send = async () => {
    if (!canSend) return;
    const message = text.trim();
    setSending(true);
    try {
      await api.send(project, message, undefined, ready_.map((f) => f.path as string));
      setText("");
      setFiles([]);
      setStateBusy("queued");
      stick.current = true;
      setAway(false);
      void pull();
      refreshProjects();
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setSending(false);
      boxRef.current?.focus();
    }
  };
  const stop = async () => {
    setStopping(true);
    try {
      await api.stop(project);
      void pull();
      refreshProjects();
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setStopping(false);
    }
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  };

  const empty = loaded && !failed && events.length === 0 && !busy;
  const hint = !ready
    ? "Finish Setup to start chatting with the agent."
    : busy
      ? waiting.length
        ? "The agent is waiting for your answer."
        : "The agent is working. Stop it any time, or wait to send your next message."
      : uploading
        ? "Attaching your files…"
        : "Enter to send · Shift+Enter for a new line · attach slides, PDFs or documents";

  return (
    <div className="studio">
      <div className="studio-logwrap">
        <div className="studio-log" ref={logRef} onScroll={onScroll} aria-live="polite">
          <div className="studio-thread">
            {!loaded && <div className="studio-loading"><Spinner /></div>}
            {failed && events.length === 0 && (
              <div className="studio-line bad"><Icon name="x" size={13} />Couldn't load the conversation: {failed}</div>
            )}
            {empty && (
              <div className="studio-empty">
                <div className="studio-empty-mark"><Icon name="sparkle" size={20} /></div>
                <h2>Start the conversation</h2>
                <p>
                  Tell the agent what to make: the idea, how long, who it's for. It writes the script, plans the scenes
                  and makes the media, and asks you on the right whenever it needs a decision.
                </p>
              </div>
            )}
            {rows.map((r) => <RowView key={r.key} row={r} busy={!!busy} />)}
            {busy && !waiting.length && (
              <div className="studio-working" role="status">
                <span className="studio-pulse" aria-hidden="true"><i /><i /><i /></span>
                {WORKING[busy] || "Working…"}
              </div>
            )}
            {waiting.length > 0 && (
              <div className="studio-working wait" role="status">
                <Icon name="pause" size={12} />Waiting for you
              </div>
            )}
          </div>
        </div>
        {away && rows.length > 0 && (
          <button className="studio-jump" onClick={() => { stick.current = true; setAway(false); toBottom(true); }}>
            <Icon name="download" size={13} />Latest
          </button>
        )}
      </div>

      {waiting.length > 0 && <YourTurn cards={waiting} />}
      <form className="studio-compose" onSubmit={(e) => { e.preventDefault(); void send(); }}>
        <div className={`studio-box ${!ready ? "off" : ""} ${drop.over ? "attach-drop" : ""}`} {...drop.props}>
          <label htmlFor="studio-text" className="sr-only">Message the agent</label>
          <textarea
            id="studio-text"
            ref={boxRef}
            className="studio-text"
            rows={1}
            value={text}
            disabled={!ready}
            placeholder={!ready ? "Setup isn't finished yet" : events.length ? "Message the agent…" : "Describe the video you want…"}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
          />
          <AttachChips items={files} onRemove={removeFile} />
          <div className="studio-row">
            <AttachButton onFiles={addFiles} disabled={!ready} />
            <ApprovalMode />
            <span className="studio-hint">{hint}</span>
            {!ready && <Button size="sm" icon="setup" onClick={() => go({ view: "setup" })}>Open Setup</Button>}
            {busy ? (
              <Button size="sm" icon="stop" busy={stopping} onClick={stop} className="studio-stop">Stop</Button>
            ) : (
              <IconButton type="submit" icon="send" label="Send" solid disabled={!canSend} className="studio-send" />
            )}
          </div>
        </div>
      </form>
    </div>
  );
}

/** Above the message box while the agent waits: what it needs, and a way to get there. */
function YourTurn({ cards }: { cards: PendingCard[] }) {
  const first = cards[0];
  const what = first.kind === "question" ? first.question
    : first.kind === "permission" ? first.card.title || "A command needs your permission"
      : `${label(first.stage)} is ready for your review`;
  return (
    <div className="studio-turn" role="alert">
      <span className="studio-turn-mark"><Icon name="bell" size={15} /></span>
      <div className="studio-turn-text">
        <b>Your turn{cards.length > 1 ? ` · ${cards.length} things need you` : ""}</b>
        <span>{what}{/[.?!…:]$/.test(what) ? "" : "."} {askOf(first)}.</span>
      </div>
      <Button size="sm" variant="primary" onClick={() => window.dispatchEvent(new Event(NEEDS_FOCUS))}>Go to it</Button>
    </div>
  );
}

// ---------------------------------------------------------------- rows
function RowView({ row, busy }: { row: Row; busy: boolean }) {
  if (row.t === "user") {
    return (
      <div className="studio-user">
        {row.look && (
          <span className="studio-look" title={LOOK_SOURCE[row.look.kind] || ""}>
            <Pill tone="ember"><Icon name="sparkle" size={11} />{row.look.kind === "agent" ? "Agent picks the look" : row.look.name}</Pill>
          </span>
        )}
        {!!row.files?.length && (
          <div className="attach-sent" aria-label="Attached files">
            {row.files.map((f) => (
              <span key={f} className="attach-chip" title={f}>
                <Icon name="clip" size={12} /><span className="attach-kind">{kindOf(f)}</span><span className="attach-name">{f}</span>
              </span>
            ))}
          </div>
        )}
        <div className="studio-bubble" title={new Date(row.at * 1000).toLocaleString()}>{row.text}</div>
      </div>
    );
  }
  if (row.t === "text") {
    return (
      <div className={`studio-agent ${row.sub ? "sub" : ""}`}>
        {row.who && <div className="studio-who">Agent</div>}
        {row.sub && <div className="studio-who">Helper</div>}
        <Markdown text={row.text} />
      </div>
    );
  }
  if (row.t === "line") {
    return (
      <div className={`studio-line ${row.tone} ${row.end ? "end" : ""}`}>
        {row.tone === "ok" ? <Icon name="check" size={13} /> : row.tone === "bad" ? <Icon name="x" size={13} /> : null}
        <span>{row.text}</span>
      </div>
    );
  }
  return <ToolRow tool={row.tool} result={row.result} busy={busy} />;
}

const SUMMARY_KEYS = ["command", "file_path", "path", "pattern", "query", "url", "scene", "scene_id", "prompt", "text", "description", "question", "name"];

function summarize(input: unknown): string {
  if (input == null) return "";
  if (typeof input === "string") return input;
  if (typeof input !== "object") return String(input);
  const obj = input as Record<string, unknown>;
  const flat = (v: unknown) => (typeof v === "string" || typeof v === "number" ? String(v) : "");
  const picked = SUMMARY_KEYS.map((k) => flat(obj[k])).filter(Boolean).slice(0, 2);
  const parts = picked.length ? picked : Object.values(obj).map(flat).filter(Boolean).slice(0, 2);
  const s = parts.length ? parts.join(" · ") : JSON.stringify(obj);
  return s.replace(/\s+/g, " ").slice(0, 240);
}

function pretty(text: string): string {
  const t = text.trim();
  if ((t.startsWith("{") && t.endsWith("}")) || (t.startsWith("[") && t.endsWith("]"))) {
    try {
      return JSON.stringify(JSON.parse(t), null, 2);
    } catch {
      /* not JSON after all */
    }
  }
  return text;
}
const cap = (s: string, n = 20000) => (s.length > n ? `${s.slice(0, n)}\n… (cut, ${s.length - n} more characters)` : s);

function ToolRow({ tool, result, busy }: { tool: Ev<"tool">; result?: Ev<"tool_result">; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const ours = tool.name.startsWith("mcp__openmontage__");
  const name = tool.name.replace(/^mcp__openmontage__/, "").replace(/^mcp__[^_]+__/, "");
  const summary = summarize(tool.input);
  const bad = !!result?.is_error;
  const input = typeof tool.input === "string" ? tool.input : JSON.stringify(tool.input, null, 2);
  return (
    <div className={`studio-tool ${bad ? "bad" : ""} ${open ? "open" : ""} ${tool.sub ? "sub" : ""}`}>
      <button className="studio-tool-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={`studio-tool-mark ${ours ? "ours" : ""}`} aria-hidden="true">{ours ? "◆" : "›"}</span>
        <span className="studio-tool-name">{name}</span>
        <span className="studio-tool-sum">{summary}</span>
        <span className="studio-tool-state">
          {result ? (
            bad ? <span className="bad">failed</span> : <span className="ok"><Icon name="check" size={12} />done</span>
          ) : busy ? (
            <><span className="studio-tool-prog" aria-hidden="true"><b /></span><span className="ember">working</span></>
          ) : (
            <span className="dim">stopped</span>
          )}
        </span>
        <Icon name="next" size={13} className="studio-tool-chev" />
      </button>
      {open && (
        <div className="studio-tool-body">
          {input && input !== "{}" && (
            <>
              <div className="studio-tool-label">Asked</div>
              <pre>{cap(input, 6000)}</pre>
            </>
          )}
          <div className="studio-tool-label">{bad ? "Error" : "Answer"}</div>
          <pre className={bad ? "bad" : ""}>{result ? cap(pretty(result.text || "")) || "(nothing came back)" : busy ? "Still running…" : "No answer was recorded."}</pre>
        </div>
      )}
    </div>
  );
}
