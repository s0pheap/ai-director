// OWNER: agent "setup" (see desktop/web/CONTRACT.md).
// The first-run checklist: what this PC still needs before the first video. App sends every route
// here until the required checks pass.

import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "../../api/client";
import type { Job, SetupCheck } from "../../api/types";
import { useApp } from "../../app/store";
import { Button, Icon, Pill, Progress, Spinner, useToast } from "../../ui";
import { JobView, useJob } from "./JobView";
import "./setup.css";

const GROUPS: { id: SetupCheck["group"]; title: string; step: string; blurb: string }[] = [
  { id: "claude", title: "Claude Code", step: "Claude", blurb: "The agent that plans and makes your videos, signed in with your own Claude account." },
  { id: "engine", title: "Video engine", step: "Programs", blurb: "The programs that cut, render and mix on this PC." },
  { id: "styles", title: "Styles", step: "Styles", blurb: "Ready-made looks to start a video from." },
  { id: "providers", title: "Voices and pictures", step: "Keys", blurb: "Services that make voices, images and clips. Add their keys in Settings, or import the .env file and voice clip your team sent." },
];

type FixResult = { note: string; command?: string; started: boolean; job?: string; status?: Job } | { error: string };

export function SetupScreen() {
  const { setup, refreshSetup, go } = useApp();
  const toast = useToast();
  const [checking, setChecking] = useState(false);
  const [running, setRunning] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, FixResult>>({});
  const [, bump] = useState(0); // the sample data changes its answer in place: re-render after a check

  const checkAgain = useCallback(async () => {
    setChecking(true);
    try {
      await refreshSetup(true);
    } finally {
      setChecking(false);
      bump((n) => n + 1);
    }
  }, [refreshSetup]);

  // Coming back from a fix window: check again by itself.
  useEffect(() => {
    const on = () => document.visibilityState === "visible" && refreshSetup(true).then(() => bump((n) => n + 1));
    window.addEventListener("focus", on);
    document.addEventListener("visibilitychange", on);
    return () => {
      window.removeEventListener("focus", on);
      document.removeEventListener("visibilitychange", on);
    };
  }, [refreshSetup]);

  const runFix = async (c: SetupCheck) => {
    setRunning(c.id);
    try {
      const r = await api.runFix(c.action);
      setResults((x) => ({ ...x, [c.id]: { note: r.note, command: r.command, started: r.started, job: r.job, status: r.status } }));
    } catch (e) {
      setResults((x) => ({ ...x, [c.id]: { error: errorText(e) } }));
    } finally {
      setRunning(null);
    }
  };

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied");
    } catch {
      toast("Could not copy: select the text and copy it yourself.", "bad");
    }
  };

  if (!setup) {
    return (
      <div className="setup">
        <h1 className="setup-title">Welcome to AI Director</h1>
        <div className="setup-loading"><Spinner /> Checking this PC…</div>
      </div>
    );
  }

  // Read from the answer itself (the store's `ready` mirrors it; the sample data edits it in place).
  const ready = setup.ready;
  const checks = setup.checks;
  const okCount = checks.filter((c) => c.ok).length;
  const missing = checks.filter((c) => c.needed && !c.ok);
  const openNeeded = missing.length;
  const groups = GROUPS.map((g) => ({ ...g, checks: checks.filter((c) => c.group === g.id) })).filter((g) => g.checks.length);
  const done = (g: (typeof groups)[number]) => g.checks.every((c) => c.ok || !c.needed);
  const nowIdx = groups.findIndex((g) => !done(g));

  return (
    <div className="setup">
      <h1 className="setup-title">{ready ? "You're all set" : "Welcome to AI Director"}</h1>
      <p className="setup-lead">
        {ready
          ? "Everything the app needs is on this PC. Come back here any time to check again or add the optional extras."
          : "A few things this PC needs before the first video. Press Fix and it installs right here; signing in to Claude opens a window to type in."}
      </p>

      <ol className="setup-steps" aria-label="Steps">
        {groups.map((g, i) => (
          <li key={g.id} className={`setup-step ${done(g) ? "done" : i === nowIdx ? "now" : ""}`}>
            {i + 1}. {g.step}
          </li>
        ))}
        <li className={`setup-step ${ready ? "done" : ""}`}>{groups.length + 1}. Ready</li>
      </ol>

      <div className={`setup-progress ${ready ? "done" : ""}`}>
        <div className="setup-progress-text">
          <b>{okCount} of {checks.length} ready</b>
          <span className="muted">
            {openNeeded ? `${openNeeded} still needed to start` : okCount < checks.length ? "Only optional items left" : "Everything is in place"}
          </span>
        </div>
        <Progress value={checks.length ? okCount / checks.length : 0} />
        {missing.length > 0 && (
          <div className="setup-missing">
            Still needed:
            {missing.map((c) => (
              <button key={c.id} className="setup-jump" onClick={() => document.getElementById(`setup-c-${c.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}>
                {c.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {ready && (
        <div className="setup-banner" role="status">
          <span className="setup-banner-mark"><Icon name="check" size={18} /></span>
          <div>
            <b>Ready to make videos</b>
            <span>Everything the app needs is in place.{okCount < checks.length ? " The optional items can wait." : ""}</span>
          </div>
          <Button variant="accent" size="lg" icon="sparkle" onClick={() => go({ view: "home" })}>Start making videos</Button>
        </div>
      )}

      {groups.map((g) => (
        <section key={g.id} className="setup-group" aria-labelledby={`setup-g-${g.id}`}>
          <header className="setup-group-head">
            <h2 id={`setup-g-${g.id}`}>{g.title}</h2>
            <span className="muted">{g.checks.filter((c) => c.ok).length} of {g.checks.length}</span>
          </header>
          <p className="setup-group-blurb">{g.blurb}</p>
          <div className="setup-box">
            {g.checks.map((c) => (
              <CheckRow key={c.id} c={c} running={running === c.id} result={results[c.id]} onFix={() => runFix(c)}
                onSettings={() => go({ view: "settings" })} onCopy={copy} onJobEnd={checkAgain} />
            ))}
          </div>
        </section>
      ))}

      <div className="setup-actions">
        <Button icon="refresh" busy={checking} onClick={checkAgain}>Check again</Button>
        {ready
          ? <Button variant="primary" onClick={() => go({ view: "home" })}>Make my first video</Button>
          : <span className="muted setup-note">Finish the needed items to unlock the chat. Settings stays open meanwhile.</span>}
      </div>
    </div>
  );
}

function CheckRow({ c, running, result, onFix, onSettings, onCopy, onJobEnd }: {
  c: SetupCheck; running: boolean; result?: FixResult; onFix: () => void; onSettings: () => void; onCopy: (t: string) => void;
  onJobEnd: () => void;
}) {
  const jobName = (result && "job" in result ? result.job : undefined) ?? c.job ?? null;
  const { job, error: jobError } = useJob(jobName, result && "status" in result ? result.status : null, onJobEnd);
  const working = job?.status === "running";
  const tone = c.ok ? "ok" : c.needed ? "open" : "optional";
  return (
    <div className={`setup-row ${tone}`} id={`setup-c-${c.id}`}>
      <span className={`setup-mark ${tone}`} aria-label={c.ok ? "Ready" : c.needed ? "Needed" : "Optional, not set up"}>
        <Icon name={c.ok ? "check" : c.needed ? "x" : "dots"} size={13} />
      </span>
      <div className="setup-row-main">
        <div className="setup-row-label">
          {c.label}
          {!c.needed && <Pill>optional</Pill>}
        </div>
        {c.detail && <div className="setup-row-detail">{c.detail}</div>}
        {!c.ok && c.fix && <div className="setup-row-fix">{c.fix}</div>}
        {!c.ok && result && "error" in result && <div className="setup-row-error">{result.error}</div>}
        {jobName && (job?.status !== "done" || !c.ok) && <JobView job={job} error={jobError} />}
        {!c.ok && result && "note" in result && !jobName && (
          <div className="setup-result">
            <div>{result.note}</div>
            {result.command && (
              <div className="setup-cmd">
                <code>{result.command}</code>
                <Button size="sm" onClick={() => onCopy(result.command!)}>Copy</Button>
              </div>
            )}
          </div>
        )}
      </div>
      {!c.ok && (
        <div className="setup-row-act">
          {c.action
            ? <Button variant={c.needed ? "primary" : "default"} busy={running || working} onClick={onFix}>
                {working ? "Installing" : job?.status === "failed" ? "Try again" : result && "note" in result ? "Run again" : "Fix"}
              </Button>
            : c.group === "providers" ? <>
                <Button icon="download" onClick={() => { location.hash = "#/settings/env"; }}>Import team files</Button>
                <Button icon="key" onClick={onSettings}>Add a key</Button>
              </> : null}
        </div>
      )}
    </div>
  );
}
