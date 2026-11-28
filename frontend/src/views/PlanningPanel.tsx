// Planning panel of the Warehouse page (Requirements 10.1-10.3, 10.16, 12.2, 12.5, 13.8, 13.11, 16.4, 16.9,
// 16.11-16.13, 28.1, 28.3, 32.5, 32.6, 32.9; DDR-19). This is the one planning implementation: WarehouseView
// renders it. Every number shown comes from the Backend; nothing operational is computed here.
// PD-1 (two Line_Operators, one Correction_Worker) is shown from /api/config, not assumed.
import { useState } from "react";
import { api, isApiError } from "../api/client";
import {
  activeRunIdOf,
  useActiveRun,
  useChangePlan,
  useConfig,
  useCreatePlan,
  useEvaluation,
  useHistory,
  usePlan,
  useRefreshPlan,
  useRuns,
  useStartRun,
} from "../api/hooks";
import type { Basis, ConfigResponse, Forecast, ForecastValue, Plan, PlaybackSpeed } from "../api/types";
import { DEMO_SPEED, SPEEDS, speedLabel } from "../components/PlaybackControls";
import { ChartWithTable } from "../components/ChartWithTable";
import { MethodologyPanel } from "../components/MethodologyPanel";
import { ScrollTable } from "../components/ScrollTable";
import { StalenessBanner, startDisabledReason } from "../components/StalenessBanner";
import { usePlanner } from "../state/plannerContext";
import { LABOR_LABEL, TICKS_PER_HOUR, formatDuration, ticksToMinutes } from "../units";
import {
  OUTCOMES,
  OUTCOME_LABELS,
  availabilityFromHistory,
  noHistoryText,
  requirementText,
  shortStatus,
  targetOriginText,
  type BasisAvailability,
  type ForecastBasis,
} from "./planningLabels";
import { TargetEditor } from "./TargetEditor";

export const GENERATED_RUN_LABEL = "simulation run (generated)";

const METHOD_LABELS: Record<string, string> = { neural: "Neural forecast", baseline: "Baseline forecast" };

const FROZEN_MESSAGE =
  "This plan has already started, so its targets can no longer be changed. The saved plan was reloaded.";

function fmt(n: number | null | undefined, digits = 1): string {
  return n === null || n === undefined ? "—" : n.toFixed(digits);
}

function reasonText(reason: string | null): string {
  // No fixed run count is stated: Neural also needs a successful model fit.
  if (reason === "insufficient_history") return "not enough comparable history";
  return reason ?? "no reason was given";
}

function errorText(e: unknown): string {
  if (isApiError(e, "PLAN_FROZEN")) return FROZEN_MESSAGE;
  if (isApiError(e, "STALE_FORECAST")) return "The forecast is out of date. Refresh the forecast, then start.";
  const active = activeRunIdOf(e);
  if (isApiError(e, "ACTIVE_RUN_EXISTS")) {
    return active ? `A run is already active (${active}).` : "A run is already active.";
  }
  if (isApiError(e, "BASIS_UNAVAILABLE")) return `That forecast is unavailable: ${e.message}`;
  return e instanceof Error ? e.message : "The request failed.";
}

// ---- Forecast cards ------------------------------------------------------------

