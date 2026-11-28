import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { PlanningPanel } from "./PlanningPanel";
import { PlannerProvider } from "../state/plannerContext";
import type { ConfigResponse, Forecast, HistoryResponse, Plan, RunView } from "../api/types";
import { IDEAL_LINE_TICKS, SHIFT_TICKS } from "../units";

type Reply = { status: number; body: unknown };
let routes: Record<string, () => Reply>;
let calls: string[];
let started: string[] = [];

function installFetch() {
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = String(input).split("?")[0];
    const key = `${method} ${path}`;
    calls.push(key);
    const handler = routes[key];
    const reply: Reply = handler ? handler() : { status: 404, body: { code: "NOT_FOUND", message: "no route", details: {} } };
    return {
      ok: reply.status >= 200 && reply.status < 300,
      status: reply.status,
      statusText: "",
      json: async () => reply.body,
    } as Response;
  });
}

const OUTCOMES = ["defect_count", "correction_effort_min", "full_stop_min", "slowdown_loss_min", "finish_min"];
const targets = { defect_count: 150, correction_effort_min: 450, full_stop_min: 20, slowdown_loss_min: 5, finish_min: 480 };

const config: ConfigResponse = {
  engine_version: "1.0.0",
  scenario: {
    name: "normal",
    package_count: 5000,
    line_interval_ticks: 48,
    line_operators: 2,
    correction_workers: 1,
    shift_ticks: SHIFT_TICKS,
    ideal_line_ticks: IDEAL_LINE_TICKS,
    ticks_per_second: 10,
    slowdown_speed: [1, 2],
  },
  history_window: { min: 5, max: 20 },
  forecast_requirements: { baseline_min_runs: 1, neural_min_runs: 5 },
  error_categories: { "1": "Incorrect shipping label" },
  distributions_text: ["Affected package count is uniform on 100 to 200."],
  labor_label: "modeled assigned employee-hours",
};

function forecast(method: string, over: Partial<Forecast> = {}): Forecast {
  return {
    id: `f-${method}`,
    method,
    status: "available",
    unavailable_reason: null,
    fallback_identity: null,
    warnings: [],
    training_example_count: method === "neural" ? 9 : null,
    values: OUTCOMES.map((outcome) => ({
      outcome,
      raw_value: 10,
      adjusted_value: 10,
      unit: outcome === "defect_count" ? "count" : "minutes",
      adjustments: [],
    })),
    categories: [],
    ...over,
  };
}

function plan(over: Partial<Plan> = {}): Plan {
  return {
    plan_id: "p1",
    run_id: "r1",
    run_state: "planned",
    window_length: 10,
    eligible_count: 7,
    history_run_ids: [],
    forecast_fingerprint: "fp",
    basis: "entered",
    target_values: targets,
    initial_basis: "entered",
    initial_target_values: targets,
    changes: [],
    forecasts: [forecast("neural"), forecast("baseline")],
    stale: false,
    frozen: false,
    created_at: "2025-01-01T00:00:00Z",
    ...over,
  };
}

function history(over: Partial<HistoryResponse> = {}): HistoryResponse {
  return { window_length: 10, used_count: 7, run_ids: [], runs: [], ...over };
}

const plannedRun = {
  run_id: "r1",
  plan_id: "p1",
  origin: "interactive",
  state: "planned",
  playback_speed: 1,
  created_at: "2025-01-01T00:00:00Z",
  started_at: null,
  completed_at: null,
  ended_at: null,
};

function activeRunView(): RunView {
  return { ...plannedRun, run_id: "r-active", plan_id: "p-other", state: "running", snapshot: null };
}

