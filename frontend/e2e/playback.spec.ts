// Task 20.3 playback end-to-end tests (Requirements 17.11, 17.13, 17.14, 18.3, 20.15, 27.6; DDR-13).
// Runs in one viewport project only. Each test creates its own plan and run and finishes it in `finally`
// because only one Active_Run may exist.
import { test, expect, type APIRequestContext, type Page } from "@playwright/test";
import { cleanupRun, createPlan } from "./helpers";
import { SHIFT_TICKS, formatDuration } from "../src/units";

const PROJECT = "laptop-1366x768";

test.beforeEach(({}, info) => {
  test.skip(info.project.name !== PROJECT, `playback e2e runs only in ${PROJECT}`);
});

interface Snapshot {
  clock_ticks: number;
  state: string;
  counters: { accepted: number; processed: number; defects_detected: number; by_category: Record<string, number> };
}
interface Summary {
  t_finish_ticks: number;
  defect_count: number;
  category_totals: Record<string, number>;
}
interface UiTotals {
  processed: number;
  accepted: number;
  affected: number;
  byCategory: Record<string, number>;
  time: string;
  state: string;
}

async function startRun(request: APIRequestContext, speed = 16): Promise<string> {
  const { run_id } = await createPlan(request);
  const started = await request.post(`/api/runs/${run_id}/start`);
  expect(started.ok()).toBeTruthy();
  const sp = await request.post(`/api/runs/${run_id}/playback`, { data: { speed } });
  expect(sp.ok()).toBeTruthy();
  return run_id;
}

async function snapshot(request: APIRequestContext, id: string): Promise<Snapshot> {
  const res = await request.get(`/api/runs/${id}/snapshot`);
  expect(res.ok()).toBeTruthy();
  return res.json();
}

async function summary(request: APIRequestContext, id: string): Promise<Summary> {
  const res = await request.get(`/api/runs/${id}/summary`);
  expect(res.ok()).toBeTruthy();
  return res.json();
}

/** Same rule as the status bar: duration text from ticks via units.ts. */
function timeText(ticks: number): string {
  return `${formatDuration(ticks)} of ${formatDuration(SHIFT_TICKS)} shift`;
}

async function uiTotals(page: Page): Promise<UiTotals> {
  const int = (s: string | null) => parseInt((s ?? "").trim(), 10);
  const byCategory: Record<string, number> = {};
  const cats = page.locator('[data-testid^="category-count-"]');
  for (let i = 0; i < (await cats.count()); i++) {
    const el = cats.nth(i);
    const id = (await el.getAttribute("data-testid"))!.replace("category-count-", "");
    byCategory[id] = int(await el.textContent());
  }
  return {
    processed: int(await page.getByTestId("status-processed").textContent()), // "N of 5000"
    accepted: int(await page.getByTestId("status-accepted").textContent()),
    affected: int(await page.getByTestId("acc-affected").textContent()),
    byCategory,
    time: ((await page.getByTestId("status-time").textContent()) ?? "").trim(),
    state: ((await page.getByTestId("status-run-state").textContent()) ?? "").trim(),
  };
}

/** Category counts from the backend with zero-filled keys, for comparison with the UI. */
function nonZero(m: Record<string, number>): Record<string, number> {
  return Object.fromEntries(Object.entries(m).filter(([, n]) => n !== 0));
}

async function finishViaUi(page: Page, request: APIRequestContext, id: string): Promise<Summary> {
  await page.getByRole("button", { name: "Finish immediately" }).click();
  await expect(page.getByTestId("status-run-state")).toHaveText("completed", { timeout: 30_000 });
  const s = await summary(request, id);
  await expect.poll(async () => (await uiTotals(page)).time, { timeout: 15_000 }).toBe(timeText(s.t_finish_ticks));
  return s;
}

async function expectTotalsEqualBackend(page: Page, request: APIRequestContext, id: string, s: Summary) {
  const snap = await snapshot(request, id);
  const expected = {
    processed: snap.counters.processed,
    accepted: snap.counters.accepted,
    affected: s.defect_count,
    byCategory: nonZero(s.category_totals),
    time: timeText(s.t_finish_ticks),
    state: "completed",
  };
  await expect
    .poll(async () => {
      const u = await uiTotals(page);
      return { ...u, byCategory: nonZero(u.byCategory) };
    }, { timeout: 15_000 })
    .toEqual(expected);
  expect(snap.counters.defects_detected).toBe(s.defect_count);
  expect(nonZero(snap.counters.by_category)).toEqual(nonZero(s.category_totals));
  expect(snap.clock_ticks).toBe(s.t_finish_ticks);
}

async function expectReplayMatches(request: APIRequestContext, id: string) {
  const res = await request.post(`/api/runs/${id}/replay`);
  expect(res.ok()).toBeTruthy();
  const body = await res.json();
  expect(body.matches_original).toBe(true);
}

async function waitForSamples(page: Page) {
  await expect.poll(async () => (await uiTotals(page)).processed, { timeout: 30_000 }).toBeGreaterThan(0);
}

