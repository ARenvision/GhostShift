// Live Floor and Results at 1366 x 768 (laptop project, e2e server with 6 seeded runs): fit, overflow,
// queue overflow marker state, cleared scene after natural completion, and the Results summary.
import { test, expect, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { cleanupRun, createPlan } from "./helpers";

const PROJECT = "laptop-1366x768";
const OUT = "../docs/checks/cleanup";

test.beforeEach(({}, info) => {
  test.skip(info.project.name !== PROJECT, "layout check runs only in " + PROJECT);
});

async function noHorizontalOverflow(page: Page) {
  const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(m.sw, `scrollWidth ${m.sw} vs innerWidth ${m.iw}`).toBeLessThanOrEqual(m.iw);
}

test("Live Floor fits 1366 x 768, clears after completion, and Results shows the summary", async ({ page, request }) => {
  test.setTimeout(300_000);
  mkdirSync(OUT, { recursive: true });
  const { run_id } = await createPlan(request);
  try {
    expect((await request.post("/api/runs/" + run_id + "/playback", { data: { speed: 250 } })).ok()).toBe(true);
    expect((await request.post("/api/runs/" + run_id + "/start")).ok()).toBe(true);
    await page.goto("/#/warehouse");
    const int = async (id: string) => parseInt(((await page.getByTestId(id).textContent()) ?? "0").trim(), 10);
    await expect.poll(() => int("status-processed"), { timeout: 60_000 }).toBeGreaterThan(400);
    await noHorizontalOverflow(page);
    const fit: Record<string, boolean> = {};
    for (const id of ["status-bar", "playback-controls", "conveyor", "category-1", "category-8", "acc-affected", "acc-queue", "progress-footer"]) {
      await expect(page.getByTestId(id), id + " in the viewport").toBeInViewport({ ratio: 1 });
      fit[id] = true;
    }
    const box = await page.getByTestId("conveyor").boundingBox();
    await page.screenshot({ path: OUT + "/live-floor-running.png" });
    // Track the largest queue seen during the run (the marker appears when it exceeds the visible slots).
    let maxQueue = 0;
    let overflowShot = false;
    let maxOverflow = 0;
    while ((await page.getByTestId("status-run-state").textContent())?.trim() !== "completed") {
      const q = await int("acc-queue");
      if (q > maxQueue) maxQueue = q;
      const ov = Number(await page.getByTestId("conveyor").getAttribute("data-queue-overflow"));
      if (ov > maxOverflow) maxOverflow = ov;
      if (!overflowShot && ov > 0) {
        await page.getByTestId("conveyor").screenshot({ path: OUT + "/scene-queue-overflow.png" });
        overflowShot = true;
      }
      await page.waitForTimeout(250);
    }
    const scene = page.getByTestId("conveyor");
    await expect(scene).toHaveAttribute("data-cleared", "true", { timeout: 15_000 });
    await expect(scene).toHaveAttribute("data-drawn-packages", "0");
    await expect(page.getByTestId("status-line")).toHaveText("Run completed");
    await expect(page.getByTestId("speed-status")).toHaveText(/^Run completed/);
    await expect(page.getByTestId("ghost")).toHaveCount(0);
    // The completed screen keeps the whole scene and the counters in the viewport.
    await expect(scene).toBeInViewport({ ratio: 1 });
    await expect(page.getByTestId("acc-queue")).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: OUT + "/live-floor-completed.png" });

    await page.getByRole("link", { name: "View results" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Results" })).toBeVisible();
    const figures = page.getByRole("region", { name: "Run figures" });
    for (const id of ["card-completion", "card-accepted", "card-affected", "card-effort", "card-overtime"]) {
      await expect(figures.getByTestId(id)).toBeInViewport();
    }
    const summary = await (await request.get("/api/runs/" + run_id + "/summary")).json();
    await expect(figures.getByTestId("card-affected")).toHaveText(String(summary.defect_count));
    await expect(figures.getByTestId("card-accepted")).toHaveText(String(summary.accepted_at_shift_end));
    await noHorizontalOverflow(page);
    // Wide tables are not clipped: every table fits inside its scroll container.
    const clipped = await page.evaluate(() =>
      [...document.querySelectorAll(".table-scroll")].filter((el) => el.scrollWidth > el.clientWidth + 1).length,
    );
    await page.getByTestId("evaluation-eligibility").scrollIntoViewIfNeeded();
    const eligibility = await page.getByTestId("evaluation-eligibility").textContent();
    await page.screenshot({ path: OUT + "/results.png", fullPage: true });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: OUT + "/results-top.png" });
    const result = { fit, scene_box: box, max_queue_seen: maxQueue, max_overflow_marker: maxOverflow, overflow_shot: overflowShot, clipped_tables: clipped, eligibility };
    writeFileSync(OUT + "/layout.json", JSON.stringify(result, null, 2));
    console.log("LAYOUT " + JSON.stringify(result));
    expect(clipped).toBe(0);
    // A queue beyond the visible slots must be shown as an explicit overflow count.
    if (maxQueue > 12) expect(maxOverflow).toBeGreaterThan(0);
  } finally {
    await cleanupRun(request, run_id);
  }
});