function setup(planBody: () => Plan = () => plan(), extra: Record<string, () => Reply> = {}) {
  routes = {
    "GET /api/config": () => ({ status: 200, body: config }),
    "GET /api/history": () => ({ status: 200, body: history() }),
    "GET /api/runs": () => ({ status: 200, body: { runs: [plannedRun] } }),
    "GET /api/runs/active": () => ({ status: 200, body: null }),
    "GET /api/plans/p1": () => ({ status: 200, body: planBody() }),
    "GET /api/evaluation": () => ({
      status: 200,
      body: { basis: "bounded", primary: true, label: "", target_run_ids: [], n_scored: 12, small_sample: false, experimental: false, outcomes: {} },
    }),
    ...extra,
  };
  calls = [];
  started = [];
  installFetch();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route
            path="/"
            element={
              <PlannerProvider>
                <PlanningPanel onStarted={(id) => started.push(id)} />
              </PlannerProvider>
            }
          />
          <Route path="/live" element={<p>LIVE FLOOR PAGE</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const startButton = () => screen.getByRole("button", { name: /Start shift|Starting/ }) as HTMLButtonElement;

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("PlanningView", () => {
  it("disables Start while a run is active and shows its status", async () => {
    setup(() => plan(), { "GET /api/runs/active": () => ({ status: 200, body: activeRunView() }) });
    await screen.findByText(/Active run status: running/);
    expect(startButton().getAttribute("aria-disabled")).toBe("true");
    expect(startButton().disabled).toBe(true);
    expect(screen.getByText(/An Active_Run already exists/)).toBeTruthy();
  });

  it("shows the stale banner, offers refresh, and blocks Start", async () => {
    setup(() => plan({ stale: true }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("out of date");
    expect(startButton().getAttribute("aria-disabled")).toBe("true");
    routes["POST /api/plans/p1/refresh"] = () => ({ status: 201, body: plan({ plan_id: "p2", stale: false }) });
    routes["GET /api/plans/p2"] = () => ({ status: 200, body: plan({ plan_id: "p2" }) });
    fireEvent.click(screen.getByRole("button", { name: "Refresh forecast" }));
    await waitFor(() => expect(calls).toContain("POST /api/plans/p1/refresh"));
  });

  it("makes frozen inputs read-only and shows the original targets", async () => {
    setup(() => plan({ frozen: true, run_state: "running", target_values: { ...targets, finish_min: 999 } }));
    await screen.findByText(/Frozen: the run has started/);
    const inputs = screen.getAllByRole("spinbutton") as HTMLInputElement[];
    expect(inputs).toHaveLength(5);
    for (const i of inputs) expect(i.readOnly).toBe(true);
    expect(inputs.map((i) => i.value)).toContain("480");
    expect(inputs.map((i) => i.value)).not.toContain("999");
    expect(screen.queryByRole("button", { name: "Save targets" })).toBeNull();
    expect(startButton().getAttribute("aria-disabled")).toBe("true");
  });

  it("explains PLAN_FROZEN and reloads the plan", async () => {
    let frozen = false;
    setup(() => (frozen ? plan({ frozen: true, run_state: "running" }) : plan()));
    const save = await screen.findByRole("button", { name: "Save targets" });
    const before = calls.filter((c) => c === "GET /api/plans/p1").length;
    routes["POST /api/plans/p1/changes"] = () => {
      frozen = true;
      return { status: 409, body: { code: "PLAN_FROZEN", message: "frozen", details: {} } };
    };
    fireEvent.click(save);
    await screen.findByText(/already started, so its targets can no longer be changed/);
    await waitFor(() => expect(calls.filter((c) => c === "GET /api/plans/p1").length).toBeGreaterThan(before));
    await waitFor(() => expect((screen.getAllByRole("spinbutton")[0] as HTMLInputElement).readOnly).toBe(true));
  });

  it("shows 'Using m of N comparable runs' and labels generated runs", async () => {
    const row = { t_line_ticks: 1, t_finish_ticks: 2, correction_effort_min: 1, full_stop_min: 1, slowdown_loss_min: 1 };
    setup(() => plan(), {
      "GET /api/history": () => ({
        status: 200,
        body: history({
          used_count: 7,
          window_length: 10,
          run_ids: ["a", "b"],
          runs: [
            { ...row, run_id: "a", origin: "generated", completion_seq: 1, defect_count: 120, finish_min: 410, interruption_count: 0 },
            { ...row, run_id: "b", origin: "interactive", completion_seq: 2, defect_count: 130, finish_min: 420, interruption_count: 1 },
          ],
        }),
      }),
    });
    await screen.findByText("Using 7 of 10 comparable runs");
    expect(screen.getByText("simulation run (generated)")).toBeTruthy();
    expect(screen.getByText("interactive run")).toBeTruthy();
  });

  it("shows the unavailable neural state with the reason", async () => {
    setup(() =>
      plan({
        forecasts: [
          forecast("neural", { status: "unavailable", unavailable_reason: "insufficient_history", values: [], training_example_count: null }),
          forecast("baseline"),
        ],
      }),
    );
    const card = await screen.findByRole("region", { name: "Neural forecast" });
    expect(within(card).getByText(/Unavailable:/)).toBeTruthy();
    expect(card.textContent).toContain("not enough comparable history");
    expect(card.textContent).not.toMatch(/at least 5/);
    expect(within(screen.getByRole("region", { name: "Baseline forecast" })).queryByText(/Unavailable:/)).toBeNull();
  });

  it("shows the small-sample and experimental notices and forecast warnings", async () => {
    setup(
      () => plan({ forecasts: [forecast("neural", { warnings: ["ConvergenceWarning: max_iter reached"] }), forecast("baseline")] }),
      {
        "GET /api/evaluation": () => ({
          status: 200,
          body: { basis: "bounded", primary: true, label: "", target_run_ids: [], n_scored: 4, small_sample: true, experimental: true, outcomes: {} },
        }),
      },
    );
    const card = await screen.findByRole("region", { name: "Neural forecast" });
    await within(card).findByText(/Small sample: only 4 completed runs/);
    expect(within(card).getByText(/Experimental/)).toBeTruthy();
    expect(within(card).getByText(/ConvergenceWarning: max_iter reached/)).toBeTruthy();
    expect(within(card).getByText("Training examples: 9")).toBeTruthy();
  });

  it("uses affected packages wording and shows 'failed' only as the Run_State label", async () => {
    const row = { t_line_ticks: 1, t_finish_ticks: 2, correction_effort_min: 1, full_stop_min: 1, slowdown_loss_min: 1 };
    setup(() => plan({ frozen: true, run_state: "failed" }), {
      "GET /api/history": () => ({
        status: 200,
        body: history({
          run_ids: ["a"],
          runs: [{ ...row, run_id: "a", origin: "interactive", completion_seq: 1, defect_count: 120, finish_min: 410, interruption_count: 0 }],
        }),
      }),
    });
    await screen.findByText(/Run status: failed\./);
    expect(screen.getAllByText(/Affected packages/).length).toBeGreaterThan(0);
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/defect/i);
    expect(text.replace("Run status: failed.", "")).not.toMatch(/failed/i);
  });

  it("starts the run and navigates to the Live Floor", async () => {
    setup();
    routes["POST /api/runs/r1/start"] = () => ({ status: 200, body: { ...plannedRun, state: "running", snapshot: null } });
    routes["POST /api/runs/r1/playback"] = () => ({ status: 200, body: { ...plannedRun, playback_speed: 500 } });
    await screen.findByText(/Ready to start/);
    // Requirement 30.4: the default start speed is the explicitly labeled Demo speed.
    expect(startButton().textContent).toBe("Start shift");
    expect(screen.getByText(/Selected speed: .*500/)).toBeTruthy();
    expect(startButton().getAttribute("aria-disabled")).toBe("false");
    fireEvent.click(startButton());
    await waitFor(() => expect(started).toEqual(["r1"]));
    expect(calls.indexOf("POST /api/runs/r1/playback")).toBeGreaterThanOrEqual(0);
    expect(calls.indexOf("POST /api/runs/r1/playback")).toBeLessThan(calls.indexOf("POST /api/runs/r1/start"));
  });
});

describe("PlanningView first run and target provenance", () => {
  function setupNoPlan(used: number) {
    return setup(() => plan(), {
      "GET /api/runs": () => ({ status: 200, body: { runs: [] } }),
      "GET /api/history": () => ({ status: 200, body: history({ used_count: used, window_length: 5 }) }),
    });
  }
  const radio = (name: RegExp) => screen.getByRole("radio", { name }) as HTMLInputElement;

  it("selects entered targets and explains why when there is no comparable history", async () => {
    setupNoPlan(0);
    const note = await screen.findByText(/No comparable runs are stored yet/);
    expect(note.textContent).toMatch(/Targets must be supplied to start the first simulation/);
    expect(note.textContent).toMatch(/Baseline forecast becomes available after 1 completed comparable run/);
    expect(radio(/Use entered targets/).checked).toBe(true);
    expect(radio(/Use Baseline forecast/).disabled).toBe(true);
    expect(radio(/Use Neural forecast/).disabled).toBe(true);
    expect(screen.getByText("Needs at least 1 completed comparable run.")).toBeTruthy();
    // Short statuses on the cards; the longer explanation sits in the expandable details.
    expect(screen.getByText("Needs 1 completed run")).toBeTruthy();
    expect(screen.getByText("Not available yet")).toBeTruthy();
    expect(screen.getByText("0 of 5 completed comparable runs. Complete 5 more to reach the history minimum.")).toBeTruthy();
    expect(screen.getByText("Neural needs at least 5 completed comparable runs and a successful model fit. Sufficient history does not guarantee a successful Neural fit.")).toBeTruthy();
    // The configured minimum is an eligibility threshold, never a promise of a forecast.
    expect(document.body.textContent ?? "").not.toMatch(/Neural (becomes|will be) available after/);
    const inputs = screen.getAllByRole("spinbutton") as HTMLInputElement[];
    expect(inputs).toHaveLength(5);
    for (const i of inputs) {
      expect(i.readOnly).toBe(false);
      expect(i.value).toBe("");
    }
    expect(screen.getByText("Your targets (all five are required)")).toBeTruthy();
  });

  it("validates the manual targets before sending, then sends exactly the entered values", async () => {
    setupNoPlan(0);
    let sent: unknown = null;
    const inner = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
      if (init?.method === "POST") sent = JSON.parse(String(init.body));
      return inner(input, init);
    });
    routes["POST /api/plans"] = () => ({ status: 201, body: plan() });
    const create = await screen.findByRole("button", { name: "Create plan and forecasts" });
    fireEvent.click(create);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/Missing or invalid: Affected packages, .*Finish time \(minutes\)/);
    expect(calls).not.toContain("POST /api/plans");

    const inputs = screen.getAllByRole("spinbutton") as HTMLInputElement[];
    ["150", "525", "-1", "5", "470"].forEach((v, i) => fireEvent.change(inputs[i]!, { target: { value: v } }));
    fireEvent.click(create);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/Missing or invalid: Full-stop delay \(minutes\)\./));
    expect(calls).not.toContain("POST /api/plans");

    fireEvent.change(inputs[2]!, { target: { value: "10" } });
    fireEvent.click(create);
    await waitFor(() => expect(calls).toContain("POST /api/plans"));
    expect(sent).toEqual({
      window_length: 5,
      basis: "entered",
      target_values: {
        defect_count: 150,
        correction_effort_min: 525,
        full_stop_min: 10,
        slowdown_loss_min: 5,
        finish_min: 470,
      },
    });
  });

  it("enables Baseline after one comparable run and keeps Neural disabled until five", async () => {
    setupNoPlan(1);
    await screen.findByText("Choose how to set the five targets for this shift.");
    expect(radio(/Use Baseline forecast/).disabled).toBe(false);
    expect(radio(/Use Baseline forecast/).checked).toBe(true);
    expect(radio(/Use Neural forecast/).disabled).toBe(true);
    expect(screen.queryAllByRole("spinbutton")).toHaveLength(0);
    expect(screen.getByText(/copied from the Baseline forecast\. They are a prediction/)).toBeTruthy();
    fireEvent.click(radio(/Use entered targets/));
    const inputs = screen.getAllByRole("spinbutton") as HTMLInputElement[];
    expect(inputs).toHaveLength(5);
    expect(inputs.every((i) => i.value === "")).toBe(true);
  });

  it("enables both forecasts at five comparable runs", async () => {
    setupNoPlan(5);
    await screen.findByText("Choose how to set the five targets for this shift.");
    expect(radio(/Use Baseline forecast/).disabled).toBe(false);
    expect(radio(/Use Neural forecast/).disabled).toBe(false);
  });

  it("labels script-generated and unknown-provenance targets without claiming a planner entered them", async () => {
    setup(() => plan({ target_origin: "script_generated", initial_target_origin: "script_generated", run_origin: "generated" }));
    await screen.findByText(/Script-generated targets: nominal values set by scripts\/generate_production_history\.py/);
    expect(document.body.textContent ?? "").not.toMatch(/Entered by the planner/);
    cleanup();
    setup(() => plan({ target_origin: "stored", initial_target_origin: "stored" }));
    await screen.findByText(/Targets: Stored targets\./);
    expect(document.body.textContent ?? "").not.toMatch(/Entered by the planner/);
  });

  it("labels forecast-derived targets as a prediction", async () => {
    setup(() =>
      plan({ basis: "baseline", initial_basis: "baseline", target_origin: "forecast", initial_target_origin: "forecast" }),
    );
    await screen.findByText(/Copied from the Baseline forecast, a prediction from completed runs/);
    expect(screen.getByText("Targets copied from the Baseline forecast (a prediction)")).toBeTruthy();
  });

  it("shows the simulation assumptions as fixed settings", async () => {
    setup();
    const s = await screen.findByRole("region", { name: "Fixed simulation settings" });
    expect(s.textContent).toMatch(/They are fixed and cannot be changed on this page/);
    expect(await within(s).findByText(/2 line operators and 1 correction worker/)).toBeTruthy();
    expect(within(s).getByText("Affected package count is uniform on 100 to 200.")).toBeTruthy();
  });
});

