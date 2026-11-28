// Target editor for the Planning view (first-run correction). Entered targets are typed by the
// user; a forecast basis copies a prediction. Manual fields are never prefilled from a prediction,
// and no target value is invented here.
import { useState } from "react";
import type { Basis } from "../api/types";
import {
  BASIS_LABELS,
  availabilityExplanation,
  OUTCOMES,
  OUTCOME_LABELS,
  roundForDisplay,
  type BasisAvailability,
  type ForecastBasis,
} from "./planningLabels";

export interface TargetEditorProps {
  mode: "create" | "edit";
  basis: Basis;
  /** Stored targets of the saved plan (edit mode), or null. */
  values: Record<string, number> | null;
  readOnly: boolean;
  availability: Partial<Record<ForecastBasis, BasisAvailability>>;
  busy: boolean;
  onSubmit: (basis: Basis, values: Record<string, number> | null) => void;
  /** Create mode: a draft kept by the planner context, restored when the form is mounted again. */
  initialDraft?: { basis: Basis; values: Record<string, string> } | null;
  /** Called on every draft change so the planner context can keep it. */
  onDraftChange?: (draft: { basis: Basis; values: Record<string, string> }) => void;
}

const BASIS_DESCRIPTIONS: Record<Basis, string> = {
  entered: "Set your own benchmarks for the shift.",
  baseline: "Copy an estimate based on completed comparable runs.",
  neural: "Use an experimental model trained on your simulated history.",
};
const TARGET_HINTS: Record<string, string> = {
  defect_count: "Packages expected to need correction.",
  correction_effort_min: "Total time spent on correction work.",
  full_stop_min: "Time lost while the line is stopped.",
  slowdown_loss_min: "Time lost while the line runs slower.",
  finish_min: "When the last package is done. An 8-hour shift is 480 minutes.",
};

const BASIS_ORDER: readonly Basis[] = ["entered", "baseline", "neural"];

