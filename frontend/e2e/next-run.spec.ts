// Consecutive runs: completed run -> next plan -> start at 60x, using in-app navigation only so cached
// client state is exercised. Laptop project, e2e server (isolated database, 6 seeded runs). Records what
// Planning shows right after the first run completes (diag.json) before asserting.
import { test, expect } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { cleanupRun, createPlan } from "./helpers";

const PROJECT = "laptop-1366x768";
const OUT = "../docs/checks/next-run";

test.beforeEach(({}, info) => {
  test.skip(info.project.name !== PROJECT, "consecutive-run check runs only in " + PROJECT);
});

test("complete a run, create a distinct next plan, start it at 60x, keep the first run in History", async ({ page, request }) => {
  test.setTimeout(300_000);
  mkdirSync(OUT, { recursive: true });
  const seen: string[] = [];
  page.on("response", async (r) => {
    if (/\/api\/runs(\/active|\?state=planned)/.test(r.url())) seen.push(r.url().replace(/^.*\/api/, "") + " " + r.status() + " " + (await r.text().catch(() => "?")).slice(0, 120));
  });
  const first = await createPlan(request);
  let secondRun: string | null = null;
  const nav = (name: string) => page.getByRole("navigation", { name: "Views" }).getByRole("link", { name }).click();
  try {
    await page.goto("/#/warehouse");
    await page.getByRole("button", { name: "Start shift" }).click();
    await expect(page.getByRole("region", { name: "Live Floor" })).toBeVisible();
    await expect(page.getByTestId("status-run-state")).toHaveText("completed", { timeout: 200_000 });
    seen.length = 0;
    await nav("How to use");
    await nav("Warehouse");
    await expect(page.getByRole("region", { name: "Warehouse" })).toHaveAttribute("data-state", "completed");
    await page.waitForTimeout(2000);
    const diag = {
      api_active: await (await request.get("/api/runs/active")).json(),
      api_planned: (await (await request.get("/api/runs?state=planned")).json()).runs.length,
      first_run_state: (await (await request.get("/api/runs/" + first.run_id)).json()).state,
      page_requests_after_navigation: [...seen],
      page_mentions_active_run: await page.getByText(/Active run status|An Active_Run already exists|already active/).count(),
      create_next_run_buttons: await page.getByRole("button", { name: "Plan next shift" }).count(),
      start_region_text: await page.getByRole("region", { name: "Start" }).textContent({ timeout: 1000 }).catch(() => null),
    };
    writeFileSync(OUT + "/diag.json", JSON.stringify(diag, null, 2));
    console.log("NEXT_RUN_DIAG " + JSON.stringify(diag));
    await page.screenshot({ path: OUT + "/planning-after-completion.png", fullPage: true });

    expect(diag.api_active).toBeNull();
    expect(diag.page_mentions_active_run).toBe(0);
    await page.getByRole("button", { name: "Plan next shift" }).click();
    await expect(page.getByRole("radio", { name: /Use Baseline forecast/ })).toBeChecked();
    await page.getByRole("button", { name: "Create plan and forecasts" }).click();
    await expect(page.getByRole("region", { name: "Saved plan" })).toBeVisible({ timeout: 30_000 });
    const planned = (await (await request.get("/api/runs?state=planned")).json()).runs;
    expect(planned).toHaveLength(1);
    secondRun = planned[0].run_id as string;
    expect(planned[0].plan_id).not.toBe(first.plan_id);
    await page.getByRole("combobox", { name: "Start speed" }).selectOption("60");
    const start = page.getByRole("button", { name: "Start shift" });
    await expect(start).toBeEnabled();
    await page.screenshot({ path: OUT + "/planning-next-plan.png", fullPage: true });
    await start.click();
    await expect(page.getByTestId("speed-status")).toHaveText(/^Playing at 60x/, { timeout: 15_000 });
    const run2 = await (await request.get("/api/runs/" + secondRun)).json();
    expect(run2.state).toBe("running");
    expect(run2.playback_speed).toBe(60);
    const run1 = await (await request.get("/api/runs/" + first.run_id)).json();
    expect(run1.state).toBe("completed");
    expect((await request.get("/api/runs/" + first.run_id + "/summary")).ok()).toBe(true);
    expect((await request.get("/api/plans/" + first.plan_id)).ok()).toBe(true);
    const hist = await (await request.get("/api/history?window=20")).json();
    const row = (hist.runs as Array<{ run_id: string; completion_seq: number }>).find((r) => r.run_id === first.run_id);
    expect(row).toBeTruthy();
    await nav("History");
    await expect(page.getByRole("checkbox", { name: "Select run #" + row!.completion_seq })).toBeVisible({ timeout: 30_000 });
  } finally {
    if (secondRun) await cleanupRun(request, secondRun);
    await cleanupRun(request, first.run_id);
  }
});
