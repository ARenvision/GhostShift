import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { PlannerProvider } from "../state/plannerContext";
import { GuideView } from "./GuideView";

const config = {
  engine_version: "x",
  scenario: { package_count: 5000 },
  history_window: { min: 5, max: 20 },
  forecast_requirements: { baseline_min_runs: 1, neural_min_runs: 7 },
  error_categories: { "1": "Incorrect shipping label", "2": "Damaged box" },
  distributions_text: [],
  labor_label: "modeled assigned employee-hours",
};

function setup() {
  vi.stubGlobal("fetch", async (input: string) => {
    const path = String(input).split("?")[0];
    const body =
      path === "/api/config"
        ? config
        : path === "/api/workspace"
          ? {
              current: { plans: 1, runs: 1, completed_runs: 1, planned_runs: 0 },
              active_run: null,
              can_switch: true,
              blocked_reason: null,
              archives: [],
            }
          : { code: "NOT_FOUND", message: "no route", details: {} };
    return { ok: path === "/api/config" || path === "/api/workspace", status: 200, statusText: "", json: async () => body } as Response;
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PlannerProvider>
        <MemoryRouter>
          <GuideView onSwitched={() => {}} />
        </MemoryRouter>
      </PlannerProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("GuideView", () => {
  it("has a contents list and the seven section headings", async () => {
    setup();
    const contents = screen.getByRole("navigation", { name: "Contents" });
    expect(within(contents).getAllByRole("link")).toHaveLength(7);
    for (const t of [
      "Quick start",
      "Planning a shift",
      "Operating the warehouse",
      "Understanding Results",
      "History and forecasts",
      "Workspace controls",
      "Common questions",
    ]) {
      expect(screen.getByRole("heading", { level: 3, name: t })).toBeTruthy();
      expect(within(contents).getByRole("link", { name: t }).getAttribute("href")).toMatch(/^#/);
    }
    expect(screen.getByRole("heading", { level: 2, name: "How to use GhostShift" })).toBeTruthy();
  });

  it("states the Neural-fit caveat, the labor label, and configured thresholds", async () => {
    setup();
    await screen.findAllByText(/at least 7 completed comparable runs/);
    const text = document.body.textContent ?? "";
    expect(text).toMatch(/Sufficient history does not guarantee a successful Neural fit/);
    expect(text).toMatch(/modeled assigned employee-hours/);
    expect(await screen.findByText("Damaged box")).toBeTruthy();
  });

  it("includes the workspace controls", async () => {
    setup();
    expect(await screen.findByRole("button", { name: "Start fresh" })).toBeTruthy();
  });
});
