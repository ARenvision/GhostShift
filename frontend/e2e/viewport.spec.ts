// DDR-6 viewport checks (Requirements 18.1, 18.2, 25.6).
// For each project (viewport) and view: no horizontal page overflow, key controls visible,
// and a full-page screenshot for Owner review.
import { test, expect, type Page } from "@playwright/test";
import { cleanupRun, createPlan } from "./helpers";

async function assertNoHorizontalOverflow(page: Page) {
  const m = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(m.scrollWidth, `scrollWidth ${m.scrollWidth} vs innerWidth ${m.innerWidth}`).toBeLessThanOrEqual(
    m.innerWidth,
  );
}

async function shoot(page: Page, project: string, view: string) {
  await page.screenshot({
    path: `e2e/screenshots/${project}-${view}.png`,
    fullPage: true,
    animations: "disabled",
  });
}

test.describe("viewport layout", () => {
  test("Planning", async ({ page }, info) => {
    await page.goto("/#/warehouse");
    await expect(page.getByRole("region", { name: "Warehouse" })).toBeVisible();
    // The next action is visible: Start when a plan exists, otherwise plan creation or the next shift.
    await expect(
      page.getByRole("button", { name: /^(Start shift|Create plan and forecasts|Plan a shift|Plan next shift)/ }).first(),
    ).toBeVisible();
    await assertNoHorizontalOverflow(page);
    await shoot(page, info.project.name, "planning");
  });

  test("Live Floor during an active run", async ({ page, request }, info) => {
    const { run_id } = await createPlan(request);
    const started = await request.post(`/api/runs/${run_id}/start`);
    expect(started.ok()).toBeTruthy();
    try {
      await page.goto("/#/warehouse");
      await expect(page.getByRole("region", { name: "Live Floor" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Finish immediately" })).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await shoot(page, info.project.name, "live");
    } finally {
      await cleanupRun(request, run_id);
    }
  });

  test("Results", async ({ page }, info) => {
    await page.goto("/#/results");
    await expect(page.getByRole("heading", { level: 2, name: "Results" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Run figures" })).toBeVisible();
    const figures = page.getByRole("region", { name: "Run figures" });
    await expect(figures.getByTestId("card-completion")).toBeVisible();
    await expect(figures.getByText("Completion time")).toBeVisible();
    await assertNoHorizontalOverflow(page);
    await shoot(page, info.project.name, "results");
  });

  test("History", async ({ page }, info) => {
    await page.goto("/#/history");
    await expect(page.getByRole("heading", { level: 2, name: "History" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Select runs" })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /Select run #/ }).first()).toBeVisible();
    await assertNoHorizontalOverflow(page);
    await shoot(page, info.project.name, "history");
  });
});
