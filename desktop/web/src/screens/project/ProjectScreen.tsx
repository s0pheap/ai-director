// The project frame (foundation, not an agent's area): title, meta line, stage rail, tabs, and the
// Needs-you column. It loads the board once and on every file change, and hands it to the tabs.

import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "../../api/client";
import { useLive } from "../../api/live";
import type { Board } from "../../api/types";
import { useApp } from "../../app/store";
import type { ProjectTab } from "../../app/store";
import { Button, Modal, Pill, Spinner, Tabs, label, useToast } from "../../ui";
import { StudioTab } from "./studio/StudioTab";
import { NeedsPanel } from "./needs/NeedsPanel";
import { StoryboardTab } from "./board/StoryboardTab";
import { TimelineTab } from "./timeline/TimelineTab";
import { ScriptTab } from "./board/ScriptTab";
import { MediaTab } from "./board/MediaTab";

/** Every tab and the Needs-you panel get exactly these props. */
export interface TabProps {
  project: string;
  /** null until the agent has written project files (a brand-new production) or while loading. */
  board: Board | null;
  reloadBoard: () => void;
}

export function ProjectScreen({ project, tab }: { project: string; tab: ProjectTab }) {
  const { go, projects, refreshProjects } = useApp();
  const toast = useToast();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [board, setBoard] = useState<Board | null>(null);
  const [loaded, setLoaded] = useState(false); // first answer in: null now means "no files yet"
  const tick = useLive(project, ["files"], 4000, 30000);
  const reloadBoard = useCallback(() => {
    api.board(project).then(setBoard).catch(() => setBoard(null)).finally(() => setLoaded(true));
  }, [project]);
  useEffect(reloadBoard, [reloadBoard, tick]);

  const item = projects.find((p) => p.id === project);
  const title = board?.title || item?.title || project;
  const stages = (board?.stages || []).filter((s) => !s.undeclared);
  const styleId = board?.style_playbook || board?.storyboard?.style_playbook || "";
  const style = styleId ? `${styleId.startsWith("lemo:") ? "Lemo-Opuscar · " : ""}${label(styleId.replace(/^(lemo|om):/, ""))} look` : "";
  const props: TabProps = { project, board, reloadBoard };
  const remove = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteProject(project);
      setConfirmDelete(false);
      refreshProjects();
      toast(`Deleted “${title}”.`);
      go({ view: "home" });
    } catch (e) {
      setDeleteError(errorText(e));
    } finally {
      setDeleting(false);
    }
  };
  const tabs: { id: ProjectTab; label: string; badge?: number }[] = [
    { id: "studio", label: "Studio" },
    { id: "storyboard", label: "Storyboard" },
    { id: "timeline", label: "Timeline" },
    { id: "script", label: "Script" },
    { id: "media", label: "Media" },
  ];

  return (
    <div className="proj">
      <section className="proj-centre">
        <header className="proj-head">
          <div className="proj-title">
            <h1>{title}</h1>
            <Button size="sm" variant="ghost" icon="trash" onClick={() => { setDeleteError(null); setConfirmDelete(true); }}
              title={item?.busy ? "Stop the agent first" : "Delete this project"}>Delete</Button>
          </div>
          <div className="proj-meta">
            {item?.pending ? <Pill tone="ember">● Waiting for you</Pill> : item?.busy ? <Pill tone="ok">● {item.busy === "queued" ? "Queued" : item.busy === "preparing" ? "Preparing" : "Working"}</Pill> : null}
            {board && board.pipeline.pipeline_type !== "unknown" && <span>{label(board.pipeline.pipeline_type)}</span>}
            {style && <span>{style}</span>}
            {board?.storyboard?.total_duration_seconds ? <span>{Math.round(board.storyboard.total_duration_seconds)} s</span> : null}
          </div>
          {stages.length > 0 && (
            <div className="rail" aria-label="Pipeline stages">
              {stages.map((s) => (
                <div key={s.name} className={`rail-stage ${s.status}`} title={`${label(s.name)}: ${label(s.status)}`}>
                  <i /><span>{label(s.name)}</span>
                </div>
              ))}
            </div>
          )}
        </header>
        <Tabs className="proj-tabs" tabs={tabs} value={tab} onChange={(t) => go({ view: "project", project, tab: t })} />
        <div className="proj-body">
          {!loaded && tab !== "studio" && <div className="empty"><Spinner /></div>}
          {tab === "studio" && <StudioTab {...props} />}
          {loaded && tab === "storyboard" && <StoryboardTab {...props} />}
          {loaded && tab === "timeline" && <TimelineTab key={project} {...props} />}
          {loaded && tab === "script" && <ScriptTab {...props} />}
          {loaded && tab === "media" && <MediaTab {...props} />}
        </div>
      </section>
      <aside className="proj-needs" aria-label="Needs you">
        <NeedsPanel {...props} />
      </aside>
      {confirmDelete && (
        <Modal title="Delete this project?" onClose={() => !deleting && setConfirmDelete(false)} actions={<>
          <Button variant="ghost" onClick={() => setConfirmDelete(false)} disabled={deleting}>Keep it</Button>
          <Button variant="danger" icon="trash" busy={deleting} disabled={!!item?.busy} onClick={remove}>Delete for good</Button>
        </>}>
          <p className="muted">
            “{title}” and everything in it go from this PC: its pictures, voice, music, renders and the chat with the agent.
            This can't be undone. Copy any video you want to keep out of the Media tab first.
          </p>
          {item?.busy && <p className="field-error">The agent is working on this project. Stop it in the Studio tab first.</p>}
          {deleteError && <p className="field-error">{deleteError}</p>}
        </Modal>
      )}
    </div>
  );
}
