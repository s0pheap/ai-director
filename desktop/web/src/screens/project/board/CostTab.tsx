// OWNER: agent "board" (see desktop/web/CONTRACT.md).
// Cost: what the production spent, against its budget, by provider and by stage.
import type { TabProps } from "../ProjectScreen";
import { useApp } from "../../../app/store";
import { Empty, Progress, label, money } from "../../../ui";
import { Pane, SectionHead, num, obj } from "./common";

const isClaude = (name: string) => /claude/i.test(name);
const usd = (v: number) => money(v, v > 0 && v < 0.01 ? 3 : 2);

function Bars({ rows }: { rows: { name: string; value: number; note?: string; claude?: boolean }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 0.000001);
  const sum = rows.reduce((n, r) => n + r.value, 0);
  return (
    <div className="board-bars">
      {rows.map((r, i) => (
        <div key={r.name} className={`board-bar ${i === 0 && r.value > 0 ? "top" : ""}`}>
          <span className="board-bar-name" title={r.name}>{r.name}</span>
          <span className="board-bar-track"><b style={{ width: `${(r.value / max) * 100}%` }} /></span>
          <span className="board-bar-v">{usd(r.value)}</span>
          <span className="board-bar-pct">{sum > 0 ? `${Math.round((r.value / sum) * 100)}%` : ""}</span>
        </div>
      ))}
    </div>
  );
}

export function CostTab({ board }: TabProps) {
  const { status } = useApp();
  const cost = board?.cost ?? null;
  const byProvider = Object.entries(obj(cost?.by_provider) ?? {})
    .map(([name, v]) => ({ name, value: num(v) ?? 0, claude: isClaude(name) }))
    .filter((r) => r.value > 0)
    .sort((a, b) => b.value - a.value);
  const providerSum = byProvider.reduce((n, r) => n + r.value, 0);
  const spent = num(cost?.total_spent_usd) ?? (byProvider.length ? providerSum : null);

  // per stage: an explicit by_stage map wins; otherwise the running total at each stage's checkpoint
  const stageRows: { name: string; value: number }[] = [];
  const byStage = obj(cost?.by_stage);
  if (byStage) {
    for (const [name, v] of Object.entries(byStage)) if ((num(v) ?? 0) > 0) stageRows.push({ name: label(name), value: num(v) as number });
  } else {
    let before = 0;
    for (const s of board?.stages ?? []) {
      const total = num(s.cost_snapshot?.total_spent_usd);
      if (total == null) continue;
      const d = Math.max(0, total - before);
      before = Math.max(before, total);
      if (d > 0) stageRows.push({ name: label(s.name), value: d });
    }
  }

  if (spent == null) {
    return (
      <Pane>
        <Empty title="Nothing spent yet">What the agent and its paid tools cost shows here as the production runs.</Empty>
      </Pane>
    );
  }

  const remaining = num(cost?.budget_remaining_usd);
  const budget = num(cost?.budget_usd) ?? (remaining != null ? spent + remaining : null);
  const claude = byProvider.filter((r) => r.claude).reduce((n, r) => n + r.value, 0);
  const tools = providerSum - claude;
  const turnBudget = status?.app?.budget_usd;
  const share = budget ? spent / budget : null;

  return (
    <Pane>
      <div className="board-figs">
        <div className="board-fig main">
          <small>Spent on this production</small>
          <b>{usd(spent)}</b>
          {budget ? (
            <>
              <Progress value={Math.min(1, spent / budget)} />
              <span className={`board-fig-sub ${share != null && share > 0.9 ? "warn" : ""}`}>
                {Math.round((share ?? 0) * 100)}% of the {usd(budget)} budget · {usd(Math.max(0, budget - spent))} left
              </span>
            </>
          ) : (
            <span className="board-fig-sub">No budget set for this production</span>
          )}
        </div>
        {byProvider.length > 0 && (
          <>
            <div className="board-fig">
              <small>Claude (the agent)</small>
              <b>{usd(claude)}</b>
            </div>
            <div className="board-fig">
              <small>Paid tools</small>
              <b>{usd(tools)}</b>
              <span className="board-fig-sub">pictures, voice, music</span>
            </div>
          </>
        )}
      </div>

      {byProvider.length > 0 && (
        <section className="board-sec">
          <SectionHead title="Where it went" note={`${byProvider.length} ${byProvider.length === 1 ? "source" : "sources"}`} />
          <Bars rows={byProvider} />
        </section>
      )}

      {stageRows.length > 0 && (
        <section className="board-sec">
          <SectionHead title="By stage" />
          <Bars rows={stageRows.map((r) => ({ ...r, claude: true }))} />
        </section>
      )}

      <p className="board-foot">
        “Claude (agent)” is the Claude Code usage reported for each turn{turnBudget ? <>, capped at {usd(turnBudget)} per turn in Settings</> : null}.
        Tool prices are what each provider reported.
      </p>
    </Pane>
  );
}
