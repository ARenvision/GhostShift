import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ResultsView, latestCompleted, varianceText } from "./ResultsView";
import type {
  ConfigResponse,
  EvaluationResponse,
  Forecast,
  Plan,
  ReplayResponse,
  RunResultSummary,
  RunSummary,
  StaffingAnalysis,
  StaffingResponse,
  SummaryMetrics,
} from "../api/types";

type Reply = { status: number; body: unknown };
let routes: Record<string, (url: string) => Reply>;
let calls: string[];

function installFetch() {
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const url = String(input);
    const key = `${method} ${url.split("?")[0]}`;
    calls.push(`${method} ${url}`);
    const handler = routes[key];
    const reply: Reply = handler
      ? handler(url)
      : { status: 404, body: { code: "NOT_FOUND", message: "no route", details: {} } };
    return {
      ok: reply.status >= 200 && reply.status < 300,
      status: reply.status,
      statusText: "",
      json: async () => reply.body,
    } as Response;
  });
}

const frac = (numerator: number, denominator = 1) => ({ numerator, denominator });
const ratio = (n: number, d: number) => ({ value: frac(n, d), numerator: frac(n), denominator: frac(d) });
const OUTCOMES = ["defect_count", "correction_effort_min", "full_stop_min", "slowdown_loss_min", "finish_min"];

const config: ConfigResponse = {
  engine_version: "1.0.0",
  scenario: {
    name: "normal",
    package_count: 5000,
    line_interval_ticks: 48,
    line_operators: 2,
    correction_workers: 1,
    shift_ticks: 1000,
    ideal_line_ticks: 900,
    ticks_per_second: 10,
    slowdown_speed: [1, 2],
  },
  history_window: { min: 5, max: 20 },
  error_categories: { "1": "Incorrect shipping label", "2": "Damaged box" },
  distributions_text: ["Affected package count is uniform."],
  labor_label: "modeled assigned employee-hours",
};

function metrics(over: Partial<SummaryMetrics> = {}): SummaryMetrics {
  return {
    labor_label: "modeled assigned employee-hours",
    t_line_ticks: 6000,
    t_finish_ticks: 6600,
    correction_load_ticks: 3000,
    correction_effort_hours: frac(5, 6),
    line_labor_hours: frac(10, 3),
    correction_labor_hours: frac(11, 6),
    idle_hours: frac(1),
    elapsed_overtime_hours: frac(1, 2),
    employee_overtime_hours: frac(3, 2),
    accepted_at_shift_end: 4990,
    throughput_per_hour: ratio(1247, 2),
    line_availability: ratio(9, 10),
    schedule_efficiency: ratio(4, 5),
    correction_utilization: ratio(3, 4),
    empty_schedule: false,
    utilization_label: null,
    queue_peak: 4,
    full_stop_ticks: 600,
    slowdown_elapsed_ticks: 0,
    slowdown_loss_ticks: 0,
    ...over,
  };
}

function summary(over: Partial<RunResultSummary> = {}): RunResultSummary {
  return {
    run_id: "r2",
    labor_label: "modeled assigned employee-hours",
    t_line_ticks: 6000,
    t_finish_ticks: 6600,
    finish_min: frac(500),
    correction_work_ticks: 3000,
    correction_effort_min: frac(900, 2),
    defect_count: 155,
    category_totals: { "1": 100, "2": 55 },
    full_stop_ticks: 600,
    full_stop_min: frac(25),
    slowdown_loss_ticks: 0,
    slowdown_loss_min: frac(0),
    interruption_count: 2,
    queue_peak: 4,
    accepted_at_shift_end: 4990,
    empty_schedule: false,
    metrics: metrics(),
    plan_comparison: {
      plan_id: "p1",
      basis: "baseline",
      target_values: { defect_count: 150, correction_effort_min: 450, full_stop_min: 20, slowdown_loss_min: 5, finish_min: 480 },
      actual: {
        defect_count: 155,
        correction_effort_min: frac(900, 2),
        full_stop_min: frac(25),
        slowdown_loss_min: frac(0),
        finish_min: frac(500),
      },
      // Backend-shaped variance (actual minus plan): minutes as exact pairs, count as an integer.
      variance: {
        defect_count: 5,
        correction_effort_min: frac(0),
        full_stop_min: frac(5),
        slowdown_loss_min: frac(-5),
        finish_min: frac(40, 2),
      },
    },
    ...over,
  };
}

