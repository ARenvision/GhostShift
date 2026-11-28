import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { StaffingCard } from "./StaffingCard";
import type { StaffingAnalysis, StaffingResponse } from "../api/types";
import { SHIFT_TICKS } from "../units";

afterEach(cleanup);

const frac = (numerator: number, denominator = 1) => ({ numerator, denominator });

function analysis(over: Partial<StaffingAnalysis> = {}): StaffingAnalysis {
  return {
    constraint: null,
    r_min: 2,
    additional_employees: 1,
    total_workforce: 4,
    reason: null,
    t_line: 6000,
    t_finish: 6600,
    completes_within_shift: true,
    late_packages: [],
    first_late_package: null,
    n_defects: 3,
    correction_load_ticks: 5700,
    capacity_reference: 1,
    capacity_reference_label: "capacity reference, not the staffing result",
    labor_label: "modeled assigned employee-hours",
    line_labor_hours: frac(10, 3),
    correction_labor_hours: frac(20, 3),
    total_labor_hours: frac(10),
    correction_utilization: frac(1, 2),
    correction_utilization_num: frac(5700),
    correction_utilization_den: frac(11400),
    empty_schedule: false,
    utilization_label: null,
    ...over,
  };
}

function staffing(over: Partial<StaffingResponse> = {}, a: Partial<StaffingAnalysis> = {}): StaffingResponse {
  return {
    run_id: "r1",
    labor_label: "modeled assigned employee-hours",
    constraint_kind: null,
    min_workers: 2,
    additional_employees: 1,
    capacity_reference: 1,
    late_packages: null,
    analysis: analysis(a),
    ...over,
  };
}

describe("StaffingCard", () => {
  it("shows the staffing result with modeled assigned employee-hours labels", () => {
    render(<StaffingCard staffing={staffing()} />);
    expect(screen.getByText("Minimum correction workers").nextElementSibling?.textContent).toBe("2");
    expect(screen.getByText("Additional employees (minimum correction workers minus 1)").nextElementSibling?.textContent).toBe("1");
    expect(screen.getByText(/Total workforce/).nextElementSibling?.textContent).toBe("4");
    expect(screen.getByText("10.00 modeled assigned employee-hours")).toBeTruthy();
    expect(screen.getByText("50.0%")).toBeTruthy();
    expect(screen.getAllByText(/modeled assigned employee-hours/).length).toBeGreaterThan(1);
  });

  it("labels the capacity reference as a reference, not the staffing result", () => {
    render(<StaffingCard staffing={staffing({ capacity_reference: 3 })} />);
    const text = screen.getByText(/Capacity reference: 3 correction workers/).textContent ?? "";
    expect(text).toMatch(/capacity reference, not the staffing result/);
    expect(text).toContain(`ceil(L / ${SHIFT_TICKS})`);
  });

  it("labels recommendations as estimates and what-ifs as not part of production history", () => {
    render(<StaffingCard staffing={staffing()} />);
    expect(screen.getByText(/derived from a forecast is an estimate/)).toBeTruthy();
    expect(screen.getByText(/not part of production history/)).toBeTruthy();
  });

  it("shows no corrections scheduled for a zero-correction run", () => {
    render(
      <StaffingCard
        staffing={staffing(
          { min_workers: 1, additional_employees: 0, capacity_reference: 0 },
          {
            r_min: 1,
            n_defects: 0,
            correction_load_ticks: 0,
            capacity_reference: 0,
            correction_utilization: frac(0),
            empty_schedule: true,
            utilization_label: "no corrections scheduled",
          },
        )}
      />,
    );
    expect(screen.getByText("0% (no corrections scheduled)")).toBeTruthy();
    expect(screen.getByText(/Capacity reference: 0 correction workers/)).toBeTruthy();
  });

  it("identifies the package under a late-arrival constraint and shows no sufficient staff count", () => {
    const late = { package_id: 42, arrival: 3000, duration: 1200, finish_at_earliest: 4200 };
    render(
      <StaffingCard
        staffing={staffing(
          {
            constraint_kind: "late_arrival",
            min_workers: null,
            additional_employees: null,
            late_packages: [late],
          },
          {
            constraint: "late_arrival",
            r_min: null,
            additional_employees: null,
            total_workforce: null,
            t_finish: null,
            late_packages: [late],
            first_late_package: late,
            line_labor_hours: null,
            correction_labor_hours: null,
            total_labor_hours: null,
            correction_utilization: null,
          },
        )}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/Late-arrival constraint/);
    expect(alert.textContent).toMatch(/Package 42/);
    expect(alert.textContent).toMatch(/cannot resolve this constraint/);
    expect(screen.queryByText("Minimum correction workers")).toBeNull();
    expect(screen.queryByText(/Total workforce/)).toBeNull();
    expect(screen.getByText(/No staff count is sufficient/)).toBeTruthy();
    expect(screen.getByText(/Capacity reference: 1 correction worker,/)).toBeTruthy();
  });

  it("shows the Line-overrun constraint and never a staff count, even if one is sent", () => {
    render(
      <StaffingCard
        staffing={staffing(
          { constraint_kind: "line_overrun", late_packages: [] },
          { constraint: "line_overrun", t_line: 6600 },
        )}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/Line-overrun constraint/);
    expect(alert.textContent).toMatch(/11\.0 minutes/);
    expect(alert.textContent).toMatch(/cannot resolve this constraint/);
    expect(screen.queryByText("Minimum correction workers")).toBeNull();
    expect(screen.getByText(/No staff count is sufficient/)).toBeTruthy();
  });
});
