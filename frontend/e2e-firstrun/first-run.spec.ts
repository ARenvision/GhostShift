// First-run Planning workflow against an empty history (playwright.firstrun.config.ts).
// Entered targets are the only choice, forecasts are disabled with their requirements, and the run
// goes through creation, start, completion and History. After one completed run Baseline is
// available; Neural still needs sufficient comparable history and a successful model fit.
import { test, expect, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { cleanupRun } from "../e2e/helpers";

const TARGETS: Array<[string, string]> = [
  ["Affected packages", "150"],
  ["Correction effort (minutes)", "525"],
  ["Full-stop delay (minutes)", "10"],
  ["Slowdown loss (minutes)", "5"],
  ["Finish time (minutes)", "470"],
];

const radio = (page: Page, name: RegExp) => page.getByRole("radio", { name });

test("empty history: entered targets through creation, start, completion and History", async ({ page, request }) => {
  const h0 = await (await request.get("/api/history?window=5")).json();
  expect(h0.used_count).toBe(0);

  await page.goto("/#/warehouse");
  await expect(page.getByRole("region", { name: "Warehouse" })).toBeVisible();
  await page.getByRole("button", { name: "Plan a shift" }).click();
  await expect(page.getByText(/No comparable runs are stored yet/)).toBeVisible({ timeout: 30_000 });
  await expect(radio(page, /Use entered targets/)).toBeChecked();
  await expect(radio(page, /Use Baseline forecast/)).toBeDisabled();
  await expect(radio(page, /Use Neural forecast/)).toBeDisabled();
  // Detailed availability explanations are checked in the visible Help dialog below.
  // Insufficient-history behavior remains asserted by the disabled radio above.
  // The help text also explains model-fit eligibility, without hard-coding a run count.
  mkdirSync("../docs/checks/repair", { recursive: true });
  await page.screenshot({ path: "../docs/checks/repair/planning-first-run.png", fullPage: true });
  const views = page.getByRole("navigation", { name: "Views" });
  await views.getByRole("link", { name: "How to use" }).click();
  const guide = page.getByRole("region", { name: "How to use" });
  await expect(guide).toBeVisible();
  await expect(guide.locator("#history")).toContainText("Baseline needs at least 1 completed comparable run.");
  await expect(guide.locator("#history")).toContainText("Neural needs");
  await expect(guide.locator("#history")).toContainText("a successful model fit");
  await guide.locator("#workspace").scrollIntoViewIfNeeded();
  await page.screenshot({ path: "../docs/checks/repair/workspace-controls.png" });
  await views.getByRole("link", { name: "Warehouse" }).click();
  await expect(page.getByRole("region", { name: "Fixed simulation settings" })).toBeVisible();

  // No invented values: the fields start empty and an empty submit is refused with an explanation.
  for (const [label] of TARGETS) await expect(page.getByLabel(label, { exact: true })).toHaveValue("");
  const create = page.getByRole("button", { name: "Create plan and forecasts" });
  await create.click();
  await expect(page.getByRole("alert")).toContainText("Missing or invalid");
  for (const [label, value] of TARGETS) await page.getByLabel(label, { exact: true }).fill(value);
  await create.click();

  await expect(page.getByRole("region", { name: "Saved plan" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Targets: Stored targets/)).toBeVisible();
  const planned = await (await request.get("/api/runs?state=planned")).json();
  expect(planned.runs).toHaveLength(1);
  const runId: string = planned.runs[0].run_id;
  try {
    const start = page.getByRole("button", { name: "Start shift" });
    await expect(start).toBeEnabled({ timeout: 30_000 });
    await start.click();
    await expect(page.getByRole("region", { name: "Warehouse" })).toHaveAttribute("data-state", "running", { timeout: 30_000 });
    const finish = page.getByRole("button", { name: "Finish immediately" });
    await expect(finish).toBeEnabled({ timeout: 30_000 });
    await finish.click();
    await expect(page.getByTestId("status-run-state")).toHaveText("completed", { timeout: 60_000 });
  } finally {
    await cleanupRun(request, runId);
  }
  const run = await (await request.get("/api/runs/" + runId)).json();
  expect(run.state).toBe("completed");

  await page.goto("/#/history");
  await expect(page.getByRole("heading", { level: 2, name: "History" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /Select run #/ })).toHaveCount(1, { timeout: 30_000 });
  const h1 = await (await request.get("/api/history?window=5")).json();
  expect(h1.used_count).toBe(1);

  // Fresh page state: with one completed run Baseline is available (and the default), Neural is not.
  await page.goto("/#/warehouse");
  await page.reload();
  // After a reload with no plan, the Warehouse is idle: no Start before a plan exists.
  await expect(page.getByRole("button", { name: "Start shift" })).toHaveCount(0);
  await page.getByRole("button", { name: "Plan a shift" }).click();
  await expect(radio(page, /Use Baseline forecast/)).toBeEnabled({ timeout: 30_000 });
  await expect(radio(page, /Use Baseline forecast/)).toBeChecked();
  await expect(radio(page, /Use Neural forecast/)).toBeDisabled();
  await expect(page.getByText(/No comparable runs are stored yet/)).toHaveCount(0);
  // The requirement text sits in a closed <details>; assert on the elements, not on visibility.
  await expect(page.locator("#target-basis-baseline-requirement")).toHaveText(/at least 1 completed comparable run/);
  await expect(page.locator("#target-basis-neural-requirement")).toHaveText(/enough comparable history/);
  await expect(page.locator("#target-basis-neural-requirement")).toHaveText(/model fit/);
});
