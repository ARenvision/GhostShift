// Results view (Requirements 8.12, 9.1, 9.10-9.13, 16.5, 16.6, 16.8, 16.12, 15.7, 15.9, 24.6, 29.3).
// Every operational number comes from the Backend (summary, staffing, plan, evaluation, replay).
// This file formats and labels only: it computes no variance, staffing count or capacity reference.
import { useState } from "react";
import { useParams } from "react-router-dom";
import { isApiError } from "../api/client";
import {
  useConfig,
  useEvaluation,
  usePlan,
  useReplay,
  useRuns,
  useStaffing,
  useSummary,
} from "../api/hooks";
import type {
  EvaluationBasis,
  EvaluationResponse,
  ExactFraction,
  PlanComparison,
  RunResultSummary,
  RunSummary,
  StaffingResponse,
} from "../api/types";
import { ChartWithTable } from "../components/ChartWithTable";
import { EvaluationEligibility } from "../components/EvaluationEligibility";
import { MethodologyPanel } from "../components/MethodologyPanel";
import { ScrollTable } from "../components/ScrollTable";
import { NOT_PRODUCTION_TEXT, StaffingCard } from "../components/StaffingCard";
import {
  LABOR_LABEL,
  formatDuration,
  formatHoursFraction,
  formatMinutes,
  formatPercent,
  fractionToNumber,
  ticksToMinutes,
} from "../units";

const COUNT_OUTCOME = "defect_count";
const MINUTE_OUTCOMES = ["correction_effort_min", "full_stop_min", "slowdown_loss_min", "finish_min"] as const;
const ALL_OUTCOMES = [COUNT_OUTCOME, ...MINUTE_OUTCOMES] as const;

const OUTCOME_LABELS: Record<string, string> = {
  defect_count: "Affected packages",
  correction_effort_min: "Correction effort (minutes)",
  full_stop_min: "Full-stop delay (minutes)",
  slowdown_loss_min: "Slowdown loss (minutes)",
  finish_min: "Finish time (minutes)",
};

export const EMPTY_RESULTS_MESSAGE =
  "There is no completed run yet. Finish a shift on the Warehouse page to see its results.";

// ---- Variance wording (presentation only; the value comes from the Backend) -------------

function asNumber(v: number | ExactFraction): number {
  return typeof v === "number" ? v : fractionToNumber(v);
}

/** Positive variances read "+N additional ..."; zero and negative values are worded plainly. */
export function varianceText(value: number | ExactFraction, unit: "minutes" | "packages"): string {
  const n = asNumber(value);
  const digits = unit === "minutes" ? 1 : 0;
  const noun = unit === "minutes" ? "minutes" : "affected packages";
  if (n > 0) return `+${n.toFixed(digits)} additional ${noun}`;
  if (n < 0) return `${Math.abs(n).toFixed(digits)} fewer ${noun} than planned`;
  return `0 ${noun} (matches the plan)`;
}

export function VarianceCell({ value, unit }: { value: number | ExactFraction | undefined; unit: "minutes" | "packages" }) {
  if (value === undefined) return <>not provided by the API</>;
  return <>{varianceText(value, unit)}</>;
}

// ---- Helpers ----------------------------------------------------------------------------

function fmt(n: number | null | undefined, digits = 1): string {
  return n === null || n === undefined ? "—" : n.toFixed(digits);
}

/** The most recently completed run: latest `completed_at`, else the last one listed. */
export function latestCompleted(runs: readonly RunSummary[] | undefined): RunSummary | null {
  if (!runs || runs.length === 0) return null;
  let best = runs[runs.length - 1] as RunSummary;
  for (const r of runs) {
    if (r.completed_at && (!best.completed_at || r.completed_at > best.completed_at)) best = r;
  }
  return best;
}

function actualOf(pc: PlanComparison, key: string): number {
  const a = pc.actual as unknown as Record<string, number | ExactFraction>;
  const v = a[key];
  return v === undefined ? 0 : asNumber(v);
}

interface CompareRow {
  measure: string;
  plan: number | undefined;
  baseline: number | undefined;
  neural: number | undefined;
  actual: number | undefined;
}

// ---- Sections ---------------------------------------------------------------------------

