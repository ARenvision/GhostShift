import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { CATEGORY_METHOD_TEXT, HistoryView } from "./HistoryView";
import { GENERATED_RUN_LABEL } from "./PlanningPanel";
import type {
  ConfigResponse,
  EvaluationErrorRow,
  EvaluationMethodResult,
  EvaluationOutcome,
  EvaluationResponse,
  HistoryResponse,
  HistoryRunSummary,
  RunResultSummary,
  WalkForwardOutcome,
  WalkForwardResponse,
} from "../api/types";

type Reply = { status: number; body: unknown };
let routes: Record<string, (url: string) => Reply>;
let calls: string[];

function installFetch() {
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const url = String(input);
    calls.push(`${method} ${url}`);
    const handler = routes[`${method} ${url.split("?")[0]}`];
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

const ok = (body: unknown): Reply => ({ status: 200, body });
const frac = (numerator: number, denominator = 1) => ({ numerator, denominator });
const OUTCOMES = ["defect_count", "correction_effort_min", "full_stop_min", "slowdown_loss_min", "finish_min"];

const config: ConfigResponse = {
  engine_version: "1.0.0",
  scenario: {
    name: "normal",
    package_count: 5000,
    line_interval_ticks: 1,
    line_operators: 2,
    correction_workers: 1,
    shift_ticks: 1,
    ideal_line_ticks: 1,
    ticks_per_second: 1,
    slowdown_speed: [1, 2],
  },
  history_window: { min: 5, max: 20 },
  error_categories: { "1": "Incorrect shipping label", "2": "Damaged box" },
  distributions_text: [],
  labor_label: "modeled assigned employee-hours",
};

function run(id: string, seq: number, origin: string, defects: number, finish: number): HistoryRunSummary {
  return {
    run_id: id,
    origin,
    completion_seq: seq,
    defect_count: defects,
    t_line_ticks: 1,
    t_finish_ticks: 1,
    finish_min: finish,
    correction_effort_min: 300,
    full_stop_min: 20,
    slowdown_loss_min: 5,
    interruption_count: 2,
  };
}

const history: HistoryResponse = {
  window_length: 20,
  used_count: 3,
  run_ids: ["r1", "r2", "r3"],
  runs: [run("r1", 1, "generated", 120, 470), run("r2", 2, "interactive", 150, 490), run("r3", 3, "interactive", 130, 480)],
};

function summary(id: string, totals: Record<string, number>): RunResultSummary {
  return { run_id: id, category_totals: totals } as RunResultSummary;
}

function method(mae: number, rmse: number, unit: string, errors: EvaluationErrorRow[]): EvaluationMethodResult {
  return { n_scored: 2, mae, rmse, unit, errors };
}

function outcome(
  unit: string,
  neural: [number, number],
  baseline: [number, number],
  better: string,
  errors: { neural: EvaluationErrorRow[]; baseline: EvaluationErrorRow[] },
): EvaluationOutcome {
  return {
    methods: {
      neural: method(neural[0], neural[1], unit, errors.neural),
      baseline: method(baseline[0], baseline[1], unit, errors.baseline),
    },
    better_method: better,
  };
}

function evaluation(): EvaluationResponse {
  const outcomes: Record<string, EvaluationOutcome> = {};
  for (const k of OUTCOMES) {
    const unit = k === "defect_count" ? "count" : "minutes";
    const errs = {
      neural: [["r2", 90, 100, 10, 10], ["r3", 105, 100, -5, 5]] as EvaluationErrorRow[],
      baseline: [["r2", 95, 100, 5, 5], ["r3", 102, 100, -2, 2]] as EvaluationErrorRow[],
    };
    outcomes[k] =
      k === "finish_min"
        ? outcome(unit, [12.5, 14.25], [8, 9.5], "baseline", errs) // baseline wins
        : outcome(unit, [4, 5], [6, 7], "neural", errs);
  }
  return {
    basis: "bounded",
    primary: true,
    label: "bounded (adjusted) predictions, primary evaluation",
    target_run_ids: ["r2", "r3"],
    n_scored: 2,
    small_sample: true,
    experimental: true,
    outcomes,
  };
}

function walkForward(): WalkForwardResponse {
  const outcomes: Record<string, WalkForwardOutcome> = {};
  for (const k of OUTCOMES) {
    const unit = k === "defect_count" ? "count" : "minutes";
    const m = (mae: number) => ({ mae, rmse: mae + 1, n: 3, unit });
    outcomes[k] = {
      methods: { neural: m(21), baseline: m(11) },
      better_method: "baseline",
      baseline_all_available_steps: m(11),
    };
  }
  return {
    label: "walk-forward (retrospective), not live saved forecasts",
    retrospective: true,
    live: false,
    experimental: true,
    min_train: 1,
    n_runs: 8,
    evaluated_indices: [1, 2, 3],
    baseline_indices: [1, 2, 3],
    target_indices: [1, 2, 3],
    n_scored: 3,
    steps: [],
    outcomes,
    run_ids: ["r1", "r2", "r3"],
    comparable_key: "k",
    window: 20,
  };
}

function baseRoutes(): Record<string, (url: string) => Reply> {
  return {
    "GET /api/config": () => ok(config),
    "GET /api/history": () => ok(history),
    "GET /api/runs": () => ok({ runs: [] }),
    "GET /api/runs/r1/summary": () => ok(summary("r1", { "1": 70, "2": 50 })),
    "GET /api/runs/r2/summary": () => ok(summary("r2", { "1": 80, "2": 70 })),
    "GET /api/runs/r3/summary": () => ok(summary("r3", { "1": 60, "2": 70 })),
    "GET /api/evaluation": () => ok(evaluation()),
    "GET /api/evaluation/walk-forward": () => ok(walkForward()),
  };
}

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <HistoryView />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function loaded() {
  await screen.findByText("Using 3 of 20 comparable runs");
  const live = screen.getByRole("region", { name: "Live forecast evaluation" });
  await within(live).findByRole("rowheader", { name: "Finish time" });
}

function cellsOf(region: HTMLElement, measure: string): string[] {
  const head = within(region).getByRole("rowheader", { name: measure });
  const tr = head.closest("tr") as HTMLTableRowElement;
  return within(tr)
    .getAllByRole("cell")
    .map((c) => c.textContent ?? "");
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

describe("HistoryView", () => {
  it("shows the history count line and the generated-run label", async () => {
    renderView();
    await loaded();
    expect(screen.getByText("Using 3 of 20 comparable runs")).toBeTruthy();
    const select = screen.getByRole("region", { name: "Select runs" });
    expect(within(select).getByText(GENERATED_RUN_LABEL)).toBeTruthy();
    expect(within(select).getAllByText("interactive run")).toHaveLength(2);
  });

  it("uses affected packages wording and never says failed or defect", async () => {
    renderView();
    await loaded();
    expect(screen.getAllByText(/Affected packages/i).length).toBeGreaterThan(0);
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/failed/i);
    expect(text).not.toMatch(/defect/i);
  });

  it("lets the user select runs and updates the trend chart table", async () => {
    renderView();
    await loaded();
    const trends = screen.getByRole("region", { name: "Affected packages per run" });
    fireEvent.click(within(trends).getByRole("button", { name: "Show table" }));
    expect(within(trends).getAllByRole("row")).toHaveLength(4); // header + 3 runs

    const box = screen.getByRole("checkbox", { name: "Select run #1" }) as HTMLInputElement;
    expect(box.checked).toBe(true);
    fireEvent.click(box);
    expect(box.checked).toBe(false);
    await waitFor(() => expect(within(trends).getAllByRole("row")).toHaveLength(3));
    expect(within(trends).queryByRole("rowheader", { name: "#1" })).toBeNull();
  });

  it("charts recurring categories from per-run summaries and states the method", async () => {
    renderView();
    await loaded();
    const cats = await screen.findByRole("region", { name: "Recurring categories" });
    await within(cats).findByRole("button", { name: "Show table" });
    fireEvent.click(within(cats).getByRole("button", { name: "Show table" }));
    expect(await within(cats).findByRole("rowheader", { name: "Damaged box" })).toBeTruthy();
    expect(within(cats).getByText(CATEGORY_METHOD_TEXT)).toBeTruthy();
    expect(calls).toContain("GET /api/runs/r2/summary");
  });

  it("shows MAE, RMSE, units and n_scored, and the lower method including a baseline win", async () => {
    renderView();
    await loaded();
    const live = screen.getByRole("region", { name: "Live forecast evaluation" });
    // unit, neural MAE, RMSE, n, baseline MAE, RMSE, n, lower
    expect(cellsOf(live, "Finish time")).toEqual([
      "minutes",
      "12.50",
      "14.25",
      "2",
      "8.00",
      "9.50",
      "2",
      "Baseline forecast has the lower error",
    ]);
    expect(cellsOf(live, "Affected packages")).toEqual([
      "affected packages",
      "4.00",
      "5.00",
      "2",
      "6.00",
      "7.00",
      "2",
      "Neural forecast has the lower error",
    ]);
  });

  it("states limited predictable information and the experimental label", async () => {
    renderView();
    await loaded();
    const live = screen.getByRole("region", { name: "Live forecast evaluation" });
    expect(within(live).getByText(/limited predictable information/)).toBeTruthy();
    expect(within(live).getByText(/Experimental: the neural evaluation/)).toBeTruthy();
    expect(within(live).getByText(/Small sample: only 2 runs/)).toBeTruthy();
  });

  it("plots prediction error over successive forecasts with a table", async () => {
    renderView();
    await loaded();
    const chart = screen.getByRole("region", {
      name: "Prediction error over successive saved forecasts: Finish time",
    });
    fireEvent.click(within(chart).getByRole("button", { name: "Show table" }));
    expect(within(chart).getByRole("rowheader", { name: "1: r2" })).toBeTruthy();
    const cells = within(within(chart).getByRole("rowheader", { name: "2: r3" }).closest("tr") as HTMLElement)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    expect(cells).toEqual(["-5", "-2"]);
  });

  it("shows walk-forward results in a separate retrospective section", async () => {
    renderView();
    await loaded();
    const wf = await screen.findByRole("region", { name: "Walk-forward check (retrospective)" });
    expect(await within(wf).findByText(/not the live evaluation of saved forecasts/)).toBeTruthy();
    expect(within(wf).getByText(/walk-forward \(retrospective\), not live saved forecasts/)).toBeTruthy();
    expect(await within(wf).findByRole("rowheader", { name: "Finish time" })).toBeTruthy();
    const live = screen.getByRole("region", { name: "Live forecast evaluation" });
    expect(live.contains(wf)).toBe(false);
    expect(within(live).queryByText(/Walk-forward/i)).toBeNull();
    expect(cellsOf(wf, "Finish time")[6]).toBe("Baseline forecast has the lower error");
  });
});


describe("History chart presentation", () => {
  it("orders runs numerically by completion sequence in the selection, trend table and category series", async () => {
    routes["GET /api/history"] = () => ok({ ...history, runs: [
      run("r1", 12, "interactive", 120, 470),
      run("r2", 18, "interactive", 150, 490),
      run("r3", 6, "interactive", 130, 480),
    ] });
    renderView();
    await loaded();
    const select = screen.getByRole("region", { name: "Select runs" });
    expect(within(select).getAllByRole("rowheader").map(x => x.textContent)).toEqual(["#6", "#12", "#18"]);
    const trends = screen.getByRole("region", { name: "Affected packages per run" });
    fireEvent.click(within(trends).getByRole("button", { name: "Show table" }));
    expect(within(trends).getAllByRole("rowheader").map(x => x.textContent)).toEqual(["#6", "#12", "#18"]);
    const cats = await screen.findByRole("region", { name: "Recorded affected packages by category" });
    fireEvent.click(within(cats).getByRole("button", { name: "Show table" }));
    expect(within(cats).getAllByRole("columnheader").map(x => x.textContent)).toEqual([
      "category", "Run #6 (affected packages)", "Run #12 (affected packages)", "Run #18 (affected packages)",
    ]);
  });

  it("separates recorded category counts from the next-plan forecast without changing either set of values", async () => {
    routes["GET /api/runs"] = () => ok({ runs: [{ state: "planned", plan_id: "p1" }] });
    routes["GET /api/plans/p1"] = () => ok({ forecasts: [{ method: "baseline", status: "available", categories: [
      { category: 1, share: .6, expected_count: 76.24 }, { category: 2, share: .4, expected_count: 23.76 },
    ] }] });
    renderView();
    await loaded();
    const recorded = await screen.findByRole("region", { name: "Recorded affected packages by category" });
    expect(recorded.textContent).not.toContain("Expected in next plan");
    const forecast = await screen.findByRole("region", { name: "Forecast affected packages for the next plan" });
    fireEvent.click(within(forecast).getByRole("button", { name: "Show table" }));
    expect(within(forecast).getByRole("cell", { name: "76.2" })).toBeTruthy();
    expect(within(forecast).getByRole("cell", { name: "23.8" })).toBeTruthy();
    fireEvent.click(within(recorded).getByRole("button", { name: "Show table" }));
    expect(within(recorded).getAllByRole("cell").map(x => x.textContent)).toContain("70");
    expect(calls.every(c => c.startsWith("GET "))).toBe(true);
  });
});
