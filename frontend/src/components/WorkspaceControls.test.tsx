import { afterEach, describe, expect, it, vi, type Mock } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { WorkspaceControls, switchErrorText } from "./WorkspaceControls";
import { ApiError } from "../api/client";
import { PlannerProvider, usePlanner } from "../state/plannerContext";

type Reply = { status: number; body: unknown };
let routes: Record<string, () => Reply>;
let calls: string[];

const archive = {
  archive_id: "workspace-20260101T000000Z.sqlite3",
  created_at: "2026-01-01T00:00:00Z",
  size_bytes: 1000,
  plans: 3,
  runs: 4,
  completed_runs: 2,
  planned_runs: 1,
};

function workspace(over: Record<string, unknown> = {}): Reply {
  return {
    status: 200,
    body: {
      current: { plans: 1, runs: 1, completed_runs: 1, planned_runs: 0 },
      active_run: null,
      can_switch: true,
      blocked_reason: null,
      archives: [archive],
      ...over,
    },
  };
}

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>;
}

function Probe() {
  const p = usePlanner();
  return (
    <>
      <p data-testid="remembered">{p.rememberedRunId ?? "none"}</p>
      <button type="button" onClick={() => p.setRememberedRunId("run-1")}>
        remember
      </button>
    </>
  );
}

let qc: QueryClient;
let switched: Mock<() => void>;

function setup(initial = "/guide", over: Record<string, unknown> = {}) {
  calls = [];
  routes = { "GET /api/workspace": () => workspace(over) };
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(input).split("?")[0]}`;
    calls.push(key + (init?.body ? ` ${String(init.body)}` : ""));
    const h = routes[key];
    const r: Reply = h ? h() : { status: 404, body: { code: "NOT_FOUND", message: "no route", details: {} } };
    return { ok: r.status < 300, status: r.status, statusText: "", json: async () => r.body } as Response;
  });
  qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  switched = vi.fn<() => void>();
  return render(
    <QueryClientProvider client={qc}>
      <PlannerProvider>
        <MemoryRouter initialEntries={[initial]}>
          <Probe />
          <Where />
          <Routes>
            <Route path="*" element={<WorkspaceControls onSwitched={switched} />} />
          </Routes>
        </MemoryRouter>
      </PlannerProvider>
    </QueryClientProvider>,
  );
}

async function ready() {
  await screen.findByText(/Current workspace/);
  return screen.getByRole("button", { name: "Start fresh" });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Workspace controls", () => {
  it("asks for confirmation before Start fresh and can be cancelled", async () => {
    setup();
    fireEvent.click(await ready());
    const box = await screen.findByRole("group", { name: "Confirm workspace change" });
    expect(box.textContent).toMatch(/archived first/);
    expect(box.textContent).toMatch(/plans, runs, forecasts, and evaluation history are cleared/);
    expect(box.textContent).toMatch(/fixed\s+scenario, settings, and artwork are kept/);
    expect(calls.some((c) => c.startsWith("POST /api/workspace"))).toBe(false);
    fireEvent.click(within(box).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("group", { name: "Confirm workspace change" })).toBeNull();
    expect(calls.some((c) => c.startsWith("POST /api/workspace"))).toBe(false);
  });

  it("lists archives with counts and confirms before restoring", async () => {
    setup();
    await ready();
    const list = screen.getByRole("list", { name: "Archives" });
    expect(list.textContent).toMatch(/3 plans, 4 runs, 2 completed/);
    fireEvent.click(within(list).getByRole("button", { name: /Restore archive from/ }));
    const box = await screen.findByRole("group", { name: "Confirm workspace change" });
    expect(box.textContent).toMatch(/current workspace is archived first/);
    expect(calls.some((c) => c.startsWith("POST /api/workspace/restore"))).toBe(false);
    routes["POST /api/workspace/restore"] = () => ({
      status: 200,
      body: { archived: archive, current: archive, restored: archive },
    });
    fireEvent.click(within(box).getByRole("button", { name: "Confirm restore" }));
    await waitFor(() =>
      expect(calls).toContain(`POST /api/workspace/restore {"archive_id":"${archive.archive_id}"}`),
    );
    await waitFor(() => expect(switched).toHaveBeenCalledTimes(1));
  });

  it("disables switching and explains why while a run is running or paused", async () => {
    setup("/guide", { can_switch: false, blocked_reason: "A run is running." });
    const note = await screen.findByText(/must first finish or be cancelled/);
    expect(note.textContent).toMatch(/A run is running\./);
    expect((screen.getByRole("button", { name: "Start fresh" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: /Restore archive from/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("names the failed step when the switch fails", async () => {
    setup();
    fireEvent.click(await ready());
    routes["POST /api/workspace/fresh"] = () => ({
      status: 500,
      body: { code: "WORKSPACE_ARCHIVE_FAILED", message: "Archive copy failed.", details: { step: "verification" } },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Confirm start fresh" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/verification step failed/);
    expect(switched).not.toHaveBeenCalled();
    expect(screen.getByTestId("where").textContent).toBe("/guide");
  });

  it("shows a pending state, then clears the cache, resets the planner and goes to the Warehouse", async () => {
    setup("/guide");
    qc.setQueryData(["plan", "old"], { plan_id: "old" });
    fireEvent.click(screen.getByRole("button", { name: "remember" }));
    expect(screen.getByTestId("remembered").textContent).toBe("run-1");
    const clear = vi.spyOn(qc, "clear");
    fireEvent.click(await ready());
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => (release = r));
    const inner = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
      if (init?.method === "POST") await gate;
      return inner(input, init);
    });
    routes["POST /api/workspace/fresh"] = () => ({
      status: 200,
      body: { archived: archive, current: { plans: 0, runs: 0, completed_runs: 0, planned_runs: 0 } },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Confirm start fresh" }));
    await screen.findByText(/Switching workspace/);
    expect((screen.getByRole("button", { name: "Cancel" }) as HTMLButtonElement).disabled).toBe(true);
    release();
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/warehouse"));
    expect(clear).toHaveBeenCalled();
    expect(qc.getQueryData(["plan", "old"])).toBeUndefined();
    expect(screen.getByTestId("remembered").textContent).toBe("none");
    expect(switched).toHaveBeenCalledTimes(1);
  });
});

describe("switchErrorText", () => {
  it("falls back to the code when no step is given", () => {
    expect(switchErrorText(new ApiError(409, "WORKSPACE_BUSY", "A run is active.", {}))).toBe(
      "WORKSPACE_BUSY: A run is active.",
    );
  });
});
