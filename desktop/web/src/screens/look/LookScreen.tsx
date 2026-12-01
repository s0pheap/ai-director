// OWNER: agent "look" (see desktop/web/CONTRACT.md).
// Pick a look (mode="pick"): the draft from Home, "Let the agent propose", the library, Start.
// Style library (mode="browse"): the same library without the start bar.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, errorText } from "../../api/client";
import type { Library } from "../../api/types";
import { useApp } from "../../app/store";
import { Button, Empty, Icon, Spinner, Tabs, ago, useToast } from "../../ui";
import { AddReference, AgentOption, Card, Detail } from "./Cards";
import { AGENT, findItem, familyOf, itemsOf, lookOf, matches, nameOf } from "./items";
import type { Item, TabId } from "./items";
import { Player } from "./Player";
import "./look.css";

const TABS: { id: TabId; label: string }[] = [
  { id: "lemo", label: "Lemo-Opuscar" },
  { id: "openmontage", label: "OpenMontage" },
  { id: "youtube", label: "From YouTube" },
  { id: "references", label: "My references" },
];

export function LookScreen({ mode }: { mode: "pick" | "browse" }) {
  const pick = mode === "pick";
  const { draft, setDraft, go, refreshProjects } = useApp();
  const toast = useToast();
  const leaving = useRef(false);

  const [lib, setLib] = useState<Library | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>("lemo");
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<string | null>(null); // an item key, or AGENT
  const [playing, setPlaying] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [syncing, setSyncing] = useState(false);

  // Pick mode needs a request to pick a look for.
  useEffect(() => {
    if (pick && !draft && !leaving.current) go({ view: "home" });
  }, [pick, draft, go]);

  const load = useCallback(async () => {
    try {
      setLib({ ...(await api.library()) });
      setLoadError(null);
    } catch (e) {
      setLoadError(errorText(e));
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  // A fresh object each time, so a library that changed in place (sample data) still re-renders.
  const onLib = useCallback((l: Library) => setLib({ ...l }), []);

  // Open on the first tab that has something, once the library is here.
  const opened = useRef(false);
  useEffect(() => {
    if (!lib || opened.current) return;
    opened.current = true;
    if (!lib.lemo_installed || lib.lemo.length === 0) setTab(lib.openmontage.length ? "openmontage" : "youtube");
  }, [lib]);

  const q = query.trim();
  const counts = useMemo(() => Object.fromEntries(TABS.map((t) => [t.id, itemsOf(lib, t.id).filter((i) => matches(i, q)).length])) as Record<TabId, number>, [lib, q]);
  const shown = useMemo(() => itemsOf(lib, tab).filter((i) => matches(i, q)), [lib, tab, q]);
  const item = picked && picked !== AGENT ? findItem(lib, picked) : null;
  const playItem = playing ? findItem(lib, playing) : null;

  // A look that disappeared (a removed reference) is no longer picked.
  useEffect(() => {
    if (lib && picked && picked !== AGENT && !findItem(lib, picked)) setPicked(null);
  }, [lib, picked]);

  if (pick && !draft) return null;

  const start = async () => {
    if (!draft || !picked) return;
    const look = lookOf(picked === AGENT ? null : item);
    const hints = [draft.pipeline && draft.pipeline !== "Anything" ? `Kind of video: ${draft.pipeline}.` : "", `Format: ${draft.format}.`].filter(Boolean).join(" ");
    setStarting(true);
    try {
      // files picked on Home go into the new project first; the message names them
      const paths: string[] = [];
      for (const f of draft.files || []) paths.push((await api.attach(draft.project, f)).path);
      await api.send(draft.project, `${draft.text}\n\n${hints}`, look, paths);
      leaving.current = true;
      const project = draft.project;
      setDraft(null);
      refreshProjects();
      go({ view: "project", project, tab: "studio" });
    } catch (e) {
      toast(errorText(e), "bad");
      setStarting(false);
    }
  };

  const sync = async () => {
    setSyncing(true);
    try {
      const s = await api.syncLibrary();
      await load();
      const last = s.last;
      if (last?.errors.length) toast(`Couldn't reach YouTube: ${last.errors[0]}`, "bad");
      else toast(last?.added ? `${last.added} new video${last.added === 1 ? "" : "s"}` : "Up to date");
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setSyncing(false);
    }
  };

  const playable = (i: Item) => i.tab !== "openmontage";
  const choose = (key: string) => setPicked((cur) => (cur === key && !pick ? null : key));
  const otherTab = q && shown.length === 0 ? TABS.find((t) => t.id !== tab && counts[t.id] > 0) : undefined;

  return (
    <div className={`look ${pick ? "look-pick" : ""}`}>
      <div className="look-body">
        <div className="look-main">
          {pick && (
            <button type="button" className="look-back" onClick={() => go({ view: "home" })}>
              <Icon name="back" size={14} />Edit request
            </button>
          )}
          <h1 className="look-title">{pick ? "Pick a look" : "Style library"}</h1>

          {pick && draft ? (
            <div className="look-brief">
              <span className="look-brief-k">Pick a look for</span>
              <span className="look-brief-text">{draft.text}</span>
              <span className="look-brief-meta">
                {draft.pipeline !== "Anything" && <span className="pill">{draft.pipeline}</span>}
                <span className="pill">{draft.format}</span>
                <button type="button" className="look-link" onClick={() => go({ view: "home" })}>Edit</button>
              </span>
            </div>
          ) : (
            <p className="look-lead">Every look your team can use: Lemo-Opuscar demo films, the OpenMontage playbooks and channel, and references you added. Pick one to see how it moves.</p>
          )}

          {pick && <AgentOption on={picked === AGENT} onPick={() => setPicked(AGENT)} />}

          <div className="look-tools">
            <Tabs
              className="look-tabs"
              value={tab}
              onChange={setTab}
              tabs={TABS.map((t) => ({ id: t.id, label: <>{t.label}{lib && <span className="look-count">{counts[t.id]}</span>}</> }))}
            />
            <div className="look-search">
              <Icon name="search" size={14} />
              <label className="sr-only" htmlFor="look-q">Search looks</label>
              <input id="look-q" type="search" placeholder="Search: chalk, neon, calm…" value={query} onChange={(e) => setQuery(e.target.value)} />
              {query && <button type="button" className="look-search-x" aria-label="Clear search" onClick={() => setQuery("")}><Icon name="x" size={13} /></button>}
            </div>
          </div>

          {tab === "youtube" && lib && <SyncLine lib={lib} syncing={syncing} onSync={sync} />}

          {loadError && !lib ? (
            <Empty title="The library didn't load" action={<Button icon="refresh" onClick={load}>Try again</Button>}>{loadError}</Empty>
          ) : !lib ? (
            <div className="look-loading"><Spinner /> Loading the library…</div>
          ) : (
            <>
              {tab === "references" && !q && <AddReference onAdded={async (id) => { await load(); setPicked(id); }} />}
              {tab === "lemo" && !lib.lemo_installed ? (
                <Empty title="Lemo-Opuscar isn't installed yet" action={<Button icon="setup" onClick={() => go({ view: "setup" })}>Open Setup</Button>}>
                  About a hundred film styles, each with a demo film. Setup installs it in one step.
                </Empty>
              ) : shown.length === 0 ? (
                q ? (
                  <Empty title="No looks match" action={otherTab ? <Button onClick={() => setTab(otherTab.id)}>{counts[otherTab.id]} in {otherTab.label}</Button> : undefined}>
                    Nothing here is called “{q}”.
                  </Empty>
                ) : tab === "youtube" ? (
                  <Empty title="No videos yet">Press Sync to bring in the latest videos from @OpenMontage.</Empty>
                ) : tab === "references" ? (
                  <p className="look-none">No references yet. Upload a video or paste a link above.</p>
                ) : (
                  <Empty title="Nothing here yet" />
                )
              ) : (
                <div className="look-grid">
                  {shown.map((i) => (
                    <Card key={i.key} item={i} lib={lib} on={picked === i.key} onPick={() => choose(i.key)}
                      onPlay={playable(i) ? () => setPlaying(i.key) : undefined} />
                  ))}
                </div>
              )}
            </>
          )}
        </div>

        <aside className="look-detail" aria-label="Selected look">
          <Detail item={item} agent={picked === AGENT} lib={lib} pick={pick}
            onPlay={() => item && setPlaying(item.key)} onReload={load} onRemoved={() => setPicked(null)} />
        </aside>
      </div>

      {pick && (
        <div className="look-bar">
          <div className="look-chosen">
            {picked === AGENT ? (
              <>Look: <b>the agent proposes</b><small>It suggests two or three and asks you</small></>
            ) : item ? (
              <>Look: <b>{nameOf(item)}</b><small>{familyOf(item)}</small></>
            ) : (
              <>No look picked yet<small>Pick one, add a reference, or let the agent propose</small></>
            )}
          </div>
          {picked !== AGENT && <Button onClick={() => setPicked(AGENT)} disabled={starting}>Let the agent propose</Button>}
          <Button variant="accent" size="lg" icon="send" busy={starting} disabled={!picked} onClick={start}>
            {picked === AGENT ? "Start" : "Start with this look"}
          </Button>
        </div>
      )}

      {playItem && (
        <Player item={playItem} lib={lib} onLib={onLib} onClose={() => setPlaying(null)}
          onUse={pick ? () => { setPicked(playItem.key); setPlaying(null); } : undefined} />
      )}
    </div>
  );
}

function SyncLine({ lib, syncing, onSync }: { lib: Library; syncing: boolean; onSync: () => void }) {
  const synced = Object.values(lib.channels).reduce((m, c) => Math.max(m, c.synced ?? 0), lib.sync.last?.synced ?? 0);
  const channels = Object.keys(lib.channels).join(", ") || "@OpenMontage";
  const busy = syncing || lib.sync.running;
  return (
    <div className="look-sync">
      <Button size="sm" icon="refresh" busy={busy} onClick={onSync}>{busy ? "Syncing…" : "Sync from YouTube"}</Button>
      <span>{channels} · {synced ? `last synced ${ago(synced)}` : "not synced yet"}</span>
      {lib.sync.last?.errors.length ? <span className="look-sync-bad">Last sync couldn't reach YouTube</span> : null}
    </div>
  );
}
