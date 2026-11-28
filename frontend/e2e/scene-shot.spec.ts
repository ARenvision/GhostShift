// Warehouse scene capture for alignment inspection (laptop project, e2e server). A real run at 120x;
// three scene frames 0.7 s apart, a full Live Floor screenshot, and the drawn package counts.
import { test, expect } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { cleanupRun, createPlan } from "./helpers";

const PROJECT = "laptop-1366x768";
const OUT = "../docs/checks/scene-art";

test.beforeEach(({}, info) => {
  test.skip(info.project.name !== PROJECT, "scene capture runs only in " + PROJECT);
});

test("warehouse scene with moving carton sprites", async ({ page, request }) => {
  test.setTimeout(180_000);
  mkdirSync(OUT, { recursive: true });
  const { run_id } = await createPlan(request);
  try {
    expect((await request.post("/api/runs/" + run_id + "/playback", { data: { speed: 120 } })).ok()).toBe(true);
    expect((await request.post("/api/runs/" + run_id + "/start")).ok()).toBe(true);
    await page.goto("/#/warehouse");
    const int = async (id: string) => parseInt(((await page.getByTestId(id).textContent()) ?? "0").trim(), 10);
    await expect.poll(() => int("status-processed"), { timeout: 90_000 }).toBeGreaterThan(450);
    await expect.poll(() => int("acc-queue"), { timeout: 60_000 }).toBeGreaterThan(1);
    const scene = page.getByTestId("conveyor");
    const frames: Array<{ processed: number; queue: number; drawn: number }> = [];
    for (let i = 0; i < 3; i++) {
      await scene.screenshot({ path: OUT + "/scene-" + i + ".png" });
      frames.push({
        processed: await int("status-processed"),
        queue: await int("acc-queue"),
        drawn: Number(await scene.getAttribute("data-drawn-packages")),
      });
      await page.waitForTimeout(700);
    }
    await page.screenshot({ path: OUT + "/live-floor.png" });
    const box = await scene.boundingBox();
    writeFileSync(OUT + "/frames.json", JSON.stringify({ frames, scene_box: box }, null, 2));
    console.log("SCENE_FRAMES " + JSON.stringify({ frames, scene_box: box }));
    expect(frames[2].processed).toBeGreaterThan(frames[0].processed);
  } finally {
    await cleanupRun(request, run_id);
  }
});