describe("PlanningView next run", () => {
  it("shows step 1 with Baseline selected and no Start before a plan exists", async () => {
    setup(() => plan(), {
      "GET /api/runs": () => ({ status: 200, body: { runs: [] } }),
      "GET /api/history": () => ({ status: 200, body: history({ used_count: 5, window_length: 5 }) }),
    });
    expect(await screen.findByText("Step 1 of 3: Choose targets")).toBeTruthy();
    expect(screen.queryByText(/Active run status|already exists/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Start shift/ })).toBeNull();
    // The radios render only after the history and comparable-run queries resolve.
    expect(((await screen.findByRole("radio", { name: /Use Baseline forecast/ })) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText("Set your own benchmarks for the shift.")).toBeTruthy();
  });
});

describe("PlanningView presentation (Requirement 31)", () => {
  const ws = (completed: number) => () => ({
    status: 200,
    body: {
      current: { plans: 0, runs: 0, completed_runs: completed, planned_runs: 0 },
      active_run: null,
      can_switch: true,
      blocked_reason: null,
      archives: [],
    },
  });

  it("shows the fixed-scenario summary line and the basis choices as radio cards with short statuses", async () => {
    setup(() => plan(), { "GET /api/workspace": ws(0) });
    const line = await screen.findByTestId("scenario-summary");
    expect(line.textContent).toBe("5,000 packages · 2 line operators + 1 correction worker · 8-hour shift");
    expect(screen.getAllByText("Available").length).toBe(2);
    expect(screen.getAllByRole("radio")).toHaveLength(3);
  });

  it("rounds read-only displayed targets without changing the stored value", async () => {
    setup(() => plan({ frozen: true, run_state: "running", initial_target_values: { ...targets, finish_min: 480.123456 } }));
    await screen.findByText(/Frozen: the run has started/);
    const values = (screen.getAllByRole("spinbutton") as HTMLInputElement[]).map((i) => i.value);
    expect(values).toContain("480.1");
    expect(values).not.toContain("480.123456");
  });
});


