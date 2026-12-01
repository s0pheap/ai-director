// Settings > Updates: this version, what's new on GitHub, and Update now: it updates here, in the
// background (progress below), then Restart opens the new version. If a step fails, "Full update"
// runs install.ps1 in a window as before. Server: desktop/update_routes.py.

import { useEffect, useState } from "react";
import { api, errorText } from "../../api/client";
import type { Job, UpdateStatus } from "../../api/types";
import { Button, Icon, Modal, Pill, Spinner, ago } from "../../ui";
import { JobView, useJob } from "../setup/JobView";

export function UpdatesPanel() {
  const [info, setInfo] = useState<UpdateStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [running, setRunning] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState<Job | null>(null);
  const { job, error: jobError } = useJob(started ? "update" : null, started);
  const [restarting, setRestarting] = useState(false);

  const check = async () => {
    setChecking(true);
    setError(null);
    try {
      setInfo(await api.checkUpdate());
    } catch (e) {
      setError(errorText(e));
    } finally {
      setChecking(false);
    }
  };
  useEffect(() => {
    api.update().then((u) => {
      setInfo(u);
      if (!u.checked) check();
    }).catch((e) => setError(errorText(e)));
  }, []);

  const start = async () => {
    setRunning(true);
    setError(null);
    try {
      setStarted(await api.startUpdate());
      setConfirm(false);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setRunning(false);
    }
  };
  const restart = async () => {
    setRestarting(true);
    try {
      await api.restartApp();
      setNote("AI Director is restarting on the new version…");
    } catch (e) {
      setError(errorText(e));
      setRestarting(false);
    }
  };
  const fullUpdate = async () => {  // the old way: install.ps1 in a window, then the app opens again
    setRunning(true);
    setError(null);
    try {
      setNote((await api.runUpdate()).note);
    } catch (e) {
      setError(errorText(e));
      setRunning(false);
    }
  };

  if (!info) return <div className="settings-card">{error ? <p className="field-error">{error}</p> : <Spinner />}</div>;
  const v = info.version;
  const remote = info.remote;
  const behind = remote?.behind ?? 0;
  const local = v.ok ? v.local_changes : [];

  return (
    <div className="settings-stack">
      <section className="settings-card">
        <header className="settings-card-head">
          <h2>AI Director</h2>
          {behind > 0 ? <Pill tone="ember">Update available</Pill> : remote ? <Pill tone="ok">Up to date</Pill> : null}
        </header>
        {v.ok ? (
          <p className="settings-card-help">
            Version <span className="mono">{v.commit}</span> from {new Date(v.date).toLocaleDateString()} · branch <span className="mono">{v.branch}</span>
            <br />Latest change: {v.subject}
          </p>
        ) : (
          <p className="field-error">Can't read this copy's version: {v.error}</p>
        )}
        <div className="settings-actions">
          <Button icon="refresh" busy={checking} onClick={check}>Check for updates</Button>
          {info.checked && <span className="muted">Checked {ago(info.checked)}</span>}
        </div>
        {info.error && <p className="field-error">{info.error}</p>}
        {remote?.note && <p className="settings-card-help">{remote.note}</p>}
      </section>

      {started && (
        <section className="settings-card">
          <header className="settings-card-head"><h2>Updating</h2></header>
          <JobView job={job} error={jobError} />
          {job?.status === "done" && (
            <div className="settings-actions">
              <Button variant="primary" icon="refresh" busy={restarting} onClick={restart}>Restart AI Director</Button>
              <span className="muted">Takes a few seconds. Your projects stay as they are.</span>
            </div>
          )}
          {job?.status === "failed" && (
            <div className="settings-actions">
              <Button icon="refresh" onClick={start}>Try again</Button>
              <Button busy={running} onClick={fullUpdate}>Full update in a window</Button>
            </div>
          )}
          {error && <p className="field-error">{error}</p>}
          {note && <p className="settings-note"><Icon name="check" size={13} />{note}</p>}
        </section>
      )}

      {behind > 0 && !started && (
        <section className="settings-card">
          <header className="settings-card-head"><h2>{behind === 1 ? "1 change is waiting" : `${behind} changes are waiting`}</h2></header>
          <ul className="settings-card-help">
            {remote!.changes.map((c, i) => <li key={i}>{c.replace(/^\w+(\([^)]*\))?:\s*/, "")}</li>)}
            {behind > remote!.changes.length && <li>…and {behind - remote!.changes.length} more</li>}
          </ul>
          {local.length > 0 && (
            <p className="field-error">
              This copy has its own changes ({local.slice(0, 3).join(", ")}{local.length > 3 ? "…" : ""}), so it won't update itself.
              Ask whoever changed it to save them to GitHub first.
            </p>
          )}
          <div className="settings-actions">
            <Button variant="primary" icon="download" disabled={!info.can_update || local.length > 0} onClick={() => setConfirm(true)}>
              Update now
            </Button>
            {!info.can_update && <span className="muted">Run install.ps1 to update on this system.</span>}
          </div>
          {note && <p className="settings-note"><Icon name="check" size={13} />{note}</p>}
        </section>
      )}

      {confirm && (
        <Modal title="Update AI Director?" onClose={() => !running && setConfirm(false)} actions={<>
          <Button variant="ghost" disabled={running} onClick={() => setConfirm(false)}>Not now</Button>
          <Button variant="primary" busy={running} onClick={start}>Update</Button>
        </>}>
          <p className="muted">
            AI Director downloads the new version here (usually under a minute), then asks you to restart it.
            Your projects, keys and settings stay as they are. A video that is being made must finish first.
          </p>
          {error && <p className="field-error">{error}</p>}
        </Modal>
      )}
    </div>
  );
}