function forecast(method: string, adjusted: number, rawValue: number): Forecast {
  return {
    id: `f-${method}`,
    method,
    status: "available",
    unavailable_reason: null,
    fallback_identity: null,
    warnings: [],
    training_example_count: null,
    values: OUTCOMES.map((outcome) => ({
      outcome,
      raw_value: rawValue,
      adjusted_value: adjusted,
      unit: outcome === "defect_count" ? "count" : "minutes",
      adjustments: [],
    })),
    categories: [],
  };
}

function plan(): Plan {
  return {
    plan_id: "p1",
    run_id: "r2",
    run_state: "completed",
    window_length: 10,
    eligible_count: 7,
    history_run_ids: [],
    forecast_fingerprint: "fp",
    basis: "baseline",
    target_values: {},
    initial_basis: "baseline",
    initial_target_values: {},
    changes: [],
    forecasts: [forecast("neural", 11, 14), forecast("baseline", 21, 24)],
    stale: false,
    frozen: true,
    created_at: "2025-01-01T00:00:00Z",
  };
}

function analysis(over: Partial<StaffingAnalysis> = {}): StaffingAnalysis {
  return {
    constraint: null,
    r_min: 2,
    additional_employees: 1,
    total_workforce: 4,
    reason: null,
    t_line: 6000,
    t_finish: 6300,
    completes_within_shift: true,
    late_packages: [],
    first_late_package: null,
    n_defects: 155,
    correction_load_ticks: 3000,
    capacity_reference: 1,
    capacity_reference_label: "capacity reference, not the staffing result",
    labor_label: "modeled assigned employee-hours",
    line_labor_hours: frac(10, 3),
    correction_labor_hours: frac(20, 3),
    total_labor_hours: frac(10),
    correction_utilization: frac(1, 2),
    correction_utilization_num: frac(3000),
    correction_utilization_den: frac(6000),
    empty_schedule: false,
    utilization_label: null,
    ...over,
  };
}

