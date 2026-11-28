// Requirements 2.8, 14.11, 14.16, 26.7: methodology text. Shows backend-provided text
// and numbers only; no operational result is computed here.
import type { ConfigResponse, Forecast } from "../api/types";

export interface MethodologyPanelProps {
  forecast: Forecast | null;
  config: ConfigResponse;
}

interface BoundRecord {
  outcome?: string;
  rule?: string;
  before?: number;
  after?: number;
}

function boundRecords(forecast: Forecast | null): BoundRecord[] {
  if (!forecast) return [];
  const out: BoundRecord[] = [];
  for (const v of forecast.values) {
    for (const a of v.adjustments) {
      if (a && typeof a === "object") out.push(a as BoundRecord);
    }
  }
  return out;
}

export function MethodologyPanel({ forecast, config }: MethodologyPanelProps) {
  const r = config.scenario.correction_workers;
  const adjustments = boundRecords(forecast);
  return (
    <section className="methodology-panel" aria-label="Methodology">
      <h3>Methodology</h3>

      <h4>Distributions</h4>
      <p>
        Affected package count, package selection, error categories, correction durations, and
        interruptions are drawn from these distributions:
      </p>
      <ul>
        {config.distributions_text.map((line, i) => (
          <li key={i}>{line}</li>
        ))}
      </ul>

      <h4>Calculation methods</h4>
      <ul>
        <li>
          Labor figures are {config.labor_label}. They are not measured or payroll hours.
        </li>
        <li>
          Predicted line finish = ideal line minutes + F + S, where F is the full-stop delay and S
          is the slowdown loss.
        </li>
        <li>Engine version {config.engine_version}.</li>
      </ul>

      <h4>Forecast bounds</h4>
      <p>
        The completion time C is bounded by a minimum of max(line finish, E / r) and a maximum of
        line finish + E, where E is the correction effort and r is the number of Correction_Workers
        (r = {r}). The same bounds apply to the neural and the baseline forecast.
      </p>
      {r > 1 && (
        <p>
          Because r is greater than 1, the maximum bound is conservative: it assumes no parallel
          correction, so actual completion is expected to fall below it.
        </p>
      )}
      {adjustments.length > 0 ? (
        <ul aria-label="Bounds applied">
          {adjustments.map((a, i) => (
            <li key={i}>
              {a.outcome}: {a.rule} (raw {a.before}, adjusted {a.after})
            </li>
          ))}
        </ul>
      ) : (
        <p>No bound adjustment was applied to this forecast.</p>
      )}
      <p>
        The numeric minimum and maximum used are not included in the API response, so they are not
        shown here.
      </p>
    </section>
  );
}

export default MethodologyPanel;
