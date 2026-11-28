// Warehouse page and Guide (laptop project only, so each screenshot is written once; the narrow check sets
// its own viewport). Uses the e2e server (isolated temporary database, 6 seeded runs, port 8766). The
// workspace test (h) starts fresh and restores inside that temporary database; its archives sit beside the
// temporary database file (services/workspace.py archive_dir), never under <project>/data.
import { test, expect, type APIRequestContext, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { cleanupRun } from "./helpers";

const PROJECT = "laptop-1366x768";
const OUT = "../docs/checks/warehouse";

test.describe.configure({ mode: "serial" });

test.beforeEach(({ baseURL }, info) => {
  test.skip(info.project.name !== PROJECT, "warehouse checks run only in " + PROJECT);
  // Isolation guard: only the e2e server (8766), never the production port.
  expect(baseURL).toBe("http://127.0.0.1:8766");
});

test.beforeAll(() => {
  mkdirSync(OUT, { recursive: true });
});

const nav = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Views" }).getByRole("link", { name }).click();
const warehouse = (page: Page) => page.getByRole("region", { name: "Warehouse" });

async function plannedRuns(request: APIRequestContext): Promise<Array<{ run_id: string; plan_id: string }>> {
  const body = await (await request.get("/api/runs?state=planned")).json();
  return body.runs;
}

async function cleanupAll(request: APIRequestContext) {
  const active = await (await request.get("/api/runs/active")).json();
  if (active?.run_id) await cleanupRun(request, active.run_id);
  for (const r of await plannedRuns(request)) await cleanupRun(request, r.run_id);
}

/** Screenshots start at the top of the page: scroll to 0,0, wait one animation frame, then capture. */
async function shot(page: Page, file: string): Promise<void> {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
  await page.screenshot({ path: OUT + "/" + file });
}

async function workspace(request: APIRequestContext) {
  return (await (await request.get("/api/workspace")).json()) as {
    current: { plans: number; runs: number; completed_runs: number };
    archives: Array<{ archive_id: string; created_at: string }>;
  };
}

test("(a) idle: opening the Warehouse sends no POST and offers Plan a shift", async ({ page, request }) => {
  await cleanupAll(request);
  const methods: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) methods.push(r.method() + " " + new URL(r.url()).pathname);
  });
  await page.goto("/#/warehouse");
  await expect(warehouse(page)).toHaveAttribute("data-state", "idle", { timeout: 30_000 });
  await expect(page.getByText("Idle preview")).toBeVisible();
  await expect(page.getByRole("img", { name: "Warehouse line, idle" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Plan a shift" })).toBeVisible();
  await page.waitForTimeout(1500);
  expect(methods.filter((m) => !m.startsWith("GET ")), methods.join("\n")).toEqual([]);
  expect(methods.length).toBeGreaterThan(0);
  await shot(page, "idle-1366.png");
});

test("(b-f) plan, guide round trips, pause and resume, finish, plan next shift", async ({ page, request }) => {
  test.setTimeout(240_000);
  await cleanupAll(request);
  let runId: string | null = null;
  try {
    await page.goto("/#/warehouse");
    await expect(warehouse(page)).toHaveAttribute("data-state", "idle", { timeout: 30_000 });
    await page.getByRole("button", { name: "Plan a shift" }).click();
    await expect(page.getByText("Step 1 of 3: Choose targets")).toBeVisible();
    const create = page.getByRole("button", { name: "Create plan and forecasts" });
    await expect(create).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("radio", { name: /Use Baseline forecast/ })).toBeChecked();
    await shot(page, "planning-1366.png");
    await create.click();
    await expect(page.getByRole("region", { name: "Saved plan" })).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: "Save targets" }).click();
    await expect(page.getByText("Targets saved.")).toBeVisible();

    const planned = await plannedRuns(request);
    expect(planned).toHaveLength(1);
    runId = planned[0].run_id;
    const planId = planned[0].plan_id;
    await expect(warehouse(page)).toHaveAttribute("data-state", /^(planning|ready)$/);

    // (b) Guide and back: the same saved plan is still there and no second plan was made.
    await nav(page, "How to use");
    await expect(page.getByRole("region", { name: "How to use" })).toBeVisible();
    await nav(page, "Warehouse");
    await expect(page.getByRole("region", { name: "Saved plan" })).toBeVisible({ timeout: 30_000 });
    await expect(warehouse(page)).toHaveAttribute("data-state", /^(planning|ready)$/);
    const again = await plannedRuns(request);
    expect(again).toHaveLength(1);
    expect(again[0]).toMatchObject({ run_id: runId, plan_id: planId });

    await page.getByRole("button", { name: "Start shift" }).click();
    await expect(warehouse(page)).toHaveAttribute("data-state", "running", { timeout: 30_000 });
    expect(await plannedRuns(request)).toHaveLength(0);
    const active = await (await request.get("/api/runs/active")).json();
    expect(active.run_id).toBe(runId);
    expect(active.plan_id).toBe(planId);

    // (f) laptop fit: scene, playback controls and essential counters are inside the viewport.
    await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 30_000 });
    await expect
      .poll(async () => parseInt(((await page.getByTestId("status-processed").textContent()) ?? "0").trim(), 10), {
        timeout: 30_000,
      })
      .toBeGreaterThan(0);
    for (const id of ["conveyor", "playback-controls", "status-processed", "status-accepted", "status-time", "acc-affected", "acc-queue"]) {
      await expect(page.getByTestId(id), id).toBeInViewport({ ratio: 1 });
    }
    await shot(page, "running-1366.png");

    // (c) Pause and resume.
    await page.getByRole("button", { name: "Pause" }).click();
    await expect(page.getByTestId("speed-status")).toHaveText(/^Paused \(\d+x selected\)/, { timeout: 15_000 });
    await expect(page.getByTestId("status-run-state")).toHaveText("paused");
    await page.getByRole("button", { name: "Resume", exact: true }).click();
    await expect(page.getByTestId("speed-status")).toHaveText(/^Playing at/, { timeout: 15_000 });
    await expect(page.getByTestId("status-run-state")).toHaveText("running");

    // (d) Guide and back during the run keeps the run state.
    await nav(page, "How to use");
    await expect(page.getByRole("region", { name: "How to use" })).toBeVisible();
    await nav(page, "Warehouse");
    await expect(warehouse(page)).toHaveAttribute("data-state", "running", { timeout: 30_000 });
    await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 30_000 });
    expect((await (await request.get("/api/runs/active")).json()).run_id).toBe(runId);

    // (e) Finish immediately, Completed survives a guide visit, Plan next shift opens step 1.
    await page.getByRole("button", { name: "Finish immediately" }).click();
    await expect(warehouse(page)).toHaveAttribute("data-state", "completed", { timeout: 60_000 });
    await expect(page.getByRole("link", { name: "View results" })).toBeVisible();
    await shot(page, "completed-1366.png");
    await nav(page, "How to use");
    await nav(page, "Warehouse");
    await expect(warehouse(page)).toHaveAttribute("data-state", "completed", { timeout: 30_000 });
    await page.getByRole("button", { name: "Plan next shift" }).click();
    await expect(page.getByText("Step 1 of 3: Choose targets")).toBeVisible({ timeout: 30_000 });
    expect((await (await request.get("/api/runs/" + runId)).json()).state).toBe("completed");
  } finally {
    await cleanupAll(request);
  }
});