function staffing(over: Partial<StaffingResponse> = {}, a: Partial<StaffingAnalysis> = {}): StaffingResponse {
  return {
    run_id: "r2",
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

function evaluation(basis: "bounded" | "raw"): EvaluationResponse {
  const method = (mae: number) => ({ n_scored: 3, mae, rmse: mae, unit: "minutes", errors: [] });
  return {
    basis,
    primary: basis === "bounded",
    label:
      basis === "bounded"
        ? "bounded (adjusted) predictions, primary evaluation"
        : "raw predictions, before bounds, not the primary evaluation",
    target_run_ids: ["r1", "r2"],
    n_scored: 3,
    small_sample: true,
    experimental: true,
    outcomes: Object.fromEntries(
      OUTCOMES.map((o) => [o, { methods: { neural: method(2), baseline: method(3) }, better_method: "neural" }]),
    ),
  };
}

const replayBody: ReplayResponse = {
  id: "w1",
  run_id: "r2",
  matches_original: true,
  summary_matches: true,
  summary_differences: [],
  event_log_matches: true,
  event_count: 321,
  realization_hash_matches: true,
  seed_replay_matches_hash: true,
  label: "not part of production history",
};

const runs: RunSummary[] = ["r1", "r2"].map((id, i) => ({
  run_id: id,
  plan_id: "p1",
  origin: "interactive",
  state: "completed",
  playback_speed: 1,
  created_at: `2025-01-0${i + 1}T00:00:00Z`,
  started_at: null,
  completed_at: `2025-01-0${i + 1}T01:00:00Z`,
  ended_at: null,
}));

function ok(body: unknown): Reply {
  return { status: 200, body };
}

function baseRoutes(): Record<string, (url: string) => Reply> {
  return {
    "GET /api/runs": () => ok({ runs }),
    "GET /api/config": () => ok(config),
    "GET /api/plans/p1": () => ok(plan()),
    "GET /api/runs/r2/summary": () => ok(summary()),
    "GET /api/runs/r2/staffing": () => ok(staffing()),
    "GET /api/evaluation": (url) => ok(evaluation(url.includes("basis=raw") ? "raw" : "bounded")),
    "POST /api/runs/r2/replay": () => ok(replayBody),
  };
}

function renderView(path = "/results") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/results" element={<ResultsView />} />
          <Route path="/results/:runId" element={<ResultsView />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function loaded() {
  await screen.findByRole("region", { name: "Labor and efficiency" });
}

beforeEach(() => {
  calls = [];
  routes = baseRoutes();
  installFetch();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("variance wording", () => {
  it("labels positive, zero and negative variances", () => {
    expect(varianceText(5, "packages")).toBe("+5 additional affected packages");
    expect(varianceText(7.5, "minutes")).toBe("+7.5 additional minutes");
    expect(varianceText(frac(15, 2), "minutes")).toBe("+7.5 additional minutes");
    expect(varianceText(0, "minutes")).toBe("0 minutes (matches the plan)");
    expect(varianceText(0, "packages")).toBe("0 affected packages (matches the plan)");
    expect(varianceText(-3, "minutes")).toBe("3.0 fewer minutes than planned");
    expect(varianceText(frac(-4), "packages")).toBe("4 fewer affected packages than planned");
  });
});

describe("latestCompleted", () => {
  it("picks the run with the latest completion time", () => {
    expect(latestCompleted(runs)?.run_id).toBe("r2");
    expect(latestCompleted([])).toBeNull();
  });
});

describe("ResultsView run selection", () => {
  it("shows the most recent completed run when no run id is given", async () => {
    renderView();
    await loaded();
    expect(screen.getByText(/Run r2\./)).toBeTruthy();
    expect(calls).toContain("GET /api/runs/r2/summary");
  });

  it("shows the run named in the route", async () => {
    routes["GET /api/runs/r1/summary"] = () => ok(summary({ run_id: "r1" }));
    routes["GET /api/runs/r1/staffing"] = () => ok(staffing({ run_id: "r1" }));
    renderView("/results/r1");
    await loaded();
    expect(screen.getByText(/Run r1\./)).toBeTruthy();
    expect(calls).not.toContain("GET /api/runs/r2/summary");
  });

  it("shows a plain message when no run has completed", async () => {
    routes["GET /api/runs"] = () => ok({ runs: [] });
    renderView();
    expect(await screen.findByText(/no completed run yet/)).toBeTruthy();
  });
});

describe("ResultsView content", () => {
  it("labels labor as modeled assigned employee-hours with units and definitions", async () => {
    renderView();
    await loaded();
    const labor = screen.getByRole("region", { name: "Labor and efficiency" });
    expect(within(labor).getAllByText(/modeled assigned employee-hours/).length).toBeGreaterThan(3);
    expect(within(labor).getByText("3.33 modeled assigned employee-hours")).toBeTruthy();
    expect(within(labor).getByText(/Line availability \(share of Line time not fully stopped\)/)).toBeTruthy();
    expect(within(labor).getByText("90.0%")).toBeTruthy();
    expect(within(labor).getByText(/not measured or payroll hours/)).toBeTruthy();
  });

  it("uses affected packages wording and reserves failed for a run state", async () => {
    renderView();
    await loaded();
    expect(screen.getAllByText(/Affected packages/).length).toBeGreaterThan(0);
    expect(document.body.textContent ?? "").not.toMatch(/failed/i);
    expect(document.body.textContent ?? "").not.toMatch(/defect/i);
  });

  it("shows plan, baseline, neural and actual values in the comparison table", async () => {
    renderView();
    await loaded();
    const table = await screen.findByRole("table", { name: /Plan, baseline forecast, neural forecast and actual/ });
    const finish = within(table).getByRole("row", { name: /Finish time/ });
    await waitFor(() => {
      const cells = within(finish).getAllByRole("cell").map((c) => c.textContent);
      expect(cells.slice(0, 4)).toEqual(["480.0", "21.0", "11.0", "500.0"]);
    });
    expect(within(table).getByText("Baseline forecast (estimate)")).toBeTruthy();
    expect(within(table).getByText("Neural forecast (estimate)")).toBeTruthy();
  });

  it("shows positive, zero and negative variance wording from the API", async () => {
    renderView();
    await loaded();
    expect(await screen.findByText("+5 additional affected packages")).toBeTruthy();
    expect(screen.getByText("0 minutes (matches the plan)")).toBeTruthy();
    expect(screen.getByText("+5.0 additional minutes")).toBeTruthy();
    expect(screen.getByText("5.0 fewer minutes than planned")).toBeTruthy();
    expect(screen.getByText("+20.0 additional minutes")).toBeTruthy();
    expect(screen.queryByText("not provided by the API")).toBeNull();
    expect(screen.queryByText(/missing field: plan_comparison\.variance/)).toBeNull();
  });

  it("shows 'not provided' only for outcomes without a variance entry and computes none", async () => {
    const s = summary();
    if (s.plan_comparison?.variance) delete s.plan_comparison.variance.full_stop_min;
    routes["GET /api/runs/r2/summary"] = () => ok(s);
    renderView();
    await loaded();
    expect(await screen.findByText("not provided by the API")).toBeTruthy();
    expect(screen.getByText("+5 additional affected packages")).toBeTruthy();
    expect(screen.queryByText("+5.0 additional minutes")).toBeNull();
  });

  it("gives table access to the category distribution chart", async () => {
    renderView();
    await loaded();
    const chart = screen.getByRole("region", { name: "Affected packages by category" });
    fireEvent.click(within(chart).getByRole("button", { name: "Show table" }));
    const row = within(chart).getByRole("row", { name: /Incorrect shipping label/ });
    expect(within(row).getByText("100")).toBeTruthy();
    expect(within(within(chart).getByRole("table")).getByText("Damaged box")).toBeTruthy();
  });

  it("gives table access to the comparison chart with all four series", async () => {
    renderView();
    await loaded();
    const chart = screen.getByRole("region", { name: /Effort, delays and completion/ });
    fireEvent.click(within(chart).getByRole("button", { name: "Show table" }));
    for (const label of ["Plan (minutes)", "Baseline forecast (minutes)", "Neural forecast (minutes)", "Actual (minutes)"]) {
      expect(within(within(chart).getByRole("table")).getByText(label)).toBeTruthy();
    }
  });

  it("labels zero-correction utilization as no corrections scheduled", async () => {
    routes["GET /api/runs/r2/summary"] = () =>
      ok(
        summary({
          empty_schedule: true,
          metrics: metrics({
            empty_schedule: true,
            utilization_label: "no corrections scheduled",
            correction_utilization: ratio(0, 1),
          }),
        }),
      );
    renderView();
    await loaded();
    expect(screen.getByText("0% (no corrections scheduled)")).toBeTruthy();
  });

  it("compares actual completion with minimum staffing and labels the capacity reference", async () => {
    routes["GET /api/runs/r2/staffing"] = () => ok(staffing({ capacity_reference: 2 }));
    renderView();
    await loaded();
    const card = await screen.findByRole("region", { name: "Overtime versus additional staffing" });
    expect(within(card).getByText(/Capacity reference: 2 correction workers/).textContent).toMatch(
      /capacity reference, not the staffing result/,
    );
    expect(within(card).getByText("Minimum correction workers").nextElementSibling?.textContent).toBe("2");
    const chart = screen.getByRole("region", { name: /Completion time: actual run and minimum staffing/ });
    fireEvent.click(within(chart).getByRole("button", { name: "Show table" }));
    const chartTable = within(chart).getByRole("table");
    expect(within(chartTable).getByText("Actual run")).toBeTruthy();
    expect(within(chartTable).getByText("Minimum staffing (2 correction workers)")).toBeTruthy();
  });

  it("shows the late-arrival constraint with the package and no sufficient staff count", async () => {
    const late = { package_id: 77, arrival: 3000, duration: 1500, finish_at_earliest: 4500 };
    routes["GET /api/runs/r2/staffing"] = () =>
      ok(
        staffing(
          { constraint_kind: "late_arrival", min_workers: null, additional_employees: null, late_packages: [late] },
          { constraint: "late_arrival", r_min: null, additional_employees: null, total_workforce: null, t_finish: null, late_packages: [late], first_late_package: late },
        ),
      );
    renderView();
    await loaded();
    const alert = await screen.findByText(/Late-arrival constraint/);
    expect(alert.parentElement?.textContent).toMatch(/Package 77/);
    expect(screen.queryByText("Minimum correction workers")).toBeNull();
    expect(screen.getByText(/No staff count is sufficient/)).toBeTruthy();
  });

  it("shows the Line-overrun constraint", async () => {
    routes["GET /api/runs/r2/staffing"] = () =>
      ok(
        staffing(
          { constraint_kind: "line_overrun", min_workers: null, additional_employees: null, late_packages: [] },
          { constraint: "line_overrun", r_min: null, additional_employees: null, total_workforce: null, t_finish: null },
        ),
      );
    renderView();
    await loaded();
    expect(await screen.findByText(/Line-overrun constraint/)).toBeTruthy();
    expect(screen.queryByText("Minimum correction workers")).toBeNull();
    expect(screen.getByText(/No staff count is sufficient/)).toBeTruthy();
  });

  it("labels replays as not part of production history", async () => {
    renderView();
    await loaded();
    const section = screen.getByRole("region", { name: "Replay" });
    expect(within(section).getByText(/Replays are not part of production history/)).toBeTruthy();
    fireEvent.click(within(section).getByRole("button", { name: "Replay from stored data" }));
    expect(await within(section).findByText("Replay label: not part of production history")).toBeTruthy();
    expect(within(section).getByText("The replay matches the original run.")).toBeTruthy();
  });

  it("shows bounded predictions first and raw predictions, before bounds, on toggle", async () => {
    renderView();
    await loaded();
    const evalSection = await screen.findByRole("region", { name: "Forecast evaluation" });
    expect((await within(evalSection).findAllByText(/primary evaluation/)).length).toBeGreaterThan(0);
    expect(calls.some((c) => c === "GET /api/evaluation?basis=bounded")).toBe(true);
    const table = screen.getByRole("table", { name: /Plan, baseline forecast, neural forecast and actual/ });
    expect(within(table).queryAllByText("14.0").length).toBe(0);

    fireEvent.click(screen.getByRole("checkbox", { name: /Show raw predictions \(before bounds\)/ }));
    await waitFor(() => expect(calls.some((c) => c === "GET /api/evaluation?basis=raw")).toBe(true));
    expect(await within(evalSection).findByText(/Raw predictions \(before bounds\)/, { selector: "h3" })).toBeTruthy();
    await waitFor(() => expect(within(table).getAllByText("14.0").length).toBeGreaterThan(0));
    expect(within(table).queryAllByText("11.0").length).toBe(0);
    expect(screen.getAllByText(/raw predictions, before bounds/).length).toBeGreaterThan(0);
  });
});

describe("ResultsView summary cards and evaluation eligibility", () => {
  it("shows the five summary cards and keeps every run figure in the details", async () => {
    renderView();
    await loaded();
    const figures = screen.getByRole("region", { name: "Run figures" });
    for (const label of ["Completion time", "Accepted packages by shift end", "Affected packages", "Correction effort", "Overtime"]) {
      expect(within(figures).getByText(label)).toBeTruthy();
    }
    expect(within(figures).getByText(/Finish time \(minutes from start until the last package is accepted\)/)).toBeTruthy();
    expect(within(figures).getByText("Correction queue peak (packages)")).toBeTruthy();
  });

  it("separates completed history from runs eligible for forecast evaluation", async () => {
    renderView();
    await loaded();
    const text = (await screen.findByTestId("evaluation-eligibility")).textContent ?? "";
    expect(text).toMatch(/Eligible for forecast evaluation: 3\./);
    expect(text).toMatch(/both the Neural and the Baseline forecast were available and saved before it started/);
    expect(screen.queryByText(/^Scored runs:/)).toBeNull();
  });
});
