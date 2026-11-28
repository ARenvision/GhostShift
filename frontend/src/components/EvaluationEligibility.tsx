// Completed history versus runs eligible for forecast evaluation (Requirements 15.6, 15.7, 15.10).
// The rule is the Backend's (v_forecast_error): a completed Run is scored only when BOTH the Neural and
// the Baseline forecast were available and saved before it started. The Neural forecast needs at least
// neural_min_runs earlier comparable runs, so the first runs of any history are never scored. Both
// counts come from the Backend: completed Runs from /api/runs, scored Runs from /api/evaluation.
import { useConfig, useRuns } from "../api/hooks";

export function eligibilityText(completed: number | null, scored: number, neuralMinRuns: number): string {
  const history = completed === null ? "" : `Completed runs in history: ${completed}. `;
  const notEligible = completed === null ? "" : ` Not eligible: ${Math.max(0, completed - scored)}.`;
  return (
    `${history}Eligible for forecast evaluation: ${scored}.${notEligible} A completed run is eligible only ` +
    `when both the Neural and the Baseline forecast were available and saved before it started. The Neural ` +
    `forecast needs at least ${neuralMinRuns} earlier comparable runs, so the first ${neuralMinRuns} runs ` +
    `of a history are never eligible.`
  );
}

export function EvaluationEligibility({ scored }: { scored: number }) {
  const completed = useRuns("completed");
  const config = useConfig();
  const n = completed.data ? completed.data.runs.filter((r) => r.state === "completed").length : null;
  const min = config.data?.forecast_requirements?.neural_min_runs ?? config.data?.history_window.min ?? 5;
  return (
    <>
      <p data-testid="evaluation-eligibility">{eligibilityText(n, scored, min)}</p>
      {scored === 0 && (
        <p role="note">No completed run is eligible yet, so there are no forecast errors to compare.</p>
      )}
    </>
  );
}