/** Plan a shift with the default targets and start it; leaves the page in the running state. */
async function planAndStart(page: Page, request: APIRequestContext): Promise<void> {
  await page.goto("/#/warehouse");
  await expect(warehouse(page)).toHaveAttribute("data-state", "idle", { timeout: 30_000 });
  await page.getByRole("button", { name: "Plan a shift" }).click();
  const create = page.getByRole("button", { name: "Create plan and forecasts" });
  await expect(create).toBeVisible({ timeout: 30_000 });
  await create.click();
  await expect(page.getByRole("region", { name: "Saved plan" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Save targets" }).click();
  await expect(page.getByText("Targets saved.")).toBeVisible();
  await page.getByRole("button", { name: "Start shift" }).click();
  await expect(warehouse(page)).toHaveAttribute("data-state", "running", { timeout: 30_000 });
  await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 30_000 });
  void request;
}

const banner = (page: Page) => page.getByTestId("warehouse-banner");

test("(i) paused shift banner", async ({ page, request }) => {
  test.setTimeout(240_000);
  await cleanupAll(request);
  try {
    await planAndStart(page, request);
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await expect(page.getByTestId("status-run-state")).toHaveText("paused", { timeout: 15_000 });
    await page.reload();
    await expect(banner(page).getByRole("heading", { name: "You have a paused shift" })).toBeVisible({ timeout: 30_000 });
    await shot(page, "paused-1366.png");
    // One line, one primary action, scene at least 70% of the content width, everything in view.
    const m = await page.evaluate(() => {
      const scene = document.querySelector('[data-testid="conveyor"]')!.getBoundingClientRect();
      const side = document.querySelector(".warehouse-page .live-side")!.getBoundingClientRect();
      // Content width: the Warehouse page section the scene and statistics sit in.
      const main = { width: document.querySelector('section[aria-label="Warehouse"]')!.getBoundingClientRect().width };
      const b = document.querySelector('[data-testid="warehouse-banner"]')!.getBoundingClientRect();
      const t = document.querySelector(".warehouse-page > .view-title")!.getBoundingClientRect();
      return { sw: scene.width, sh: scene.height, mw: main.width, gap: side.left - scene.right, bh: b.height, btop: b.top, ttop: t.top };
    });
    console.log(
      "SCENE_RATIO_1366 " +
        JSON.stringify({
          scene_width: m.sw,
          scene_height: m.sh,
          content_width: m.mw,
          main_content_width: m.mw,
          ratio: +(m.sw / m.mw).toFixed(3),
          gap_px: m.gap,
          banner_height: m.bh,
        }),
    );
    expect(m.bh, "banner is one line").toBeLessThan(48);
    expect(Math.abs(m.btop - m.ttop), "banner shares the title row").toBeLessThan(20);
    expect(m.sw / m.mw).toBeGreaterThanOrEqual(0.7);
    await expect(banner(page).locator(".btn-primary")).toHaveCount(1);
    await expect(page.locator(".warehouse-page .btn-primary")).toHaveCount(1);
    for (const id of ["conveyor", "playback-controls", "status-processed", "acc-affected", "acc-queue", "progress-footer"]) {
      await expect(page.getByTestId(id), id).toBeInViewport({ ratio: 1 });
    }
    const catRows = page.locator('li[data-testid^="category-"]');
    for (let i = 0; i < (await catRows.count()); i++) await expect(catRows.nth(i)).toBeInViewport({ ratio: 1 });

    await banner(page).getByRole("button", { name: "Resume shift" }).click();
    await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 30_000 });
    await expect(banner(page).getByRole("heading", { name: "Shift in progress" })).toBeVisible();
    await expect
      .poll(async () => parseInt(((await page.getByTestId("status-processed").textContent()) ?? "0").trim(), 10), {
        timeout: 30_000,
      })
      .toBeGreaterThan(0);
    await shot(page, "running-1366.png");

    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await expect(page.getByTestId("status-run-state")).toHaveText("paused", { timeout: 15_000 });
    await banner(page).getByRole("button", { name: "Finish shift now" }).click();
    await expect(warehouse(page)).toHaveAttribute("data-state", "completed", { timeout: 60_000 });
    await shot(page, "completed-1366.png");
    await expect(banner(page).getByRole("heading", { name: "Shift complete" })).toBeVisible();
    await banner(page).getByRole("button", { name: "Plan next shift" }).click();
    await expect(page.getByText("Step 1 of 3: Choose targets")).toBeVisible({ timeout: 30_000 });
  } finally {
    await cleanupAll(request);
  }
});

