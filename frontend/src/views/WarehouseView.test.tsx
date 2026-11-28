import { useEffect, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { AppRoutes } from "../App";
import { PlannerProvider, usePlanner } from "../state/plannerContext";
import { WarehouseView, deriveWarehouseState } from "./WarehouseView";

// Tests that need the real step-1 panel set this flag (vi.mock factories may only reference `vi.hoisted` values).
const realPanel = vi.hoisted(() => ({ on: false }));
// State and spies for the LiveFloorRun stand-in, which calls the `banner` render prop like the real component.
const live = vi.hoisted(() => ({ runState: "completed", onResume: vi.fn(), onFinish: vi.fn() }));

// LiveFloorRun and PlanningPanel have their own tests; here they are light stand-ins so the page-state
// logic is tested without canvas, SSE, or forecast requests.
vi.mock("./LiveFloorView", async (orig) => {
  const actual = await orig<typeof import("./LiveFloorView")>();
  return {
    ...actual,
    LiveFloorRun: ({
      runId,
      endedActions,
      banner,
    }: {
      runId: string;
      endedActions?: ReactNode;
      banner?: (ctx: { runState: string; busy: boolean; onResume: () => void; onFinish: () => void }) => ReactNode;
    }) => (
      <div data-testid="live-run">
        {banner?.({ runState: live.runState, busy: false, onResume: live.onResume, onFinish: live.onFinish })}
        <span>Run {runId}</span>
        {endedActions}
      </div>
    ),
  };
});
vi.mock("./PlanningPanel", async (orig) => {
  const actual = await orig<typeof import("./PlanningPanel")>();
  return {
    ...actual,
    PlanningPanel: (props: { summary?: boolean; onStarted?: (runId: string) => void }) => {
      const { summary } = props;
      const p = usePlanner();
      if (summary) return <p>Plan summary</p>;
      if (realPanel.on) return <actual.PlanningPanel {...props} />;
      return (
        <input
          aria-label="Draft target"
          value={p.draft?.values["defect_count"] ?? ""}
          onChange={(e) => p.setDraft({ basis: "entered", values: { defect_count: e.target.value } })}
        />
      );
    },
  };
});

const config = {
  engine_version: "x",
  scenario: { package_count: 5000 },
  history_window: { min: 5, max: 20 },
  error_categories: {},
  distributions_text: [],
  labor_label: "modeled assigned employee-hours",
};

let calls: string[];
let runs: Record<string, unknown>;
let activeRun: unknown;
let plannedRuns: unknown[];

function stubFetch() {
  calls = [];
  runs = {};
  activeRun = null;
  plannedRuns = [];
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = String(input).split("?")[0]!;
    calls.push(`${method} ${path}`);
    let body: unknown = { code: "NOT_FOUND", message: "no route", details: {} };
    let ok = false;
    if (path === "/api/config") [body, ok] = [config, true];
    else if (path === "/api/runs/active") [body, ok] = [activeRun, true];
    else if (path === "/api/history")
      [body, ok] = [{ window_length: 10, used_count: 5, run_ids: [], runs: [] }, true];
    else if (path === "/api/runs") [body, ok] = [{ runs: plannedRuns }, true];
    else if (path.startsWith("/api/runs/") && runs[path.slice("/api/runs/".length)])
      [body, ok] = [runs[path.slice("/api/runs/".length)], true];
    else if (path === "/api/workspace")
      [body, ok] = [
        {
          current: { plans: 0, runs: 0, completed_runs: 0, planned_runs: 0 },
          active_run: null,
          can_switch: true,
          blocked_reason: null,
          archives: [],
        },
        true,
      ];
    return { ok, status: ok ? 200 : 404, statusText: "", json: async () => body } as Response;
  });
}