function ForecastCard({
  forecast,
  config,
  smallSample,
  experimental,
  scored,
}: {
  forecast: Forecast;
  config: ConfigResponse | undefined;
  smallSample: boolean;
  experimental: boolean;
  scored: number | null;
}) {
  const title = METHOD_LABELS[forecast.method] ?? forecast.method;
  const isNeural = forecast.method === "neural";
  const byOutcome = new Map<string, ForecastValue>(forecast.values.map((v) => [v.outcome, v]));
  return (
    <section className="forecast-card" aria-label={title}>
      <h3>{title}</h3>
      {forecast.status !== "available" ? (
        <p role="status">
          <strong>Unavailable:</strong> {reasonText(forecast.unavailable_reason)}.
        </p>
      ) : (
        <ScrollTable><table>
          <caption>{title} values</caption>
          <thead>
            <tr>
              <th scope="col">Measure</th>
              <th scope="col">Forecast</th>
            </tr>
          </thead>
          <tbody>
            {OUTCOMES.map((k) => {
              const v = byOutcome.get(k);
              return (
                <tr key={k}>
                  <th scope="row">{OUTCOME_LABELS[k]}</th>
                  <td>{fmt(v?.adjusted_value ?? null)}</td>
                </tr>
              );
            })}
          </tbody>
        </table></ScrollTable>
      )}
      {isNeural && smallSample && (
        <p role="note">
          Small sample: only {scored ?? "a few"} completed runs have been scored, so treat this forecast
          with caution.
        </p>
      )}
      {isNeural && experimental && <p role="note">Experimental: the neural evaluation is not yet proven.</p>}
      <details className="details">
        <summary>Model details</summary>
        {forecast.training_example_count !== null && <p>Training examples: {forecast.training_example_count}</p>}
        {forecast.fallback_identity && <p>Fallback used: {forecast.fallback_identity}</p>}
        {forecast.warnings.length > 0 && (
          <ul aria-label={`${title} warnings`}>
            {forecast.warnings.map((w, i) => (
              <li key={i}>Warning: {String(w)}</li>
            ))}
          </ul>
        )}
        {forecast.status === "available" && forecast.categories.length > 0 && (
          <ScrollTable>
            <table>
              <caption>{title} expected affected packages by category</caption>
              <thead>
                <tr>
                  <th scope="col">Category</th>
                  <th scope="col">Expected affected packages</th>
                </tr>
              </thead>
              <tbody>
                {forecast.categories.map((c) => (
                  <tr key={c.category}>
                    <th scope="row">{config?.error_categories[String(c.category)] ?? `Category ${c.category}`}</th>
                    <td>{fmt(c.expected_count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollTable>
        )}
      </details>
    </section>
  );
}

interface ComparisonRow {
  measure: string;
  plan: number | undefined;
  baseline: number | undefined;
  neural: number | undefined;
}

function comparisonRows(plan: Plan): ComparisonRow[] {
  const value = (method: string, k: string): number | undefined => {
    const f = plan.forecasts.find((x) => x.method === method);
    if (!f || f.status !== "available") return undefined;
    return f.values.find((v) => v.outcome === k)?.adjusted_value ?? undefined;
  };
  return OUTCOMES.filter((k) => k !== "defect_count").map((k) => ({
    measure: OUTCOME_LABELS[k] ?? k,
    plan: plan.target_values[k],
    baseline: value("baseline", k),
    neural: value("neural", k),
  }));
}

// ---- View --------------------------------------------------------------------------

export interface PlanningPanelProps {
  /** Show this saved plan (for a started Run) instead of the newest planned one. */
  planId?: string;
  /** Summary only: the saved plan and its forecasts, without creating, starting, or the reference details. */
  summary?: boolean;
  /** Called after "Start shift" succeeded for this Run. */
  onStarted?: (runId: string) => void;
}

export function PlanningPanel({ planId: planIdProp, summary = false, onStarted }: PlanningPanelProps = {}) {
  const planner = usePlanner();
  const config = useConfig();
  const activeRun = useActiveRun();
  const planned = useRuns("planned");
  const [chosenPlanId, setChosenPlanId] = useState<string | null>(null);
  const [windowSel, setWindowSel] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // Requirement 30.4: a Run started here plays at the Demo speed unless the Planner picks another speed.
  // The selection is kept by the planner context (DDR-19 item 2).
  const startSpeed = planner.speed;
  const setStartSpeed = planner.setSpeed;
  const [settingSpeed, setSettingSpeed] = useState(false);

  const plannedRuns = (planned.data?.runs ?? []).filter((r) => r.state === "planned");
  const latestPlanned = plannedRuns.length ? plannedRuns[plannedRuns.length - 1] : undefined;
  const planId = planIdProp ?? chosenPlanId ?? latestPlanned?.plan_id ?? null;
  const planQuery = usePlan(planId);
  const plan = planQuery.data;
  const cfg = config.data;

  const win = windowSel ?? plan?.window_length ?? cfg?.history_window.min;
  const history = useHistory(win);
  const evaluation = useEvaluation();

  const createPlan = useCreatePlan();
  const changePlan = useChangePlan(planId ?? "");
  const refreshPlan = useRefreshPlan(planId ?? "");
  const startRun = useStartRun(planId ?? undefined);

  const active = activeRun.data ?? null;
  const editable = !!plan && plan.run_state === "planned" && !plan.frozen;
  const disabledReason = !plan
    ? "Create a plan before starting."
    : plan.frozen || plan.run_state !== "planned"
      ? "This plan has already started."
      : startDisabledReason(plan.stale, active !== null);
  const startBlocked = disabledReason !== null || startRun.isPending || settingSpeed;

  function adopt(p: Plan) {
    setChosenPlanId(p.plan_id);
    setWindowSel(null);
    setNotice(null);
  }

  function onCreate(basis: Basis, values: Record<string, number> | null) {
    setNotice(null);
    createPlan.mutate(
      { window_length: win ?? 5, basis, target_values: values },
      {
        onSuccess: (p) => {
          planner.setDraft(null);
          adopt(p);
        },
        onError: (e) => setNotice(errorText(e)),
      },
    );
  }

  function onSave(basis: Basis, values: Record<string, number> | null) {
    setNotice(null);
    changePlan.mutate(values ? { basis, target_values: values } : { basis }, {
      onSuccess: () => setNotice("Targets saved."),
      onError: (e) => setNotice(errorText(e)),
    });
  }

  async function onStart() {
    if (startBlocked || !plan?.run_id) return;
    const runId = plan.run_id;
    setNotice(null);
    // Speed is presentation only; it is stored on the planned Run before start (DDR-17 item 3).
    setSettingSpeed(true);
    try {
      await api.setPlayback(runId, { speed: startSpeed });
    } catch (e) {
      setNotice(errorText(e));
      return;
    } finally {
      setSettingSpeed(false);
    }
    startRun.mutate(runId, {
      onSuccess: () => onStarted?.(runId),
      onError: (e) => setNotice(errorText(e)),
    });
  }

  function onNewWindow() {
    if (!plan || win === undefined) return;
    setNotice(null);
    createPlan.mutate(
      {
        window_length: win,
        basis: plan.basis,
        target_values: plan.basis === "entered" ? plan.target_values : null,
      },
      { onSuccess: adopt, onError: (e) => setNotice(errorText(e)) },
    );
  }

  const minW = cfg?.history_window.min ?? 5;
  const maxW = cfg?.history_window.max ?? 20;
  const windows: number[] = [];
  for (let w = minW; w <= maxW; w++) windows.push(w);
  const windowLocked = !!plan && !editable;

  const req = cfg?.forecast_requirements;
  // Saved plan: a basis is available exactly when its stored forecast is available.
  const availability: Partial<Record<ForecastBasis, BasisAvailability>> = {};
  for (const f of plan?.forecasts ?? []) {
    if (f.method === "neural" || f.method === "baseline") {
      const reason =
        f.status === "available" ? "" : ` Unavailable for this plan: ${reasonText(f.unavailable_reason)}.`;
      availability[f.method] = {
        available: f.status === "available",
        status: shortStatus(f.method, f.status === "available", req),
        requirement: requirementText(f.method, req) + reason,
        comparableRuns: plan?.eligible_count,
        minimumRuns: f.method === "neural" ? req?.neural_min_runs : req?.baseline_min_runs,
        savedForecast: true,
        unavailableReason: f.status === "available" ? null : reasonText(f.unavailable_reason),
      };
    }
  }
  // No plan yet: availability from the comparable-run count, before any request is sent.
  const usedNow = history.data?.used_count;
  const createAvailability = usedNow === undefined ? null : availabilityFromHistory(usedNow, req);
  const createBasis: Basis = createAvailability?.baseline.available ? "baseline" : "entered";
  const noHistory = usedNow === 0;
  const neural = plan?.forecasts.find((f) => f.method === "neural") ?? null;
  const ev = evaluation.data;

  // A saved draft is restored only while its basis can still be chosen.
  const savedDraft =
    planner.draft && (planner.draft.basis === "entered" || createAvailability?.[planner.draft.basis]?.available)
      ? planner.draft
      : null;

  // User sequence: 1 choose targets, 2 review the plan, 3 start. Reference material sits in details below.
  return (
    <section className="planning-view" aria-label="Plan a shift">
      {!summary && (
        <>
          <header className="planning-heading">
            <div>
              <p className="planning-eyebrow">Shift setup</p>
              <h3>Plan your next shift</h3>
              <p className="muted">Choose benchmarks, review the saved plan, then start.</p>
            </div>
            {cfg && <p className="scenario-summary" data-testid="scenario-summary">
              {cfg.scenario.package_count.toLocaleString("en-US")} packages · {cfg.scenario.line_operators} line
              operators + {cfg.scenario.correction_workers} correction worker · {cfg.scenario.shift_ticks / TICKS_PER_HOUR}-hour shift
            </p>}
          </header>
          <ol className="planning-steps" aria-label="Planning steps">
            {["Choose targets", "Review & save", "Start shift"].map((label, i) => {
              const current = !plan ? 0 : notice === "Targets saved." || settingSpeed || startRun.isPending ? 2 : 1;
              return <li key={label} data-state={i < current ? "done" : i === current ? "current" : "next"} aria-current={i === current ? "step" : undefined}>
                <span className="planning-step-number" aria-hidden="true">{i + 1}</span>
                <span>{label}<small>{["Entered targets or a forecast", "Check the five benchmarks", "Lock the plan and watch"][i]}</small></span>
              </li>;
            })}
          </ol>
        </>
      )}

      {notice && (
        <p role="status" className="planning-notice">
          {notice}
        </p>
      )}

      {plan && (
        <StalenessBanner
          stale={plan.stale && editable}
          refreshing={refreshPlan.isPending}
          onRefresh={() =>
            refreshPlan.mutate(undefined, {
              onSuccess: adopt,
              onError: (e) => setNotice(errorText(e)),
            })
          }
        />
      )}

      {planQuery.isError && !plan ? (
        <p role="alert">The saved plan could not be loaded. {errorText(planQuery.error)}</p>
      ) : !plan ? (
        <section aria-label="New plan" className="panel step-panel">
          <h3>Step 1 of 3: Choose targets</h3>
          {planned.isLoading || createAvailability === null ? (
            <p>Loading comparable runs...</p>
          ) : (
            <>
              {noHistory ? (
                <p role="note">{noHistoryText(req)}</p>
              ) : (
                <p className="planning-lead">Choose how to set the five targets for this shift.</p>
              )}

              <TargetEditor
                key={`create:${createBasis}`}
                mode="create"
                basis={createBasis}
                values={null}
                readOnly={false}
                availability={createAvailability}
                busy={createPlan.isPending}
                onSubmit={onCreate}
                initialDraft={savedDraft}
                onDraftChange={planner.setDraft}
              />
            </>
          )}
        </section>
      ) : (
        <>
          <section aria-label="Saved plan" className="panel step-panel">
            <h3>Step 2 of 3: Review the plan</h3>
            <p>
              {plan.frozen ? "Frozen: the run has started." : "Open for edits: the run has not started."} Run
              status: {plan.run_state ?? "none"}.
            </p>
            <p>
              Targets:{" "}
              {targetOriginText(
                plan.frozen ? plan.initial_basis : plan.basis,
                plan.frozen ? plan.initial_target_origin : plan.target_origin,
              )}
              .
            </p>
            <TargetEditor
              key={`${plan.plan_id}:${plan.frozen}:${JSON.stringify(plan.frozen ? plan.initial_target_values : plan.target_values)}:${plan.basis}`}
              mode="edit"
              basis={plan.frozen ? plan.initial_basis : plan.basis}
              values={plan.frozen ? plan.initial_target_values : plan.target_values}
              readOnly={!editable}
              availability={availability}
              busy={changePlan.isPending}
              onSubmit={onSave}
            />
            <details className="details">
              <summary>Plan details</summary>
              <p>
                Saved {plan.created_at}. Window {plan.window_length}, {plan.eligible_count} comparable runs used,{" "}
                {plan.changes.length} change{plan.changes.length === 1 ? "" : "s"} recorded.
              </p>
            </details>
          </section>


          {!summary && (
          <section aria-label="Start" className="start-panel">
            <h3>Step 3 of 3: Start</h3>
            {active && (
              <p role="status">
                Active run status: {active.state}. Finish it on the Warehouse page first.
              </p>
            )}
            <div className="action-row">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void onStart()}
                disabled={startBlocked}
                aria-disabled={startBlocked}
                aria-describedby="start-reason start-speed-note"
              >
                {startRun.isPending || settingSpeed ? "Starting..." : "Start shift"}
              </button>
              <label className="toolbar-field">
                <span>Start speed</span>
                <select
                  aria-label="Start speed"
                  value={String(startSpeed)}
                  disabled={startBlocked}
                  onChange={(e) => setStartSpeed(Number(e.target.value) as PlaybackSpeed)}
                >
                  {SPEEDS.map((s) => (
                    <option key={s} value={String(s)}>
                      {speedLabel(s)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <p id="start-speed-note" className="muted">
              Selected speed: {speedLabel(startSpeed)}, {startSpeed} simulated seconds per second. It can be changed
              during the shift and does not change any result.
            </p>
            <p id="start-reason">{disabledReason ?? "Ready to start. The saved plan will be locked."}</p>
          </section>
          )}

          <section aria-label="Forecasts" className="panel planning-forecasts">
            <h3>Forecasts</h3>
            <div className="forecast-grid">
              {plan.forecasts.map((f) => (
                <ForecastCard
                  key={f.id}
                  forecast={f}
                  config={cfg}
                  smallSample={ev?.small_sample === true}
                  experimental={ev?.experimental === true}
                  scored={ev?.n_scored ?? null}
                />
              ))}
            </div>
            <details className="details">
              <summary>Comparison chart and methodology</summary>
              <ChartWithTable
                title="Plan and forecasts (minutes)"
                omitSeries={plan.forecasts.filter((f) => f.status !== "available").map((f) => f.method)}
                data={comparisonRows(plan)}
                xKey="measure"
                chart="bar"
                series={[
                  { key: "plan", label: "Plan", unit: "min" },
                  { key: "baseline", label: "Baseline forecast", unit: "min" },
                  { key: "neural", label: "Neural forecast", unit: "min" },
                ]}
              />
              {cfg && <MethodologyPanel forecast={neural} config={cfg} />}
            </details>
          </section>
        </>
      )}

      {!summary && (
      <div className="view-grid planning-details">
        <section aria-label="History window">
          <details className="details">
            <summary>History window for forecasts</summary>
            <label>
              Comparable runs to use (most recent){" "}
              <select
                aria-label="History window"
                value={win ?? ""}
                disabled={windowLocked}
                aria-disabled={windowLocked}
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
              {history.data
                ? `Using ${history.data.used_count} of ${history.data.window_length} comparable runs`
                : "Loading history..."}
            </p>
            {history.data && history.data.runs.length > 0 && (
              <ScrollTable>
                <table>
                  <caption>Runs in this window (oldest first)</caption>
                  <thead>
                    <tr>
                      <th scope="col">Run</th>
                      <th scope="col">Source</th>
                      <th scope="col">Affected packages</th>
                      <th scope="col">Finish time (minutes)</th>
                      <th scope="col">Interruptions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.data.runs.map((r) => (
                      <tr key={r.run_id}>
                        <th scope="row">#{r.completion_seq}</th>
                        <td>{r.origin === "generated" ? GENERATED_RUN_LABEL : "interactive run"}</td>
                        <td>{r.defect_count}</td>
                        <td>{fmt(r.finish_min)}</td>
                        <td>{r.interruption_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ScrollTable>
            )}
            {plan && win !== undefined && win !== plan.window_length && editable && (
              <p>
                The saved plan uses a window of {plan.window_length}.{" "}
                <button type="button" onClick={onNewWindow} disabled={createPlan.isPending}>
                  Create forecast for window {win}
                </button>
              </p>
            )}
          </details>
        </section>

        <section aria-label="Fixed simulation settings">
          <details className="details">
            <summary>Fixed simulation settings</summary>
            <p>
              These are the approved operating defaults for this version (PD-1 to PD-6). They are fixed and
              cannot be changed on this page.
            </p>
            {cfg ? (
              <>
                <ul>
                  <li>{cfg.scenario.package_count} packages per shift</li>
                  <li>
                    {cfg.scenario.line_operators} line operators and {cfg.scenario.correction_workers} correction
                    worker (PD-1)
                  </li>
                  <li>Ideal line time: {ticksToMinutes(cfg.scenario.ideal_line_ticks)} minutes</li>
                  <li>
                    Eight-hour target: finish within {ticksToMinutes(cfg.scenario.shift_ticks)} minutes (
                    {formatDuration(cfg.scenario.shift_ticks)})
                  </li>
                  <li>Labor figures are {LABOR_LABEL}. They are not measured or payroll hours.</li>
                </ul>
                <p>How each run is simulated (fixed):</p>
                <ul>
                  {cfg.distributions_text.map((t, i) => (
                    <li key={i}>{t}</li>
                  ))}
                </ul>
              </>
            ) : (
              <p>Loading configuration...</p>
            )}
          </details>
        </section>
      </div>
      )}
    </section>
  );
}

export default PlanningPanel;