test("(j) 1867x827 wide short layout", async ({ page, request }) => {
  test.setTimeout(240_000);
  await cleanupAll(request);
  try {
    await page.setViewportSize({ width: 1867, height: 827 });
    await planAndStart(page, request);
    await expect
      .poll(async () => parseInt(((await page.getByTestId("status-processed").textContent()) ?? "0").trim(), 10), {
        timeout: 30_000,
      })
      .toBeGreaterThan(0);
    await shot(page, "running-1867x827.png");
    await expect(banner(page)).toBeInViewport({ ratio: 1 });
    await expect(page.getByTestId("playback-controls")).toBeInViewport({ ratio: 1 });
    await expect(page.getByTestId("conveyor")).toBeInViewport({ ratio: 1 });
    const rows = page.locator('li[data-testid^="category-"]');
    const n = await rows.count();
    expect(n).toBeGreaterThan(0);
    for (let i = 0; i < n; i++) await expect(rows.nth(i)).toBeInViewport({ ratio: 1 });
    await expect(page.getByTestId("progress-footer")).toBeInViewport({ ratio: 1 });

    const m = await page.evaluate(() => {
      const scene = document.querySelector('[data-testid="conveyor"]')!.getBoundingClientRect();
      const side = document.querySelector(".warehouse-page .live-side")!.getBoundingClientRect();
      const mw = document.querySelector('section[aria-label="Warehouse"]')!.getBoundingClientRect().width;
      return { sw: scene.width, mw, gap: side.left - scene.right };
    });
    console.log(
      "SCENE_RATIO_1867x827 " +
        JSON.stringify({
          scene_width: m.sw,
          content_width: m.mw,
          ratio: +(m.sw / m.mw).toFixed(3),
          gap_px: m.gap,
        }),
    );
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await expect(page.getByTestId("status-run-state")).toHaveText("paused", { timeout: 15_000 });
    await shot(page, "paused-1867x827.png");
    await banner(page).getByRole("button", { name: "Finish shift now" }).click();
    await expect(warehouse(page)).toHaveAttribute("data-state", "completed", { timeout: 60_000 });
    expect(m.gap, "side column adjacent to the scene").toBeLessThanOrEqual(24);
  } finally {
    await cleanupAll(request);
  }
});