function qcWrap(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

afterEach(() => {
  realPanel.on = false;
  live.runState = "completed";
  live.onResume.mockClear();
  live.onFinish.mockClear();
  cleanup();
  vi.unstubAllGlobals();
});

describe("deriveWarehouseState", () => {
  const base = { hasActiveRun: false, panelOpen: false, hasPlannedRun: false, rememberedEnded: false };
  it("derives each page state with the documented precedence", () => {
    expect(deriveWarehouseState(base)).toBe("idle");
    expect(deriveWarehouseState({ ...base, rememberedEnded: true })).toBe("completed");
    expect(deriveWarehouseState({ ...base, rememberedEnded: true, hasPlannedRun: true })).toBe("ready");
    expect(deriveWarehouseState({ ...base, hasPlannedRun: true, panelOpen: true })).toBe("planning");
    expect(deriveWarehouseState({ ...base, panelOpen: true, hasActiveRun: true })).toBe("running");
  });
});

describe("Warehouse page", () => {
  it("shows the idle preview with Plan a shift and issues only GET requests", async () => {
    stubFetch();
    render(
      qcWrap(
        <PlannerProvider>
          <MemoryRouter>
            <WarehouseView />
          </MemoryRouter>
        </PlannerProvider>,
      ),
    );
    expect(await screen.findByText("Idle preview")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "No shift is planned" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Plan a shift" })).toBeTruthy();
    await waitFor(() => expect(calls).toContain("GET /api/config"));
    expect(calls.every((c) => c.startsWith("GET "))).toBe(true);
  });
});

describe("App routes", () => {
  function app(initial: string) {
    stubFetch();
    return render(
      qcWrap(
        <MemoryRouter initialEntries={[initial]}>
          <AppRoutes />
        </MemoryRouter>,
      ),
    );
  }

  it("orders the navigation Warehouse, Results, History, How to use", () => {
    app("/warehouse");
    const nav = screen.getByRole("navigation", { name: "Views" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "Warehouse",
      "Results",
      "History",
      "How to use",
    ]);
  });

  it.each(["/planning", "/live"])("redirects %s to the Warehouse", async (path) => {
    app(path);
    expect(await screen.findByRole("region", { name: "Warehouse" })).toBeTruthy();
  });

  it("keeps the open panel and typed draft across a visit to the guide", async () => {
    app("/warehouse");
    fireEvent.click(await screen.findByRole("button", { name: "Plan a shift" }));
    fireEvent.change(await screen.findByLabelText("Draft target"), { target: { value: "150" } });
    const nav = screen.getByRole("navigation", { name: "Views" });
    fireEvent.click(within(nav).getByRole("link", { name: "How to use" }));
    expect(await screen.findByRole("heading", { name: "How to use GhostShift" })).toBeTruthy();
    fireEvent.click(within(nav).getByRole("link", { name: "Warehouse" }));
    const input = (await screen.findByLabelText("Draft target")) as HTMLInputElement;
    expect(input.value).toBe("150");
  });
});

describe("Completed remembered run", () => {
  function Seed() {
    const p = usePlanner();
    const { setRememberedRunId, rememberedRunId } = p;
    useEffect(() => {
      if (rememberedRunId === null) setRememberedRunId("run-1");
    }, [rememberedRunId, setRememberedRunId]);
    return null;
  }

  it("survives /guide to /warehouse and offers Plan next shift", async () => {
    stubFetch();
    runs["run-1"] = { run_id: "run-1", state: "completed", plan_id: "plan-1" };
    render(
      qcWrap(
        <PlannerProvider>
          <Seed />
          <MemoryRouter initialEntries={["/warehouse"]}>
            <Routes>
              <Route path="/warehouse" element={<WarehouseView />} />
              <Route path="/guide" element={<Link to="/warehouse">back</Link>} />
            </Routes>
            <Link to="/guide">guide</Link>
          </MemoryRouter>
        </PlannerProvider>,
      ),
    );
    expect(await screen.findByRole("button", { name: "Plan next shift" })).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: "guide" }));
    fireEvent.click(await screen.findByRole("link", { name: "back" }));
    expect(await screen.findByRole("button", { name: "Plan next shift" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "View results" }).getAttribute("href")).toBe("/results/run-1");
  });

  it("shows View results and Plan next shift; Plan next shift opens step 1 with Baseline and issues no POST", async () => {
    realPanel.on = true;
    stubFetch();
    runs["run-1"] = { run_id: "run-1", state: "completed", plan_id: "plan-1" };
    render(
      qcWrap(
        <PlannerProvider>
          <Seed />
          <MemoryRouter initialEntries={["/warehouse"]}>
            <WarehouseView />
          </MemoryRouter>
        </PlannerProvider>,
      ),
    );
    expect(await screen.findByRole("link", { name: "View results" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Plan next shift" }));
    expect(await screen.findByText("Step 1 of 3: Choose targets")).toBeTruthy();
    const baseline = (await screen.findByRole("radio", { name: /Use Baseline forecast/ })) as HTMLInputElement;
    expect(baseline.checked).toBe(true);
    expect(calls.some((c) => c.startsWith("POST "))).toBe(false);
  });
});

describe("Warehouse banner", () => {
  function renderPage() {
    return render(
      qcWrap(
        <PlannerProvider>
          <MemoryRouter initialEntries={["/warehouse"]}>
            <WarehouseView />
          </MemoryRouter>
        </PlannerProvider>,
      ),
    );
  }

  it("paused: explains the state and offers Resume shift and Finish shift now", async () => {
    stubFetch();
    activeRun = { run_id: "run-1", plan_id: "plan-1", state: "paused" };
    live.runState = "paused";
    renderPage();
    expect(await screen.findByRole("heading", { name: "You have a paused shift" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Resume shift" }));
    expect(live.onResume).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Finish shift now" }));
    expect(live.onFinish).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("link", { name: "What do these do?" }).getAttribute("href")).toBe("/guide#operating");
    expect(screen.getByText("Saved plan for this shift")).toBeTruthy();
  });

  it("running: shows Shift in progress without a Plan button", async () => {
    stubFetch();
    activeRun = { run_id: "run-1", plan_id: "plan-1", state: "running" };
    live.runState = "running";
    renderPage();
    expect(await screen.findByRole("heading", { name: "Shift in progress" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /plan/i })).toBeNull();
  });

  it("ready: shows Your plan is saved above the panel", async () => {
    stubFetch();
    plannedRuns = [{ run_id: "run-2", state: "planned", plan_id: "plan-2" }];
    renderPage();
    expect(await screen.findByRole("heading", { name: "Your plan is saved" })).toBeTruthy();
    expect(screen.getByLabelText("Draft target")).toBeTruthy();
  });
});


describe("Workspace access on Warehouse", () => {
  function renderWarehouse() {
    return render(qcWrap(<PlannerProvider><MemoryRouter><WarehouseView /></MemoryRouter></PlannerProvider>));
  }

  it("makes Start fresh / Restore directly reachable and keeps opening and cancellation read-only", async () => {
    stubFetch();renderWarehouse();
    const toggle = await screen.findByRole("button", { name: "Start fresh / Restore" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    const panel = await screen.findByRole("complementary", { name: "Start fresh and restore" });
    const fresh = await within(panel).findByRole("button", { name: "Start fresh", exact: true });
    await waitFor(() => expect((fresh as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(fresh);
    const confirmation = await within(panel).findByRole("group", { name: "Confirm workspace change" });
    expect(confirmation.textContent).toContain("archived first");
    fireEvent.click(within(confirmation).getByRole("button", { name: "Cancel", exact: true }));
    fireEvent.click(within(panel).getByRole("button", { name: "Close workspace controls" }));
    expect(screen.queryByRole("complementary", { name: "Start fresh and restore" })).toBeNull();
    expect(calls.every(c => c.startsWith("GET "))).toBe(true);
  });

  it("keeps the shortcut visible on a paused shift but prevents resetting it", async () => {
    stubFetch();activeRun = { run_id: "run-1", plan_id: "plan-1", state: "paused" };live.runState = "paused";
    const previous = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
      if (String(input).split("?")[0] === "/api/workspace") {
        calls.push("GET /api/workspace");
        return { ok: true, status: 200, json: async () => ({ current: {plans:1,runs:1,completed_runs:0,planned_runs:0}, archives:[], can_switch:false, blocked_reason:"A run is paused." }) } as Response;
      }
      return previous(input, init);
    });
    renderWarehouse();
    fireEvent.click(await screen.findByRole("button", { name: "Start fresh / Restore" }));
    await screen.findByText(/must first finish or be cancelled/);
    expect((screen.getByRole("button", { name: "Start fresh", exact: true }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.every(c => c.startsWith("GET "))).toBe(true);
  });

  it("resets a draft and closes the panel after a confirmed switch on the Warehouse route", async () => {
    stubFetch();
    const previous = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
      if (init?.method === "POST" && String(input) === "/api/workspace/fresh") {
        calls.push("POST /api/workspace/fresh");
        return {ok:true,status:200,json:async()=>({archived:null,current:{plans:0,runs:0,completed_runs:0,planned_runs:0}})} as Response;
      }
      return previous(input, init);
    });
    render(qcWrap(<MemoryRouter initialEntries={["/warehouse"]}><AppRoutes /></MemoryRouter>));
    fireEvent.click(await screen.findByRole("button", { name: "Plan a shift", exact: true }));
    fireEvent.change(screen.getByRole("textbox", { name: "Draft target" }), { target: { value: "77" } });
    fireEvent.click(screen.getByRole("button", { name: "Start fresh / Restore" }));
    const fresh = await screen.findByRole("button", { name: "Start fresh", exact: true });
    await waitFor(() => expect((fresh as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(fresh);
    fireEvent.click(await screen.findByRole("button", { name: "Confirm start fresh" }));
    await screen.findByRole("heading", { name: "No shift is planned" });
    expect(screen.queryByRole("textbox", { name: "Draft target" })).toBeNull();
    expect(screen.queryByRole("complementary", { name: "Start fresh and restore" })).toBeNull();
    expect(calls.filter(c => c.startsWith("POST "))).toEqual(["POST /api/workspace/fresh"]);
  });
});
