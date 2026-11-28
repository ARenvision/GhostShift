// Planning labels, forecast requirements, and target provenance (first-run correction).
// Wording only: forecast availability and target provenance come from the Backend.
import type { Basis, ConfigResponse, TargetOrigin } from "../api/types";

export const OUTCOMES = [
  "defect_count",
  "correction_effort_min",
  "full_stop_min",
  "slowdown_loss_min",
  "finish_min",
] as const;

export const OUTCOME_LABELS: Record<string, string> = {
  defect_count: "Affected packages",
  correction_effort_min: "Correction effort (minutes)",
  full_stop_min: "Full-stop delay (minutes)",
  slowdown_loss_min: "Slowdown loss (minutes)",
  finish_min: "Finish time (minutes)",
};

export type ForecastBasis = Exclude<Basis, "entered">;

export const BASIS_LABELS: Record<Basis, string> = {
  neural: "Neural forecast",
  baseline: "Baseline forecast",
  entered: "Your targets",
};

/** Whether a forecast basis can be chosen, and what it needs. */
export interface BasisAvailability {
  available: boolean;
  /** Short status for the choice card, for example "Available". */
  status: string;
  /** Longer explanation, shown in an expandable section. */
  requirement: string;
  comparableRuns?: number;
  minimumRuns?: number;
  savedForecast?: boolean;
  unavailableReason?: string | null;
}

/** Short availability status. No count is promised for Neural: it also needs a successful model fit. */
export function shortStatus(method: ForecastBasis, available: boolean, req: Requirements): string {
  if (available) return "Available";
  const n = method === "baseline" ? req?.baseline_min_runs : undefined;
  return n === undefined ? "Not available yet" : `Needs ${n} completed run${n === 1 ? "" : "s"}`;
}

/** Display-only rounding of a number to one decimal; stored values are never changed. */
export function roundForDisplay(n: number): string {
  return String(Number(n.toFixed(1)));
}

type Requirements = ConfigResponse["forecast_requirements"];

function minRuns(method: ForecastBasis, req: Requirements): number | undefined {
  return method === "baseline" ? req?.baseline_min_runs : req?.neural_min_runs;
}

function runs(n: number): string {
  return `${n} completed comparable run${n === 1 ? "" : "s"}`;
}

/** Requirement text from the backend constants; generic when the backend does not state them. */
export function requirementText(method: ForecastBasis, req: Requirements): string {
  if (method === "neural") {
    const n = minRuns(method, req);
    const history = n === undefined ? "enough comparable history" : `at least ${runs(n)}`;
    return `Neural needs ${history} and a successful model fit. Sufficient history does not guarantee a successful Neural fit.`;
  }
  const n = minRuns(method, req);
  return n === undefined ? "Needs completed comparable runs." : `Needs at least ${runs(n)}.`;
}

/** Availability before a plan exists, from the comparable-run count the backend reports. */
export function availabilityFromHistory(
  used: number,
  req: Requirements,
): Record<ForecastBasis, BasisAvailability> {
  const one = (m: ForecastBasis): BasisAvailability => {
    const n = minRuns(m, req);
    // Without stated requirements nothing is disabled here; the backend still decides.
    const available = n === undefined ? true : used >= n;
    return {
      available,
      status: m === "neural" && available ? "Ready to check" : shortStatus(m, available, req),
      requirement: requirementText(m, req),
      comparableRuns: used,
      minimumRuns: n,
      savedForecast: false,
    };
  };
  return { baseline: one("baseline"), neural: one("neural") };
}


/** Display only: counts are supplied by history or the saved plan, never recomputed here. */
export function availabilityExplanation(method: ForecastBasis, a: BasisAvailability): string {
  const count = a.comparableRuns;
  const minimum = a.minimumRuns;
  if (count !== undefined && minimum !== undefined && count < minimum) {
    const remaining = minimum - count;
    return `${count} of ${minimum} completed comparable runs. Complete ${remaining} more to reach the history minimum.`;
  }
  if (method === "neural") {
    if (a.savedForecast) {
      return a.available
        ? "Available for this saved plan."
        : `Unavailable for this saved plan${a.unavailableReason ? `: ${a.unavailableReason}` : ""}.`;
    }
    return count === undefined
      ? "Availability is checked when the plan is created."
      : `${count} completed comparable runs. Creating the plan checks whether the model can fit.`;
  }
  return count === undefined ? "Availability comes from the saved forecast." : `${count} completed comparable runs available.`;
}

/** The first-run explanation shown when no comparable run exists yet. */
export function noHistoryText(req: Requirements): string {
  const b = req?.baseline_min_runs;
  const when =
    b !== undefined
      ? ` The Baseline forecast becomes available after ${runs(b)}. Neural needs enough comparable history and a successful model fit; it may stay unavailable.`
      : " Neural needs enough comparable history and a successful model fit; it may stay unavailable.";
  return (
    "No comparable runs are stored yet, so no forecast can be made. Targets must be supplied to start " +
    `the first simulation: enter all five below.${when}`
  );
}

/** Where stored targets came from (backend target_origin). Unknown provenance stays neutral. */
export function targetOriginText(basis: Basis, origin: TargetOrigin | undefined): string {
  if (basis !== "entered") return `Copied from the ${BASIS_LABELS[basis]}, a prediction from completed runs`;
  if (origin === "script_generated") {
    return (
      "Script-generated targets: nominal values set by scripts/generate_production_history.py " +
      "before any forecast was available, not a prediction"
    );
  }
  return "Stored targets";
}
