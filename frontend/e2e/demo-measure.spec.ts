// Demo (500x) playback measurement and screenshots (Requirements 30.4, 30.7, 30.9, 30.19; tasks 22.7, 22.8).
// One run in the laptop project against the e2e server (isolated database, 6 seeded runs). Starts from the
// Planning view, lets the run complete on its own at 500x, and checks the final totals against /summary.
import { test, expect } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { cleanupRun, createPlan } from "./helpers";
import { TICKS_PER_SECOND, ticksToMinutes } from "../src/units";

const PROJECT = "laptop-1366x768";
const OUT = "../docs/checks/demo-playback";
const DEMO = 500;
interface Probe { frames: number[]; samples: number[] }

test.beforeEach(({}, info) => {
  test.skip(info.project.name !== PROJECT, "measurement runs only in " + PROJECT);
});

test("Demo (500x): measured versus expected duration, motion, and totals", async ({ page, request }) => {
  test.setTimeout(300_000);
  mkdirSync(OUT, { recursive: true });
  await page.addInitScript(() => {
    const w = window as unknown as { __probe: Probe };
    w.__probe = { frames: [], samples: [] };
    const loop = (t: number) => {
      w.__probe.frames.push(t);
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
    const Orig = window.EventSource;
    class Spy extends Orig {
      constructor(url: string | URL, init?: EventSourceInit) {
        super(url, init);
        this.addEventListener("sample", () => w.__probe.samples.push(performance.now()));
      }
    }
    window.EventSource = Spy;
  });
  const int = async (id: string) => parseInt(((await page.getByTestId(id).textContent()) ?? "0").trim(), 10);
  const { run_id } = await createPlan(request);
  try {
    await page.goto("/#/warehouse");
    const start = page.getByRole("button", { name: "Start shift" });
    await expect(start).toBeEnabled({ timeout: 30_000 });
    await page.screenshot({ path: OUT + "/planning.png", fullPage: true });
    const t0 = Date.now();
    await start.click();
    await expect(page.getByRole("region", { name: "Live Floor" })).toBeVisible();
    await expect(page.getByTestId("speed-status")).toHaveText(/^Playing at 500x/, { timeout: 15_000 });
    await expect(page.getByTestId("playback-controls")).toBeInViewport();
    await expect.poll(() => int("status-processed"), { timeout: 60_000 }).toBeGreaterThan(800);
    const scene = page.getByTestId("conveyor");
    const canvas = scene.locator("canvas");
    const painted = await canvas.evaluate((c: HTMLCanvasElement) => {
      const d = c.getContext("2d")!.getImageData(0, 0, c.width, c.height).data;
      let n = 0;
      for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++;
      return n / (d.length / 4);
    });
    const shotA = await canvas.screenshot();
    const procA = await int("status-processed");
    const drawnA = Number(await scene.getAttribute("data-drawn-packages"));
    await page.screenshot({ path: OUT + "/live-floor.png" });
    await expect.poll(() => int("status-processed"), { timeout: 30_000 }).toBeGreaterThan(procA + 200);
    const shotB = await canvas.screenshot();
    const procB = await int("status-processed");
    const drawnB = Number(await scene.getAttribute("data-drawn-packages"));
    const fps = await page.evaluate(async () => {
      const p = (window as unknown as { __probe: Probe }).__probe;
      const a = performance.now();
      await new Promise((r) => setTimeout(r, 3000));
      return p.frames.filter((t) => t >= a).length / 3;
    });
    await expect
      .poll(async () => (await (await request.get("/api/runs/" + run_id)).json()).state, { timeout: 200_000, intervals: [100] })
      .toBe("completed");
    const t1 = Date.now();
    await expect(page.getByTestId("status-run-state")).toHaveText("completed", { timeout: 15_000 });
    const t2 = Date.now();
    const run = await (await request.get("/api/runs/" + run_id)).json();
    const summary = await (await request.get("/api/runs/" + run_id + "/summary")).json();
    await expect(page.getByTestId("status-processed")).toHaveText("5000 of 5000", { timeout: 15_000 });
    await expect(page.getByTestId("acc-affected")).toHaveText(String(summary.defect_count));
    for (const [c, n] of Object.entries(summary.category_totals as Record<string, number>)) {
      await expect(page.getByTestId("category-count-" + c)).toHaveText(String(n));
    }
    const replay = await (await request.post("/api/runs/" + run_id + "/replay")).json();
    await page.screenshot({ path: OUT + "/live-floor-completed.png" });
    const gaps = await page.evaluate(() => {
      const s = (window as unknown as { __probe: Probe }).__probe.samples;
      const d = s.slice(1).map((t, i) => t - s[i]);
      return { n: d.length, mean: d.reduce((a, b) => a + b, 0) / Math.max(1, d.length), max: Math.max(0, ...d) };
    });
    const result = {
      run_id,
      t_finish_ticks: summary.t_finish_ticks,
      simulated_minutes: ticksToMinutes(summary.t_finish_ticks),
      expected_wall_seconds: summary.t_finish_ticks / (DEMO * TICKS_PER_SECOND),
      measured_server_seconds: (Date.parse(run.completed_at) - Date.parse(run.started_at)) / 1000,
      measured_client_seconds_click_to_completed: (t1 - t0) / 1000,
      measured_ui_seconds_click_to_completed_shown: (t2 - t0) / 1000,
      frames_per_second: fps,
      browser_sample_interval_ms: gaps,
      drawn_packages: [drawnA, drawnB],
      processed_at_screenshots: [procA, procB],
      canvas_painted_fraction: painted,
      canvas_changed_between_screenshots: !shotA.equals(shotB),
      replay_matches_original: replay.matches_original,
    };
    writeFileSync(OUT + "/measure.json", JSON.stringify(result, null, 2));
    console.log("DEMO_MEASURE " + JSON.stringify(result));
    expect(painted).toBeGreaterThan(0.9);
    expect(result.canvas_changed_between_screenshots).toBe(true);
    expect(drawnA).toBeGreaterThan(0);
    expect(replay.matches_original).toBe(true);
  } finally {
    await cleanupRun(request, run_id);
  }
});
