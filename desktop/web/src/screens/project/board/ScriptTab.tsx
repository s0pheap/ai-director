// OWNER: agent "board" (see desktop/web/CONTRACT.md).
// Script: the agent's script as a readable page (falls back to the storyboard's narration), plus the brief.
import type { ReactNode } from "react";
import type { TabProps } from "../ProjectScreen";
import type { Board } from "../../../api/types";
import { Empty, clock, label } from "../../../ui";
import { Facts, Pane, list, num, obj, secs, span, str } from "./common";

interface Section {
  key: string;
  label: string | null;
  text: string;
  start: number | null;
  end: number | null;
  direction: string | null;
}

/** Sections from artifacts.script, or from the scenes' narration. Never throws on odd JSON. */
function sectionsOf(board: Board | null): { sections: Section[]; from: "script" | "storyboard" | null } {
  const script = obj(board?.artifacts?.script);
  const raw = list(script?.sections).length ? list(script?.sections) : list(script?.scenes);
  const fromScript: Section[] = [];
  raw.forEach((x, i) => {
    const s = obj(x);
    const text = s ? str(s.text) || str(s.narration) || str(s.content) || str(s.voiceover) : str(x);
    if (!text) return;
    fromScript.push({
      key: (s && str(s.id)) || `s${i}`,
      label: s ? str(s.label) || str(s.title) || str(s.heading) : null,
      text,
      start: s ? num(s.start_seconds) : null,
      end: s ? num(s.end_seconds) : null,
      direction: s ? str(s.speaker_directions) || str(obj(s.delivery_cues)?.delivery_note) : null,
    });
  });
  if (fromScript.length) return { sections: fromScript, from: "script" };
  const scenes = board?.storyboard?.scenes ?? [];
  const fromScenes = scenes
    .filter((s) => str(s.narration))
    .map((s, i) => ({
      key: s.id || `n${i}`, label: str(s.section_label) || str(s.description), text: str(s.narration) as string,
      start: s.start_seconds, end: s.end_seconds, direction: null,
    }));
  return { sections: fromScenes, from: fromScenes.length ? "storyboard" : null };
}

function words(sections: Section[]) {
  return sections.reduce((n, s) => n + s.text.split(/\s+/).filter(Boolean).length, 0);
}

export function ScriptTab({ board }: TabProps) {
  const { sections, from } = sectionsOf(board);
  const brief = obj(board?.artifacts?.brief);
  const script = obj(board?.artifacts?.script);
  if (!sections.length && !brief) {
    return (
      <Pane>
        <Empty title="No script yet">The script shows here as a page once the agent drafts it.</Empty>
      </Pane>
    );
  }
  const title = str(script?.title) || board?.title || "Script";
  const ends = sections.map((s) => s.end).filter((e): e is number => e != null);
  const total = num(script?.total_duration_seconds) ?? (ends.length ? Math.max(...ends) : null);
  const intent = str(obj(script?.voice_performance)?.performance_intent);
  const n = words(sections);

  return (
    <Pane narrow>
      {brief && <BriefCard brief={brief} />}
      {sections.length > 0 ? (
        <article className="board-page">
          <header className="board-page-head">
            <h2 className="serif">{title}</h2>
            <p>
              {[
                `${sections.length} ${sections.length === 1 ? "section" : "sections"}`,
                total != null ? clock(total) : null,
                `${n} words`,
                from === "storyboard" ? "from the scene narration" : null,
              ].filter(Boolean).join(" · ")}
            </p>
            {intent && <p className="board-page-intent">{intent}</p>}
          </header>
          {sections.map((s, i) => (
            <section key={s.key + i} className="board-para">
              <div className="board-para-side">
                <span className="board-para-n">{i + 1}</span>
                {span(s.start, s.end) && <span className="board-tc">{span(s.start, s.end)}</span>}
              </div>
              <div className="board-para-main">
                {s.label && <h4>{s.label}</h4>}
                {s.direction && <p className="board-para-dir">{s.direction}</p>}
                <p className="board-para-text">{s.text}</p>
              </div>
            </section>
          ))}
        </article>
      ) : (
        <Empty title="No script yet">The brief is ready. The script shows here once the agent drafts it.</Empty>
      )}
    </Pane>
  );
}

/** The brief: title, hook and the main facts. Unknown fields are left out on purpose. */
function BriefCard({ brief }: { brief: Record<string, unknown> }) {
  const audience = str(brief.target_audience) || str(brief.audience);
  const points = list(brief.key_points)
    .map((p) => str(p) || str(obj(p)?.text) || str(obj(p)?.point) || str(obj(p)?.title))
    .filter((p): p is string => !!p);
  const angle = str(brief.selected_angle) || str(obj(brief.selected_angle)?.title) || str(obj(brief.selected_angle)?.name);
  const dur = num(brief.target_duration_seconds);
  const lead = str(brief.hook) || str(brief.goal) || str(brief.core_message);
  const style = str(brief.style) || str(obj(brief.style)?.name);
  const facts: [string, ReactNode][] = [
    ["Message", lead !== str(brief.core_message) ? str(brief.core_message) : null],
    ["Goal", lead !== str(brief.goal) ? str(brief.goal) : null],
    ["Audience", audience],
    ["Tone", str(brief.tone)],
    ["Style", style],
    ["Platform", str(brief.target_platform) ? label(str(brief.target_platform) as string) : null],
    ["Length", dur != null ? secs(dur) : null],
    ["Angle", angle],
    ["Call to action", str(brief.cta) || str(obj(brief.cta)?.text)],
  ];
  return (
    <section className="board-brief" aria-label="Brief">
      <div className="board-brief-kicker">Brief</div>
      {lead && <p className="board-brief-lead">{lead}</p>}
      <Facts items={facts} />
      {points.length > 0 && (
        <ul className="board-brief-points">
          {points.slice(0, 8).map((p, i) => <li key={i}>{p}</li>)}
        </ul>
      )}
    </section>
  );
}
