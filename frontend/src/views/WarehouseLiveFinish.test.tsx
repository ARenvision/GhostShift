// Warehouse banner with the real LiveFloorRun: paused "Finish shift now" resumes first, then finishes
// (the Backend allows /finish only while running). Only the SSE controller and the canvas are stand-ins.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { PlannerProvider } from "../state/plannerContext";
import { WarehouseView } from "./WarehouseView";

vi.mock("../live/useLivePlayback", async (orig) => {
  const actual = await orig<typeof import("../live/useLivePlayback")>();
  return {
    ...actual,
    useLivePlayback: () => ({
      view: { ...actual.EMPTY_VIEW, runId: "run-1", ready: true, runState: "paused", speed: 1 },
      // The real controller runs the callback inside its queue; here it runs directly and returns its promise.
      finish: (fn: () => Promise<unknown>) => fn().then(() => undefined),
      reconcileNow: () => Promise.resolve(),
      idle: () => Promise.resolve(),
    }),
  };
});
vi.mock("../components/ConveyorCanvas", async (orig) => {
  const actual = await orig<typeof import("../components/ConveyorCanvas")>();
  return { ...actual, ConveyorCanvas: () => <div data-testid="conveyor" /> };
});
vi.mock("./PlanningPanel", () => ({ PlanningPanel: () => <p>Plan summary</p> }));

const config = {
  engine_version: "x",
  scenario: { package_count: 5000, line_interval_ticks: 48 },
  history_window: { min: 5, max: 20 },
  error_categories: {},
  distributions_text: [],
  labor_label: "modeled assigned employee-hours",
};
const runView = (state: string) => ({ run_id: "run-1", plan_id: "plan-1", state });

let calls: string[];
let resumeGate: Promise<void>;
let releaseResume: () => void;
let resumeFails: boolean;

beforeEach(() => {
  calls = [];
  resumeFails = false;
  resumeGate = new Promise<void>((r) => (releaseResume = r));
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = String(input).split("?")[0]!;
    calls.push(`${method} ${path}`);
    const json = (body: unknown, ok = true) =>
      ({ ok, status: ok ? 200 : 500, statusText: "", json: async () => body }) as Response;
    if (path === "/api/runs/run-1/resume") {
      await resumeGate;
      calls.push("resume resolved");
      return resumeFails ? json({ code: "INTERNAL", message: "resume failed", details: {} }, false) : json(runView("running"));
    }
    if (path === "/api/runs/run-1/finish") return json(runView("completed"));
    if (path === "/api/config") return json(config);
    if (path === "/api/runs/active") return json(runView("paused"));
    if (path === "/api/runs") return json({ runs: [] });
    if (path === "/api/runs/run-1") return json(runView("paused"));
    return json({ code: "NOT_FOUND", message: "no route", details: {} }, false);
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function renderPaused() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PlannerProvider>
        <MemoryRouter initialEntries={["/warehouse"]}>
          <WarehouseView />
        </MemoryRouter>
      </PlannerProvider>
    </QueryClientProvider>,
  );
  return await screen.findByRole("button", { name: "Finish shift now" });
}
const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 30))));
const posts = () => calls.filter((c) => c.startsWith("POST "));

describe("paused banner Finish shift now", () => {
  it("sends /resume, and /finish only after the resume promise resolves", async () => {
    const finish = await renderPaused();
    fireEvent.click(finish);
    await waitFor(() => expect(posts()).toEqual(["POST /api/runs/run-1/resume"]));
    await settle();
    expect(calls).not.toContain("POST /api/runs/run-1/finish");
    releaseResume();
    await waitFor(() => expect(posts()).toEqual(["POST /api/runs/run-1/resume", "POST /api/runs/run-1/finish"]));
    expect(calls.indexOf("resume resolved")).toBeLessThan(calls.indexOf("POST /api/runs/run-1/finish"));
  });

  it("a double click sends exactly one resume and one finish and disables both banner buttons meanwhile", async () => {
    const finish = await renderPaused();
    fireEvent.click(finish);
    fireEvent.click(finish);
    await waitFor(() => expect((screen.getByRole("button", { name: "Finish shift now" }) as HTMLButtonElement).disabled).toBe(true));
    expect((screen.getByRole("button", { name: "Resume shift" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Finish shift now" }));
    releaseResume();
    await waitFor(() => expect(posts()).toContain("POST /api/runs/run-1/finish"));
    await settle();
    expect(posts()).toEqual(["POST /api/runs/run-1/resume", "POST /api/runs/run-1/finish"]);
  });

  it("does not send /finish when /resume fails, and shows the error", async () => {
    resumeFails = true;
    const finish = await renderPaused();
    fireEvent.click(finish);
    releaseResume();
    expect(await screen.findByRole("alert")).toBeTruthy();
    await settle();
    expect(posts()).toEqual(["POST /api/runs/run-1/resume"]);
  });

  it("leaves the banner Resume shift as the only primary action (toolbar Resume is not btn-primary)", async () => {
    await renderPaused();
    expect(screen.getByRole("button", { name: "Resume shift" }).className).toContain("btn-primary");
    const toolbarResume = screen.getByRole("button", { name: "Resume" });
    expect(toolbarResume.className).not.toContain("btn-primary");
  });
});