export function TargetEditor(props: TargetEditorProps) {
  const { mode, basis: basis0, values, readOnly, availability, busy, onSubmit, initialDraft, onDraftChange } = props;
  const [basis, setBasis] = useState<Basis>(initialDraft?.basis ?? basis0);
  // Stored values fill the manual fields only when they already are entered targets.
  const [draft, setDraft] = useState<Record<string, string>>(
    () =>
      initialDraft?.values ??
      Object.fromEntries(
        OUTCOMES.map((k) => [k, basis0 === "entered" && values && k in values ? String(values[k]) : ""]),
      ),
  );
  const [problem, setProblem] = useState<string | null>(null);
  const isForecast = basis !== "entered";
  // Copied prediction values are shown only for the basis the saved plan already uses.
  const showCopied = isForecast && mode === "edit" && basis === basis0 && values !== null;

  function submit() {
    if (basis !== "entered") {
      const a = availability[basis];
      if (a && !a.available) {
        setProblem(`The ${BASIS_LABELS[basis]} is unavailable. ${a.requirement}`);
        return;
      }
      setProblem(null);
      onSubmit(basis, null);
      return;
    }
    const parsed: Record<string, number> = {};
    const invalid: string[] = [];
    for (const k of OUTCOMES) {
      const raw = (draft[k] ?? "").trim();
      const n = Number(raw);
      if (raw === "" || !Number.isFinite(n) || n < 0) invalid.push(OUTCOME_LABELS[k] ?? k);
      else parsed[k] = n;
    }
    if (invalid.length > 0) {
      setProblem(`Enter a number of zero or more for every target. Missing or invalid: ${invalid.join(", ")}.`);
      return;
    }
    setProblem(null);
    onSubmit("entered", parsed);
  }

  // Read-only fields are rounded for display only. Editable fields keep exactly what was typed or stored.
  function shownValue(k: string): string {
    if (isForecast) {
      const v = values?.[k];
      return v === undefined ? "" : roundForDisplay(v);
    }
    const raw = draft[k] ?? "";
    if (readOnly && raw !== "" && Number.isFinite(Number(raw))) return roundForDisplay(Number(raw));
    return raw;
  }

  return (
    <form
      aria-label="Plan targets"
      className="target-editor"
      data-mode={mode}
      // The component validates and explains every field itself; native min checks would block submit silently.
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (!readOnly) submit();
      }}
    >
      <fieldset className="basis-fieldset">
        <legend>Target basis</legend>
        <div className="basis-cards">
          {BASIS_ORDER.map((b) => {
            const a = b === "entered" ? undefined : availability[b];
            const off = readOnly || (a !== undefined && !a.available);
            const hintId = `target-basis-${b}-requirement`;
            return (
              <div
                key={b}
                className={`basis-card basis-choice${basis === b ? " is-selected" : ""}${off ? " is-off" : ""}`}
              >
                <label>
                  <input
                    type="radio"
                    name="target-basis"
                    value={b}
                    checked={basis === b}
                    disabled={off}
                    aria-disabled={off}
                    aria-describedby={a ? hintId : undefined}
                    onChange={() => {
                      setBasis(b);
                      setProblem(null);
                      onDraftChange?.({ basis: b, values: draft });
                    }}
                  />
                  <span>
                    {b === "entered" ? "Use entered targets" : `Use ${BASIS_LABELS[b]}`}
                    <span className="basis-status" data-available={a ? String(a.available) : "true"}>
                      {a ? a.status : "Always available"}
                    </span>
                  </span>
                </label>
                <p className="basis-description">{BASIS_DESCRIPTIONS[b]}</p>
                {a && <p className="basis-progress">{availabilityExplanation(b as ForecastBasis, a)}</p>}
                {b === "neural" && <p className="basis-caution">Sufficient history does not guarantee a successful Neural fit.</p>}
                {a && (
                  <details className="basis-help">
                    <summary>{b === "neural" ? "How Neural works" : "About Baseline"}</summary>
                    {b === "neural" && <p>Neural learns patterns in earlier simulation runs to estimate affected packages, correction effort, delays, and finish time. Its estimates are experimental.</p>}
                    <p id={hintId} className="basis-requirement">
                      {a.requirement}
                    </p>
                    {b === "neural" && <p>Meeting the history minimum allows a training attempt. A saved plan can use Neural only if its forecast is available. Choosing a forecast copies targets; it does not change simulation outcomes.</p>}
                  </details>
                )}
              </div>
            );
          })}
        </div>
      </fieldset>
      {isForecast && !showCopied ? (
        <p role="note" className="target-copy-note">
          The targets will be copied from the {BASIS_LABELS[basis]}. They are a prediction from completed
          runs, not targets you entered.
        </p>
      ) : (
        <fieldset className="targets-fieldset">
          <legend>
            {isForecast
              ? `Targets copied from the ${BASIS_LABELS[basis]} (a prediction)`
              : readOnly
                ? "Stored targets"
                : "Your targets (all five are required)"}
          </legend>
          <div className="target-fields">
          {OUTCOMES.map((k) => (
            <label key={k} className="target-field">
              <span>{OUTCOME_LABELS[k]}</span>
              <input
                type="number"
                aria-label={OUTCOME_LABELS[k]}
                min={0}
                step="any"
                value={shownValue(k)}
                readOnly={readOnly || isForecast}
                aria-readonly={readOnly || isForecast}
                aria-required={!readOnly && !isForecast}
                onChange={(e) => {
                  // Read the value now: the deferred updater must not depend on the event target.
                  const next = e.target.value;
                  const merged = { ...draft, [k]: next };
                  setDraft(merged);
                  onDraftChange?.({ basis, values: merged });
                }}
              />
              <small>{TARGET_HINTS[k]}</small>
            </label>
          ))}
          </div>
        </fieldset>
      )}
      {problem && <p role="alert" className="target-error">{problem}</p>}
      <div className="target-submit-row">
      {readOnly ? (
        <p>These are the original targets. They are locked because the run has started.</p>
      ) : (
        <button
          type="submit"
          // Creating the plan is the one prominent action of step 1; saving edits is secondary to Start.
          className={mode === "create" ? "btn btn-primary" : "btn btn-save"}
          disabled={busy}
          aria-disabled={busy}
        >
          {mode === "create" ? "Create plan and forecasts" : "Save targets"}
        </button>
      )}
      {!readOnly && <p className="muted target-submit-hint">{mode === "create" ? "Save your choices to review the plan before starting." : "Save any changes before starting the shift."}</p>}
      </div>
    </form>
  );
}