describe("Planning forecast explanations", () => {
  it("uses the configured Neural minimum and reports the actual comparable count beside the disabled choice", async () => {
    setup(() => plan(), {
      "GET /api/runs": () => ({ status: 200, body: { runs: [] } }),
      "GET /api/config": () => ({ status: 200, body: { ...config, forecast_requirements: { baseline_min_runs: 1, neural_min_runs: 8 } } }),
      "GET /api/history": () => ({ status: 200, body: history({ used_count: 3 }) }),
    });
    const choice = await screen.findByRole("radio", { name: /Use Neural forecast/ }) as HTMLInputElement;
    expect(choice.disabled).toBe(true);
    expect(screen.getByText("3 of 8 completed comparable runs. Complete 5 more to reach the history minimum.")).toBeTruthy();
    const help = screen.getByText("How Neural works");
    expect(help.closest("details")?.open).toBe(false);
    fireEvent.click(help);
    expect(help.closest("details")?.open).toBe(true);
    expect(screen.getByText(/Neural needs at least 8 completed comparable runs and a successful model fit/)).toBeTruthy();
    expect(calls.filter(c => c.startsWith("POST"))).toEqual([]);
  });

  it("labels sufficient pre-plan history as ready to check, not a guarantee of a fitted model", async () => {
    setup(() => plan(), {
      "GET /api/runs": () => ({ status: 200, body: { runs: [] } }),
      "GET /api/history": () => ({ status: 200, body: history({ used_count: 5 }) }),
    });
    const choice = await screen.findByRole("radio", { name: /Use Neural forecast/ }) as HTMLInputElement;
    expect(choice.disabled).toBe(false);
    expect(screen.getByText("Ready to check")).toBeTruthy();
    expect(screen.getByText("5 completed comparable runs. Creating the plan checks whether the model can fit.")).toBeTruthy();
    expect(screen.getByText("Sufficient history does not guarantee a successful Neural fit.")).toBeTruthy();
  });
});