test("(f) 390x844: no horizontal overflow on Warehouse and Guide", async ({ page, request }) => {
  await cleanupAll(request);
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = () =>
    page.evaluate(() => ({ sw: document.scrollingElement!.scrollWidth, iw: window.innerWidth }));
  await page.goto("/#/warehouse");
  await expect(warehouse(page)).toHaveAttribute("data-state", "idle", { timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Plan a shift" })).toBeVisible();
  let m = await overflow();
  expect(m.sw, `warehouse scrollWidth ${m.sw} vs ${m.iw}`).toBeLessThanOrEqual(m.iw);
  await shot(page, "idle-390.png");
  await nav(page, "How to use");
  await expect(page.getByRole("heading", { level: 2, name: "How to use GhostShift" })).toBeVisible();
  m = await overflow();
  expect(m.sw, `guide scrollWidth ${m.sw} vs ${m.iw}`).toBeLessThanOrEqual(m.iw);
  await shot(page, "guide-390.png");
});

test("(g) guide: 7 sections and the workspace controls", async ({ page }) => {
  await page.goto("/#/guide");
  const guide = page.getByRole("region", { name: "How to use" });
  await expect(page.getByRole("heading", { level: 2, name: "How to use GhostShift" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Contents" }).getByRole("link")).toHaveCount(7);
  await expect(guide.getByRole("heading", { level: 3 })).toHaveText([
    "Quick start",
    "Planning a shift",
    "Operating the warehouse",
    "Understanding Results",
    "History and forecasts",
    "Workspace controls",
    "Common questions",
  ]);
  const controls = guide.locator('[aria-label="Workspace controls"]');
  await expect(controls).toBeVisible();
  await expect(controls.getByRole("button", { name: "Start fresh" })).toBeVisible();
  await shot(page, "guide-1366.png");
  await controls.scrollIntoViewIfNeeded();
  // Intentionally scrolled to the workspace controls.
  await page.screenshot({ path: OUT + "/workspace-controls-1366.png" });
});

test("(h) Start fresh gives an idle Warehouse; restoring the archive brings the history back", async ({ page, request }) => {
  test.setTimeout(120_000);
  await cleanupAll(request);
  const before = await workspace(request);
  expect(before.current.completed_runs).toBeGreaterThan(0);

  await page.goto("/#/warehouse");
  await expect(warehouse(page)).toHaveAttribute("data-state", "idle", { timeout: 30_000 });
  await nav(page, "How to use");
  await page.getByRole("button", { name: "Start fresh" }).click();
  const confirm = page.getByRole("group", { name: "Confirm workspace change" });
  await confirm.getByRole("button", { name: "Confirm start fresh" }).click();

  await expect(warehouse(page)).toHaveAttribute("data-state", "idle", { timeout: 60_000 });
  await expect(page.getByRole("region", { name: "Saved plan" })).toHaveCount(0);
  expect(await plannedRuns(request)).toHaveLength(0);
  expect((await workspace(request)).current.completed_runs).toBe(0);

  await nav(page, "How to use");
  const restore = page.getByRole("button", { name: /^Restore archive from/ });
  await expect(restore).toHaveCount(1, { timeout: 30_000 });
  await restore.click();
  await page.getByRole("group", { name: "Confirm workspace change" }).getByRole("button", { name: "Confirm restore" }).click();
  await expect(warehouse(page)).toBeVisible({ timeout: 60_000 });
  await expect.poll(async () => (await workspace(request)).current.completed_runs, { timeout: 30_000 }).toBe(
    before.current.completed_runs,
  );
  expect((await workspace(request)).current.plans).toBe(before.current.plans);
});