function ComparisonSection({ pc, raw }: { pc: PlanComparison | null; raw: boolean }) {
  const plan = usePlan(pc?.plan_id);
  if (!pc) {
    return (
      <section aria-label="Plan and forecasts compared with actual" className="wide">
        <h3>Plan, forecasts and actual</h3>
        <p>The saved plan comparison is not available for this run.</p>
      </section>
    );
  }
  const forecasts = plan.data?.forecasts ?? [];
  const predicted = (method: string, outcome: string): number | undefined => {
    const f = forecasts.find((x) => x.method === method);
    if (!f || f.status !== "available") return undefined;
    const v = f.values.find((x) => x.outcome === outcome);
    const n = raw ? v?.raw_value : v?.adjusted_value;
    return n ?? undefined;
  };
  const row = (outcome: string): CompareRow => ({
    measure: OUTCOME_LABELS[outcome] ?? outcome,
    plan: pc.target_values[outcome],
    baseline: predicted("baseline", outcome),
    neural: predicted("neural", outcome),
    actual: actualOf(pc, outcome),
  });
  const countRows = [row(COUNT_OUTCOME)];
  const minuteRows = MINUTE_OUTCOMES.map(row);
  const basisText = raw ? "raw predictions, before bounds" : "bounded predictions";
  const unavailable = (["baseline", "neural"] as const).filter(
    (m) => !forecasts.some((f) => f.method === m && f.status === "available"),
  );
  // Only a loaded plan can say a forecast is unavailable; while it loads, keep every series.
  const omit = plan.data ? unavailable : [];
  return (
    <section aria-label="Plan and forecasts compared with actual" className="wide">
      <h3>Plan, forecasts and actual</h3>
      <p>
        Forecast columns show {basisText}. Forecast values are estimates. Plan values are the targets
        saved before the run started.
      </p>
      {unavailable.length > 0 && (
        <p role="status">
          Unavailable forecast: {unavailable.map((m) => (m === "neural" ? "Neural forecast" : "Baseline forecast")).join(", ")}.
        </p>
      )}
      <ScrollTable><table className="results-comparison-table">
        <caption>Plan, baseline forecast, neural forecast and actual values</caption>
        <thead>
          <tr>
            <th scope="col">Measure</th>
            <th scope="col">Plan</th>
            <th scope="col">Baseline forecast (estimate)</th>
            <th scope="col">Neural forecast (estimate)</th>
            <th scope="col">Actual</th>
            <th scope="col">Variance (actual compared with plan)</th>
          </tr>
        </thead>
        <tbody>
          {ALL_OUTCOMES.map((k) => {
            const digits = k === COUNT_OUTCOME ? 0 : 1;
            const r = row(k);
            return (
              <tr key={k}>
                <th scope="row">{r.measure}</th>
                <td>{fmt(r.plan, digits)}</td>
                <td>{fmt(r.baseline, digits)}</td>
                <td>{fmt(r.neural, digits)}</td>
                <td>{fmt(r.actual, digits)}</td>
                <td>
                  <VarianceCell
                    value={pc.variance?.[k]}
                    unit={k === COUNT_OUTCOME ? "packages" : "minutes"}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table></ScrollTable>
      <ChartWithTable
        title="Affected packages: plan, forecasts and actual"
        data={countRows}
        xKey="measure"
        chart="bar"
        omitSeries={omit}
        series={[
          { key: "plan", label: "Plan", unit: "affected packages" },
          { key: "baseline", label: "Baseline forecast", unit: "affected packages" },
          { key: "neural", label: "Neural forecast", unit: "affected packages" },
          { key: "actual", label: "Actual", unit: "affected packages" },
        ]}
      />
      <ChartWithTable
        title="Effort, delays and completion: plan, forecasts and actual (minutes)"
        data={minuteRows}
        xKey="measure"
        chart="bar"
        omitSeries={omit}
        series={[
          { key: "plan", label: "Plan", unit: "minutes" },
          { key: "baseline", label: "Baseline forecast", unit: "minutes" },
          { key: "neural", label: "Neural forecast", unit: "minutes" },
          { key: "actual", label: "Actual", unit: "minutes" },
        ]}
      />
    </section>
  );
}

/** Compact summary cards; every value is a Backend field, only formatted here. */
function KeyFigures({ s, packageCount }: { s: RunResultSummary; packageCount: number | undefined }) {
  const m = s.metrics;
  const overtime = fractionToNumber(m.elapsed_overtime_hours);
  return (
    <section aria-label="Run figures" className="wide">
      <h3>Run figures</h3>
      <dl className="summary-cards">
        <div className="summary-card">
          <dt>Completion time</dt>
          <dd data-testid="card-completion">{formatMinutes(s.finish_min)} min</dd>
          <dd className="card-note">{formatDuration(s.t_finish_ticks)} after start</dd>
        </div>
        <div className="summary-card">
          <dt>Accepted packages by shift end</dt>
          <dd data-testid="card-accepted">{s.accepted_at_shift_end}</dd>
          <dd className="card-note">{packageCount !== undefined ? `of ${packageCount} packages` : "packages"}</dd>
        </div>
        <div className="summary-card">
          <dt>Affected packages</dt>
          <dd data-testid="card-affected">{s.defect_count}</dd>
          <dd className="card-note">needing correction</dd>
        </div>
        <div className="summary-card">
          <dt>Correction effort</dt>
          <dd data-testid="card-effort">{formatMinutes(s.correction_effort_min)} min</dd>
          <dd className="card-note">{formatHoursFraction(m.correction_effort_hours)}</dd>
        </div>
        <div className="summary-card" data-state={overtime > 0 ? "warn" : "ok"}>
          <dt>Overtime</dt>
          <dd data-testid="card-overtime">{overtime > 0 ? `${overtime.toFixed(2)} hours` : "None"}</dd>
          <dd className="card-note">
            {overtime > 0
              ? `Employee overtime: ${formatHoursFraction(m.employee_overtime_hours)}`
              : "Finished within the shift"}
          </dd>
        </div>
      </dl>
      <details className="details">
        <summary>All run figures</summary>
        <dl className="figure-list">
          <dt>Finish time (minutes from start until the last package is accepted)</dt>
          <dd>{formatMinutes(s.finish_min)}</dd>
          <dt>Correction effort (minutes of correction work)</dt>
          <dd>{formatMinutes(s.correction_effort_min)}</dd>
          <dt>Full-stop delay (minutes the Line was stopped)</dt>
          <dd>{formatMinutes(s.full_stop_min)}</dd>
          <dt>Slowdown loss (minutes lost to reduced Line speed)</dt>
          <dd>{formatMinutes(s.slowdown_loss_min)}</dd>
          <dt>Affected packages (packages needing correction)</dt>
          <dd>{s.defect_count}</dd>
          <dt>Interruptions (count)</dt>
          <dd>{s.interruption_count}</dd>
          <dt>Correction queue peak (packages)</dt>
          <dd>{s.queue_peak}</dd>
          <dt>Accepted packages at shift end (packages)</dt>
          <dd>{s.accepted_at_shift_end}</dd>
        </dl>
      </details>
    </section>
  );
}

interface LaborRow {
  measure: string;
  actual: number;
}

function LaborSection({ s }: { s: RunResultSummary }) {
  const m = s.metrics;
  const rows: LaborRow[] = [
    { measure: "Correction effort", actual: fractionToNumber(m.correction_effort_hours) },
    { measure: "Line labor", actual: fractionToNumber(m.line_labor_hours) },
    { measure: "Correction labor", actual: fractionToNumber(m.correction_labor_hours) },
    { measure: "Correction idle time", actual: fractionToNumber(m.idle_hours) },
    { measure: "Employee overtime", actual: fractionToNumber(m.employee_overtime_hours) },
  ];
  return (
    <section aria-label="Labor and efficiency">
      <h3>Labor and efficiency</h3>
      <p>
        Labor figures are {LABOR_LABEL}. They are not measured or payroll hours. The plan and forecasts
        do not include labor, so only actual values are shown.
      </p>
      <dl>
        <dt>Correction effort (correction work time, in {LABOR_LABEL})</dt>
        <dd>{formatHoursFraction(m.correction_effort_hours)}</dd>
        <dt>Line labor (line operators assigned from the start until the Line finishes)</dt>
        <dd>{formatHoursFraction(m.line_labor_hours)}</dd>
        <dt>Correction labor (correction workers assigned from the start until completion)</dt>
        <dd>{formatHoursFraction(m.correction_labor_hours)}</dd>
        <dt>Correction idle time (assigned correction time without correction work)</dt>
        <dd>{formatHoursFraction(m.idle_hours)}</dd>
        <dt>Elapsed overtime (hours past shift end until completion)</dt>
        <dd>{fractionToNumber(m.elapsed_overtime_hours).toFixed(2)} hours</dd>
        <dt>Employee overtime (employees times hours past shift end)</dt>
        <dd>{formatHoursFraction(m.employee_overtime_hours)}</dd>
        <dt>Throughput (accepted packages at shift end per hour of the shift)</dt>
        <dd>{fractionToNumber(m.throughput_per_hour.value).toFixed(1)} packages per hour</dd>
        <dt>Line availability (share of Line time not fully stopped)</dt>
        <dd>{formatPercent(m.line_availability.value)}</dd>
        <dt>Line schedule efficiency (ideal line time divided by actual line time)</dt>
        <dd>{formatPercent(m.schedule_efficiency.value)}</dd>
        <dt>Correction utilization (correction work divided by assigned correction time)</dt>
        <dd>
          {m.empty_schedule
            ? `0% (${m.utilization_label ?? "no corrections scheduled"})`
            : formatPercent(m.correction_utilization.value)}
        </dd>
      </dl>
      <ChartWithTable
        title="Labor (modeled assigned employee-hours)"
        data={rows}
        xKey="measure"
        chart="bar"
        series={[{ key: "actual", label: "Actual", unit: LABOR_LABEL }]}
      />
    </section>
  );
}

interface CategoryRow {
  category: string;
  count: number;
}

function CategorySection({ s }: { s: RunResultSummary }) {
  const config = useConfig();
  const names = config.data?.error_categories ?? {};
  const rows: CategoryRow[] = Object.keys(s.category_totals)
    .sort((a, b) => Number(a) - Number(b))
    .map((k) => ({ category: names[k] ?? `Category ${k}`, count: s.category_totals[k] ?? 0 }));
  return (
    <section aria-label="Category distribution">
      <h3>Category distribution</h3>
      <ChartWithTable
        title="Affected packages by category"
        data={rows}
        xKey="category"
        chart="bar"
        series={[{ key: "count", label: "Affected packages", unit: "affected packages" }]}
      />
    </section>
  );
}

interface StaffingRow {
  option: string;
  finish: number;
}

function StaffingSection({ runId, s }: { runId: string; s: RunResultSummary }) {
  const staffing = useStaffing(runId);
  const data: StaffingResponse | undefined = staffing.data;
  if (staffing.isError) {
    return (
      <section aria-label="Staffing">
        <h3>Overtime versus additional staffing</h3>
        <p role="alert">
          {isApiError(staffing.error, "RUN_NOT_COMPLETED")
            ? "The staffing comparison is available once the run has completed."
            : "The staffing comparison could not be loaded."}
        </p>
      </section>
    );
  }
  if (!data) return <p>Loading staffing comparison…</p>;
  const rows: StaffingRow[] = [{ option: "Actual run", finish: fractionToNumber(s.finish_min) }];
  if (data.constraint_kind === null && data.analysis.t_finish !== null) {
    rows.push({
      option: `Minimum staffing (${data.min_workers ?? "?"} correction workers)`,
      finish: ticksToMinutes(data.analysis.t_finish),
    });
  }
  return (
    <>
      <StaffingCard staffing={data} />
      <ChartWithTable
        title="Completion time: actual run and minimum staffing (minutes)"
        data={rows}
        xKey="option"
        chart="bar"
        series={[{ key: "finish", label: "Completion time", unit: "minutes" }]}
      />
    </>
  );
}

function EvaluationSection({ basis }: { basis: EvaluationBasis }) {
  const ev = useEvaluation(basis);
  const data: EvaluationResponse | undefined = ev.data;
  const heading = basis === "raw" ? "Raw predictions (before bounds)" : "Bounded predictions (primary evaluation)";
  return (
    <section aria-label="Forecast evaluation" className="wide">
      <h3>Forecast evaluation: {heading}</h3>
      {ev.isError && <p role="alert">The evaluation could not be loaded.</p>}
      {!data && !ev.isError && <p>Loading evaluation…</p>}
      {data && (
        <>
          <p>{data.label}</p>
          <EvaluationEligibility scored={data.n_scored} />
          {(data.small_sample || data.experimental) && (
            <p role="note">
              {data.small_sample ? "Small sample: treat the comparison with caution." : ""}
              {data.small_sample && data.experimental ? " " : ""}
              {data.experimental ? "Experimental: the neural evaluation is not yet proven." : ""}
            </p>
          )}
          <details className="details">
          <summary>Forecast errors per outcome</summary>
          <ScrollTable><table>
            <caption>Forecast errors per outcome ({heading})</caption>
            <thead>
              <tr>
                <th scope="col">Outcome</th>
                <th scope="col">Neural mean absolute error</th>
                <th scope="col">Baseline mean absolute error</th>
                <th scope="col">Lower error</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(data.outcomes).map(([k, o]) => (
                <tr key={k}>
                  <th scope="row">{OUTCOME_LABELS[k] ?? k}</th>
                  <td>{fmt(o.methods.neural.mae, 2)}</td>
                  <td>{fmt(o.methods.baseline.mae, 2)}</td>
                  <td>{o.better_method ?? "not enough scored runs"}</td>
                </tr>
              ))}
            </tbody>
          </table></ScrollTable>
          </details>
        </>
      )}
    </section>
  );
}

function ReplaySection({ runId }: { runId: string }) {
  const replay = useReplay(runId);
  const r = replay.data;
  return (
    <section aria-label="Replay">
      <h3>Replay</h3>
      <p>
        A replay rebuilds the run from stored data and compares it with the saved results. Replays are{" "}
        {NOT_PRODUCTION_TEXT}.
      </p>
      <button type="button" onClick={() => replay.mutate()} disabled={replay.isPending}>
        {replay.isPending ? "Replaying…" : "Replay from stored data"}
      </button>
      {replay.isError && <p role="alert">The replay could not be run.</p>}
      {r && (
        <div role="status">
          <p>Replay label: {r.label}</p>
          <p>
            {r.matches_original
              ? "The replay matches the original run."
              : `The replay differs from the original run${
                  r.summary_differences.length > 0 ? ` (${r.summary_differences.join(", ")})` : ""
                }.`}
          </p>
          <p>Events compared: {r.event_count}.</p>
        </div>
      )}
    </section>
  );
}

// ---- Views -------------------------------------------------------------------------------

function RunResults({ runId }: { runId: string }) {
  const summary = useSummary(runId);
  const config = useConfig();
  const [raw, setRaw] = useState(false);
  const s = summary.data;
  const pc = s?.plan_comparison ?? null;
  const plan = usePlan(pc?.plan_id);

  if (summary.isError) {
    return (
      <p role="alert">
        {isApiError(summary.error, "RUN_NOT_COMPLETED")
          ? "This run has not completed, so it has no results yet. Run state: not completed."
          : "The results could not be loaded."}
      </p>
    );
  }
  if (!s) return <p>Loading results…</p>;

  const neural = plan.data?.forecasts.find((f) => f.method === "neural") ?? null;
  return (
    <>
      <header className="results-run-header" aria-label="Run details">
        <p className="results-run-id">Run {s.run_id}.</p>
        <span className="results-run-badge">Completed</span>
        <p className="results-labor-note">Labor figures are {s.labor_label}.</p>
      </header>
      {/* DDR-6: the run figures come first; the detail sections follow in a responsive grid. */}
      <KeyFigures s={s} packageCount={config.data?.scenario.package_count} />
      <label className="results-prediction-toggle">
        <input type="checkbox" checked={raw} onChange={(e) => setRaw(e.target.checked)} /> Show raw predictions
        (before bounds)
      </label>
      <div className="view-grid">
        <ComparisonSection pc={pc} raw={raw} />
        <LaborSection s={s} />
        <CategorySection s={s} />
        <StaffingSection runId={runId} s={s} />
        <EvaluationSection basis={raw ? "raw" : "bounded"} />
        <ReplaySection runId={runId} />
        {config.data && (
          <section aria-label="Methodology and assumptions" className="wide">
            <details className="details">
              <summary>Methodology and assumptions</summary>
              <MethodologyPanel forecast={neural} config={config.data} />
            </details>
          </section>
        )}
      </div>
    </>
  );
}

export function ResultsView() {
  const { runId: routeRunId } = useParams<{ runId?: string }>();
  const completed = useRuns("completed");
  const latest = latestCompleted(completed.data?.runs);
  const runId = routeRunId ?? latest?.run_id ?? null;

  return (
    <section className="results-view" aria-labelledby="results-title" style={{ gridColumn: "1 / -1" }}>
      <h2 id="results-title" className="view-title">
        Results
      </h2>
      {runId ? (
        <RunResults key={runId} runId={runId} />
      ) : completed.isLoading ? (
        <p>Loading runs…</p>
      ) : (
        <p>{EMPTY_RESULTS_MESSAGE}</p>
      )}
    </section>
  );
}

export default ResultsView;
