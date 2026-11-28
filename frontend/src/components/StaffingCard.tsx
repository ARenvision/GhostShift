// Requirements 9.4-9.6, 9.10-9.13, 24.6, 29.3: overtime versus additional staffing. Every number
// comes from the Backend staffing response; nothing operational is computed here. When a
// constraint applies, no staff count is shown as sufficient.
import type { LatePackage, StaffingResponse } from "../api/types";
import { LABOR_LABEL, SHIFT_TICKS, formatHoursFraction, formatPercent, ticksToMinutes } from "../units";

export const EMPTY_UTILIZATION_TEXT = "no corrections scheduled";
export const NOT_PRODUCTION_TEXT = "not part of production history";

export interface StaffingCardProps {
  staffing: StaffingResponse;
}

function minutesText(ticks: number): string {
  return `${ticksToMinutes(ticks).toFixed(1)} minutes`;
}

function LatePackageRows({ packages }: { packages: readonly LatePackage[] }) {
  return (
    <table>
      <caption>Late packages (affected packages that cannot finish their correction by shift end)</caption>
      <thead>
        <tr>
          <th scope="col">Package</th>
          <th scope="col">Arrives (minutes)</th>
          <th scope="col">Correction duration (minutes)</th>
          <th scope="col">Earliest finish (minutes)</th>
        </tr>
      </thead>
      <tbody>
        {packages.map((p) => (
          <tr key={p.package_id}>
            <th scope="row">Package {p.package_id}</th>
            <td>{ticksToMinutes(p.arrival).toFixed(1)}</td>
            <td>{ticksToMinutes(p.duration).toFixed(1)}</td>
            <td>{ticksToMinutes(p.finish_at_earliest).toFixed(1)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Constraint({ staffing }: StaffingCardProps) {
  const a = staffing.analysis;
  if (staffing.constraint_kind === "line_overrun") {
    return (
      <div role="alert" className="staffing-constraint">
        <h4>Line-overrun constraint</h4>
        <p>
          The Line finishes releasing packages at {minutesText(a.t_line)}, after the shift end. Adding
          correction workers cannot resolve this constraint.
        </p>
      </div>
    );
  }
  const late = staffing.late_packages ?? a.late_packages;
  const first = a.first_late_package ?? late[0] ?? null;
  return (
    <div role="alert" className="staffing-constraint">
      <h4>Late-arrival constraint</h4>
      {first ? (
        <p>
          Package {first.package_id} is an affected package that arrives at {minutesText(first.arrival)}{" "}
          and needs {minutesText(first.duration)} of correction, so it cannot finish before the shift end
          (earliest finish {minutesText(first.finish_at_earliest)}). Adding correction workers cannot
          resolve this constraint.
        </p>
      ) : (
        <p>
          An affected package arrives too late to finish its correction before the shift end. Adding
          correction workers cannot resolve this constraint.
        </p>
      )}
      {late.length > 0 && <LatePackageRows packages={late} />}
    </div>
  );
}

export function StaffingCard({ staffing }: StaffingCardProps) {
  const a = staffing.analysis;
  const constrained = staffing.constraint_kind !== null;
  const emptyLabel = a.utilization_label ?? EMPTY_UTILIZATION_TEXT;
  return (
    <section className="staffing-card" aria-label="Overtime versus additional staffing">
      <h3>Overtime versus additional staffing</h3>
      <p>
        This is an after-run comparison using the known outcomes of this run. Any recommendation derived
        from a forecast is an estimate. Staffing what-if results are {NOT_PRODUCTION_TEXT}.
      </p>

      {constrained ? (
        <>
          <Constraint staffing={staffing} />
          <p role="status">No staff count is sufficient under this constraint, so none is shown.</p>
        </>
      ) : (
        <dl>
          <dt>Minimum correction workers</dt>
          <dd>{staffing.min_workers ?? "—"}</dd>
          <dt>Additional employees (minimum correction workers minus 1)</dt>
          <dd>{staffing.additional_employees ?? "—"}</dd>
          <dt>Total workforce (line operators plus correction workers)</dt>
          <dd>{a.total_workforce ?? "—"}</dd>
          <dt>Completion time with that staffing (minutes)</dt>
          <dd>{a.t_finish === null ? "—" : ticksToMinutes(a.t_finish).toFixed(1)}</dd>
          <dt>Line operators labor ({LABOR_LABEL})</dt>
          <dd>{a.line_labor_hours ? formatHoursFraction(a.line_labor_hours) : "—"}</dd>
          <dt>Correction workers labor ({LABOR_LABEL})</dt>
          <dd>{a.correction_labor_hours ? formatHoursFraction(a.correction_labor_hours) : "—"}</dd>
          <dt>Total labor ({LABOR_LABEL})</dt>
          <dd>{a.total_labor_hours ? formatHoursFraction(a.total_labor_hours) : "—"}</dd>
          <dt>Correction utilization (correction work divided by assigned correction time)</dt>
          <dd>
            {a.empty_schedule
              ? `0% (${emptyLabel})`
              : a.correction_utilization
                ? formatPercent(a.correction_utilization)
                : "—"}
          </dd>
        </dl>
      )}

      {constrained && a.empty_schedule && <p>Correction utilization: 0% ({emptyLabel})</p>}

      <p>
        Capacity reference: {staffing.capacity_reference} correction worker
        {staffing.capacity_reference === 1 ? "" : "s"}, from ceil(L / {SHIFT_TICKS}) with L the total
        correction work in ticks. This is a capacity reference, not the staffing result.
      </p>
    </section>
  );
}

export default StaffingCard;