test.describe("playback", () => {
  test("immediate finish shows the Backend totals", async ({ page, request }) => {
    const id = await startRun(request, 1);
    try {
      await page.goto("/#/warehouse");
      await expect(page.getByRole("button", { name: "Finish immediately" })).toBeEnabled();
      const s = await finishViaUi(page, request, id);
      await expectTotalsEqualBackend(page, request, id, s);
    } finally {
      await cleanupRun(request, id);
    }
  });

  test("reload during a run reconciles to the same totals", async ({ page, request }) => {
    const id = await startRun(request, 16);
    try {
      await page.goto("/#/warehouse");
      await waitForSamples(page);
      await page.reload();
      await expect(page.getByRole("region", { name: "Live Floor" })).toBeVisible();
      // Pause so the committed position is fixed, then compare with the snapshot.
      await expect(page.getByRole("button", { name: "Pause" })).toBeEnabled({ timeout: 30_000 });
      await page.getByRole("button", { name: "Pause" }).click();
      await expect(page.getByTestId("status-run-state")).toHaveText("paused", { timeout: 15_000 });
      const compare = async () => {
        const snap = await snapshot(request, id);
        const u = await uiTotals(page);
        return {
          ui: { processed: u.processed, accepted: u.accepted, affected: u.affected, byCategory: nonZero(u.byCategory), time: u.time },
          snap: {
            processed: snap.counters.processed,
            accepted: snap.counters.accepted,
            affected: snap.counters.defects_detected,
            byCategory: nonZero(snap.counters.by_category),
            time: timeText(snap.clock_ticks),
          },
        };
      };
      // Poll until the UI has reconciled to the paused committed position, then assert strictly.
      await expect
        .poll(async () => { const c = await compare(); return JSON.stringify(c.ui) === JSON.stringify(c.snap); }, { timeout: 20_000 })
        .toBe(true);
      const settled = await compare();
      expect(settled.ui).toEqual(settled.snap);
      // Finish is disabled while paused (T3 is running -> completed), so resume first.
      await page.getByRole("button", { name: "Resume" }).click();
      await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 15_000 });
      const s = await finishViaUi(page, request, id);
      await expectTotalsEqualBackend(page, request, id, s);
    } finally {
      await cleanupRun(request, id);
    }
  });

  test("reduced motion keeps all information and controls", async ({ page, request }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const id = await startRun(request, 16);
    try {
      await page.goto("/#/warehouse");
      await waitForSamples(page);
      for (const testid of ["status-processed", "status-accepted", "status-time", "status-line", "status-run-state", "acc-affected", "accumulator", "playback-controls"]) {
        await expect(page.getByTestId(testid)).toBeVisible();
      }
      await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
      await expect(page.getByRole("combobox", { name: "Playback speed" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Demo (500x)" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Finish immediately" })).toBeVisible();
      // Controls are usable.
      await page.getByRole("button", { name: "Pause" }).click();
      await expect(page.getByTestId("status-run-state")).toHaveText("paused", { timeout: 15_000 });
      await page.getByRole("button", { name: "Resume" }).click();
      await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 15_000 });
      const s = await finishViaUi(page, request, id);
      await expectTotalsEqualBackend(page, request, id, s);
    } finally {
      await cleanupRun(request, id);
    }
  });

  // Invariance design: three separate runs (each has its own seed and so its own totals), one per
  // playback path. For each run the final displayed totals must equal that run's /summary, and the
  // /summary must equal the replay from the stored Realization (matches_original). Totals are
  // never compared across runs.
  for (const path of ["speed changes", "pause then resume", "reconnect"] as const) {
    test(`totals are invariant under playback path: ${path}`, async ({ page, request }) => {
      test.setTimeout(120_000);
      const id = await startRun(request, 16);
      try {
        await page.goto("/#/warehouse");
        await waitForSamples(page);
        if (path === "speed changes") {
          for (const n of [4, 1, 500, 16, 8]) {
            await page.getByRole("combobox", { name: "Playback speed" }).selectOption(String(n));
            await expect(page.getByTestId("speed-status")).toHaveText(new RegExp("^Playing at " + n + "x"), { timeout: 15_000 });
          }
        } else if (path === "pause then resume") {
          await page.getByRole("button", { name: "Pause" }).click();
          await expect(page.getByTestId("status-run-state")).toHaveText("paused", { timeout: 15_000 });
          await page.getByRole("button", { name: "Resume" }).click();
          await expect(page.getByTestId("status-run-state")).toHaveText("running", { timeout: 15_000 });
        } else {
          const before = (await uiTotals(page)).processed;
          await page.context().setOffline(true);
          // Best effort: the drop is visible as "reconnecting" when Chromium terminates the stream.
          await expect(page.getByTestId("status-connection")).toHaveText("reconnecting", { timeout: 5_000 }).catch(() => undefined);
          await page.context().setOffline(false);
          await expect(page.getByTestId("status-connection")).toHaveText("live", { timeout: 60_000 });
          // The stream reconnects and reconciles; processed keeps advancing past the pre-drop value.
          await expect.poll(async () => (await uiTotals(page)).processed, { timeout: 60_000 }).toBeGreaterThan(before);
        }
        const s = await finishViaUi(page, request, id);
        await expectTotalsEqualBackend(page, request, id, s);
        await expectReplayMatches(request, id);
      } finally {
        await page.context().setOffline(false);
        await cleanupRun(request, id);
      }
    });
  }
});
