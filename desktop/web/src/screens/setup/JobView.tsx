// A background install or update the page follows (desktop/jobs.py): the step it is on, a progress
// bar, and the last lines of output behind "Details". Used by the Setup screen and Settings > Updates.

import { useEffect, useState } from "react";
import { api, errorText } from "../../api/client";
import type { Job } from "../../api/types";
import { Icon, Progress, Spinner } from "../../ui";
import "./job.css";

/** Follows job `name` (polling once a second while it runs). `first` is the answer that started it. */
export function useJob(name: string | null, first?: Job | null, onEnd?: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(first ?? null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!name) return;
    let alive = true;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const j = await api.job(name);
        if (!alive) return;
        setJob(j);
        setError(null);
        if (j.status === "running") timer = window.setTimeout(tick, 1000);
        else onEnd?.(j);
      } catch (e) {
        if (!alive) return;
        setError(errorText(e));
        timer = window.setTimeout(tick, 3000);
      }
    };
    tick();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [name]); // eslint-disable-line react-hooks/exhaustive-deps
  return { job, error };
}

export function JobView({ job, error }: { job: Job | null; error?: string | null }) {
  const [open, setOpen] = useState(false);
  if (!job) return <div className="job"><Spinner /> Starting…</div>;
  const total = job.steps.length || 1;
  const now = job.steps[Math.min(job.step, job.steps.length - 1)];
  const tone = job.status === "failed" ? "bad" : job.status === "done" ? "ok" : "run";
  return (
    <div className={`job ${tone}`} role="status">
      <div className="job-head">
        {job.status === "running" ? <Spinner /> : <Icon name={job.status === "done" ? "check" : "x"} size={14} />}
        <b>
          {job.status === "done" ? "Done" : job.status === "failed" ? "Stopped" : `Step ${Math.min(job.step + 1, total)} of ${total}`}
        </b>
        {job.status === "running" && now && <span>{now}…</span>}
      </div>
      <Progress value={job.status === "done" ? 1 : job.step / total} />
      {job.error && <div className="job-error">{job.error}</div>}
      {error && <div className="job-error">Lost touch with the app: {error}</div>}
      {job.lines.length > 0 && (
        <>
          <button className="job-more" onClick={() => setOpen(!open)}>{open ? "Hide details" : "Details"}</button>
          {open && <pre className="job-lines">{job.lines.join("\n")}</pre>}
        </>
      )}
    </div>
  );
}
