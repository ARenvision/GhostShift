// History view (Requirements 16.7, 14.16, 15.7-15.10, 13.11, 12.5). Every number shown comes from
// the Backend; nothing operational is computed here. Category totals per run are read from each
// selected run's summary because /api/history rows carry no category_totals field.
import { useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { api } from "../api/client";
import {
  qk,
  useConfig,
  useEvaluation,
  useHistory,
  usePlan,
  useRuns,
  useWalkForward,
} from "../api/hooks";
import type {
  EvaluationOutcome,
  HistoryRunSummary,
  RunResultSummary,
  WalkForwardOutcome,
} from "../api/types";
import { ChartWithTable } from "../components/ChartWithTable";
import { EvaluationEligibility } from "../components/EvaluationEligibility";
import { ScrollTable } from "../components/ScrollTable";
import { GENERATED_RUN_LABEL } from "./PlanningPanel";

const OUTCOMES = [
  "defect_count",
  "correction_effort_min",
  "full_stop_min",
  "slowdown_loss_min",
  "finish_min",
] as const;

const OUTCOME_LABELS: Record<string, string> = {
  defect_count: "Affected packages",
  correction_effort_min: "Correction effort",
  full_stop_min: "Full-stop delay",
  slowdown_loss_min: "Slowdown loss",
  finish_min: "Finish time",
};

const UNIT_LABELS: Record<string, string> = { count: "affected packages", minutes: "minutes" };

const METHOD_LABELS: Record<string, string> = { neural: "Neural forecast", baseline: "Baseline forecast" };

/** Runs selected by default: the most recent few, so the page does not fetch every summary. */
const DEFAULT_SELECTION = 5;

export const LIMITED_INFORMATION_TEXT =
  "Independent random run outcomes provide limited predictable information, so neither forecast is expected to predict them well. The neural evaluation is experimental.";

export const CATEGORY_METHOD_TEXT =
  "Category forecast method: the predicted number of affected packages is split across the eight error categories using the category shares observed over the same history window.";

function fmt(n: number | null | undefined, digits = 2): string {
  return n === null || n === undefined ? "—" : n.toFixed(digits);
}

function unitText(unit: string): string {
  return UNIT_LABELS[unit] ?? unit;
}

function sourceText(r: HistoryRunSummary): string {
  return r.origin === "generated" ? GENERATED_RUN_LABEL : "interactive run";
}

function lowerText(better: string | null): string {
  if (better === null) return "Not enough scored runs";
  if (better === "tie") return "Tie (equal error)";
  return `${METHOD_LABELS[better] ?? better} has the lower error`;
}

// ---- Selecting runs, trends, categories ---------------------------------------------

interface TrendRow {
  run: string;
  affected: number;
  finish: number;
  correction: number;
  fullStop: number;
  slowdown: number;
}

function trendRows(runs: readonly HistoryRunSummary[]): TrendRow[] {
  return runs.map((r) => ({
    run: `#${r.completion_seq}`,
    affected: r.defect_count,
    finish: r.finish_min,
    correction: r.correction_effort_min,
    fullStop: r.full_stop_min,
    slowdown: r.slowdown_loss_min,
  }));
}

type CategoryRow = { category: string; [column: string]: string | number };

function CategorySection({ runs }: { runs: readonly HistoryRunSummary[] }) {
  const config = useConfig();
  const summaries = useQueries({
    queries: runs.map((r) => ({
      queryKey: qk.summary(r.run_id),
      queryFn: () => api.summary(r.run_id),
      retry: false,
    })),
  });
  const runsList = useRuns("planned");
  const planned = runsList.data?.runs.length ? runsList.data.runs[runsList.data.runs.length - 1] : undefined;
  const plan = usePlan(planned?.plan_id);

  const names = config.data?.error_categories ?? {};
  const loaded: { run: HistoryRunSummary; summary: RunResultSummary }[] = [];
  let pending = false;
  const missing: string[] = [];
  summaries.forEach((q, i) => {
    const run = runs[i];
    if (!run) return;
    if (q.data) loaded.push({ run, summary: q.data });
    else if (q.isError) missing.push(`#${run.completion_seq}`);
    else pending = true;
  });

  const forecast = plan.data?.forecasts.find((f) => f.status === "available" && f.categories.length > 0);
  const keys = new Set<string>();
  for (const { summary } of loaded) Object.keys(summary.category_totals).forEach((k) => keys.add(k));
  const ordered = [...keys].sort((a, b) => Number(a) - Number(b));

  const rows: CategoryRow[] = ordered.map((k) => {
    const row: CategoryRow = { category: names[k] ?? `Category ${k}` };
    for (const { run, summary } of loaded) row[`run_${run.run_id}`] = summary.category_totals[k] ?? 0;
    return row;
  });

  const series = [
    ...loaded.map(({ run }) => ({
      key: `run_${run.run_id}`,
      label: `Run #${run.completion_seq}`,
      unit: "affected packages",
    })),
  ];

  return (
    <section aria-label="Recurring categories">
      <h3>Recurring categories</h3>
      {runs.length === 0 && <p>Select at least one run to see its categories.</p>}
      {pending && <p role="status">Loading category totals…</p>}
      {missing.length > 0 && <p role="alert">Category totals are unavailable for run {missing.join(", ")}.</p>}
      {rows.length > 0 && (
        <ChartWithTable
          title="Recorded affected packages by category"
          data={rows}
          xKey="category"
          chart="bar"
          series={series}
          preserveSeriesOrder
        />
      )}
      <p className="muted small">Recorded counts from the selected completed runs, shown oldest first.</p>
      {forecast && (
        <ChartWithTable
          title="Forecast affected packages for the next plan"
          data={[...forecast.categories].sort((a, b) => a.category - b.category).map((c) => ({
            category: names[String(c.category)] ?? `Category ${c.category}`,
            forecast: Number(c.expected_count.toFixed(1)),
          }))}
          xKey="category"
          chart="bar"
          series={[{ key: "forecast", label: "Expected in next plan", unit: "affected packages" }]}
        />
      )}
      <p className="muted small">{CATEGORY_METHOD_TEXT}</p>
    </section>
  );
}

// ---- Live evaluation ---------------------------------------------------------------------

interface ErrorRow {
  forecast: string;
  neural: number | undefined;
  baseline: number | undefined;
}

function errorRows(o: EvaluationOutcome): ErrorRow[] {
  const baseline = new Map(o.methods.baseline.errors.map((e) => [e[0], e[3]]));
  const neural = new Map(o.methods.neural.errors.map((e) => [e[0], e[3]]));
  const ids = o.methods.neural.errors.map((e) => e[0]);
  for (const e of o.methods.baseline.errors) if (!neural.has(e[0])) ids.push(e[0]);
  return ids.map((id, i) => ({
    forecast: `${i + 1}: ${id}`,
    neural: neural.get(id),
    baseline: baseline.get(id),
  }));
}

function EvaluationSection() {
  const evaluation = useEvaluation("bounded");
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number]>("finish_min");
  const ev = evaluation.data;

  return (
    <section aria-label="Live forecast evaluation">
      <h3>Live forecast evaluation</h3>
      <p role="note">{LIMITED_INFORMATION_TEXT}</p>
      {evaluation.isError && <p role="alert">The evaluation could not be loaded.</p>}
      {!ev && !evaluation.isError && <p>Loading evaluation…</p>}
      {ev && (
        <>
          <p>
            {ev.label}. Scored on {ev.n_scored} completed target run{ev.n_scored === 1 ? "" : "s"}, the same
            runs for both methods.
          </p>
          {ev.experimental && <p role="note">Experimental: the neural evaluation is not yet proven.</p>}
          {ev.small_sample && (
            <p role="note">Small sample: only {ev.n_scored} runs have been scored, so treat these errors with caution.</p>
          )}
          {ev.n_scored === 0 ? (
            <EvaluationEligibility scored={0} />
          ) : (
            <>
              <ScrollTable><table>
                <caption>Forecast error by outcome (actual minus predicted)</caption>
                <thead>
                  <tr>
                    <th scope="col">Measure</th>
                    <th scope="col">Unit</th>
                    <th scope="col">Neural MAE</th>
                    <th scope="col">Neural RMSE</th>
                    <th scope="col">Neural n_scored</th>
                    <th scope="col">Baseline MAE</th>
                    <th scope="col">Baseline RMSE</th>
                    <th scope="col">Baseline n_scored</th>
                    <th scope="col">Lower error</th>
                  </tr>
                </thead>
                <tbody>
                  {OUTCOMES.map((k) => {
                    const o = ev.outcomes[k];
                    if (!o) return null;
                    const { neural, baseline } = o.methods;
                    return (
                      <tr key={k}>
                        <th scope="row">{OUTCOME_LABELS[k]}</th>
                        <td>{unitText(neural.unit)}</td>
                        <td>{fmt(neural.mae)}</td>
                        <td>{fmt(neural.rmse)}</td>
                        <td>{neural.n_scored}</td>
                        <td>{fmt(baseline.mae)}</td>
                        <td>{fmt(baseline.rmse)}</td>
                        <td>{baseline.n_scored}</td>
                        <td>{lowerText(o.better_method)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table></ScrollTable>

              <label>
                Outcome for the error plot{" "}
                <select
                  aria-label="Outcome for the error plot"
                  value={outcome}
                  onChange={(e) => setOutcome(e.target.value as (typeof OUTCOMES)[number])}
                >
                  {OUTCOMES.map((k) => (
                    <option key={k} value={k}>
                      {OUTCOME_LABELS[k]}
                    </option>
                  ))}
                </select>
              </label>
              {ev.outcomes[outcome] && (
                <ChartWithTable
                  title={`Prediction error over successive saved forecasts: ${OUTCOME_LABELS[outcome]}`}
                  data={errorRows(ev.outcomes[outcome])}
                  xKey="forecast"
                  chart="line"
                  series={[
                    {
                      key: "neural",
                      label: "Neural forecast error (actual minus predicted)",
                      unit: unitText(ev.outcomes[outcome].methods.neural.unit),
                    },
                    {
                      key: "baseline",
                      label: "Baseline forecast error (actual minus predicted)",
                      unit: unitText(ev.outcomes[outcome].methods.baseline.unit),
                    },
                  ]}
                />
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

// ---- Walk-forward (retrospective) -------------------------------------------------------

function WalkForwardSection({ win }: { win: number }) {
  const walk = useWalkForward(win);
  const wf = walk.data;
  return (
    <section aria-label="Walk-forward check (retrospective)">
      <h3>Walk-forward check (retrospective)</h3>
      <p>
        This is a retrospective check, not the live evaluation of saved forecasts. Each step trains on earlier
        runs only and scores the next run. Nothing here is saved.
      </p>
      {walk.isError && <p role="alert">The walk-forward check could not be loaded.</p>}
      {!wf && !walk.isError && <p>Loading walk-forward check…</p>}
      {wf && (
        <>
          <p>
            {wf.label}. {wf.n_scored} step{wf.n_scored === 1 ? "" : "s"} scored with both methods, over{" "}
            {wf.n_runs} runs.
          </p>
          {wf.experimental && <p role="note">Experimental: the neural evaluation is not yet proven.</p>}
          {wf.n_scored === 0 ? (
            <p>Both methods are not yet available on any step, so there is nothing to compare.</p>
          ) : (
            <ScrollTable><table>
              <caption>Walk-forward error by outcome</caption>
              <thead>
                <tr>
                  <th scope="col">Measure</th>
                  <th scope="col">Unit</th>
                  <th scope="col">Neural MAE</th>
                  <th scope="col">Neural RMSE</th>
                  <th scope="col">Baseline MAE</th>
                  <th scope="col">Baseline RMSE</th>
                  <th scope="col">Steps scored</th>
                  <th scope="col">Lower error</th>
                </tr>
              </thead>
              <tbody>
                {OUTCOMES.map((k) => {
                  const o: WalkForwardOutcome | undefined = wf.outcomes[k];
                  if (!o) return null;
                  return (
                    <tr key={k}>
                      <th scope="row">{OUTCOME_LABELS[k]}</th>
                      <td>{unitText(o.methods.neural.unit)}</td>
                      <td>{fmt(o.methods.neural.mae)}</td>
                      <td>{fmt(o.methods.neural.rmse)}</td>
                      <td>{fmt(o.methods.baseline.mae)}</td>
                      <td>{fmt(o.methods.baseline.rmse)}</td>
                      <td>{o.methods.neural.n}</td>
                      <td>{lowerText(o.better_method)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table></ScrollTable>
          )}
        </>
      )}
    </section>
  );
}

// ---- View --------------------------------------------------------------------------------------

export function HistoryView() {
  const config = useConfig();
  const minW = config.data?.history_window.min ?? 5;
  const maxW = config.data?.history_window.max ?? 20;
  const [windowSel, setWindowSel] = useState<number | null>(null);
  const [selected, setSelected] = useState<ReadonlySet<string> | null>(null);
  const win = windowSel ?? maxW;
  const history = useHistory(win);
  const h = history.data;

  const windows: number[] = [];
  for (let w = minW; w <= maxW; w++) windows.push(w);

  const allRuns = [...(h?.runs ?? [])].sort((a, b) => a.completion_seq - b.completion_seq);
  const chosenIds: ReadonlySet<string> =
    selected ?? new Set(allRuns.slice(-DEFAULT_SELECTION).map((r) => r.run_id));
  const chosen = allRuns.filter((r) => chosenIds.has(r.run_id));

  function toggle(id: string) {
    const next = new Set(chosenIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  }

  return (
    <section className="history-view" aria-labelledby="view-title" style={{ gridColumn: "1 / -1" }}>
      <h2 id="view-title" className="view-title">
        History
      </h2>

      <section aria-label="History window">
        <h3>History window</h3>
        <label>
          Comparable runs to show (most recent){" "}
          <select
            aria-label="History window"
            value={win}
            onChange={(e) => setWindowSel(Number(e.target.value))}
          >
            {windows.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </label>
        <p aria-live="polite">
          {h ? `Using ${h.used_count} of ${h.window_length} comparable runs` : "Loading history…"}
        </p>
        {history.isError && <p role="alert">The run history could not be loaded.</p>}
      </section>

      <section aria-label="Select runs">
        <h3>Select runs</h3>
        {h && allRuns.length === 0 ? (
          <p>No comparable runs have been completed yet.</p>
        ) : (
          allRuns.length > 0 && (
            <ScrollTable><table>
              <caption>Comparable runs (oldest first)</caption>
              <thead>
                <tr>
                  <th scope="col">Select</th>
                  <th scope="col">Run</th>
                  <th scope="col">Source</th>
                  <th scope="col">Affected packages</th>
                  <th scope="col">Finish time (minutes)</th>
                  <th scope="col">Interruptions</th>
                </tr>
              </thead>
              <tbody>
                {allRuns.map((r) => (
                  <tr key={r.run_id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Select run #${r.completion_seq}`}
                        checked={chosenIds.has(r.run_id)}
                        onChange={() => toggle(r.run_id)}
                      />
                    </td>
                    <th scope="row">#{r.completion_seq}</th>
                    <td>{sourceText(r)}</td>
                    <td>{r.defect_count}</td>
                    <td>{fmt(r.finish_min, 1)}</td>
                    <td>{r.interruption_count}</td>
                  </tr>
                ))}
              </tbody>
            </table></ScrollTable>
          )
        )}
      </section>

      <section aria-label="Trends">
        <h3>Trends in the selected runs</h3>
        {chosen.length === 0 ? (
          <p>Select at least one run to compare trends.</p>
        ) : (
          <>
            <ChartWithTable
              title="Affected packages per run"
              data={trendRows(chosen)}
              xKey="run"
              chart="line"
              series={[{ key: "affected", label: "Affected packages", unit: "affected packages" }]}
            />
            <ChartWithTable
              title="Minutes per run"
              data={trendRows(chosen)}
              xKey="run"
              chart="line"
              series={[
                { key: "finish", label: "Finish time", unit: "minutes" },
                { key: "correction", label: "Correction effort", unit: "minutes" },
                { key: "fullStop", label: "Full-stop delay", unit: "minutes" },
                { key: "slowdown", label: "Slowdown loss", unit: "minutes" },
              ]}
            />
          </>
        )}
      </section>

      <CategorySection runs={chosen} />
      <EvaluationSection />
      <WalkForwardSection win={win} />
    </section>
  );
}

export default HistoryView;
