// Look at the Warehouse served from a READ-ONLY COPY of the owner's database (port 8768, see
// playwright.owner.config.ts). Every non-GET request is aborted and reported. Nothing is clicked.
import { test, expect, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";

const OUT = "../docs/checks/warehouse";

async function shot(page: Page, file: string): Promise<void> {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
  await page.screenshot({ path: OUT + "/" + file });
}

async function layout(page: Page, w: number, h: number): Promise<void> {
  const m = await page.evaluate(() => {
    const rect = (sel: string) => document.querySelector(sel)?.getBoundingClientRect() ?? null;
    const scene = rect('[data-testid="conveyor"]');
    const side = rect(".warehouse-page .live-side");
    const main = rect("main");
    const footer = rect('[data-testid="progress-footer"]');
    return {
      scene_w: scene ? scene.width : null,
      scene_h: scene ? scene.height : null,
      side_w: side ? side.width : null,
      gap_px: scene && side ? side.left - scene.right : null,
      main_w: main ? main.width : null,
      ratio: scene && main ? +(scene.width / main.width).toFixed(3) : null,
      footer_bottom: footer ? footer.bottom : null,
      viewport_h: window.innerHeight,
    };
  });
  console.log(`OWNER_COPY_LAYOUT_${w}x${h} ` + JSON.stringify(m));
}

test("owner copy warehouse, read only", async ({ page, baseURL, request }) => {
  expect(baseURL, "owner-copy check must target the isolated copy").toBe("http://127.0.0.1:8768");
  expect(page.url()).toBe("about:blank");
  mkdirSync(OUT, { recursive: true });

  const blocked: string[] = [];
  await page.route("**/*", (r) => {
    if (r.request().method() === "GET") return r.continue();
    blocked.push(r.request().method() + " " + r.request().url());
    return r.abort();
  });

  // GET-only look at what the copy contains (no assertions on the values).
  const getJson = async (url: string): Promise<unknown> => {
    const res = await request.get(url);
    const text = await res.text();
    try {
      return { status: res.status(), body: JSON.parse(text) };
    } catch {
      return { status: res.status(), text: text.slice(0, 300) };
    }
  };
  const summarize = (r: unknown): unknown => {
    const body = (r as { body?: { runs?: Array<{ run_id: string; state: string }> } }).body;
    return body?.runs ? body.runs.map((x) => `${x.run_id}:${x.state}`) : r;
  };
  console.log(
    "OWNER_COPY_RUNS " +
      JSON.stringify({
        active: await getJson("/api/runs/active"),
        all: summarize(await getJson("/api/runs")),
        paused: summarize(await getJson("/api/runs?state=paused")),
        running: summarize(await getJson("/api/runs?state=running")),
        workspace: await getJson("/api/workspace"),
      }),
  );

  await page.goto("/#/warehouse");
  const heading = page.locator('[data-testid="warehouse-banner"]').getByRole("heading");
  await expect(heading).toBeVisible({ timeout: 30_000 });
  const state = await page.locator("section[aria-label=Warehouse]").getAttribute("data-state");
  console.log("OWNER_COPY_BANNER " + (await heading.textContent()) + " | state=" + state);

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
  await shot(page, "owner-copy-1366x768.png");
  await layout(page, 1366, 768);

  await page.setViewportSize({ width: 1867, height: 827 });
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
  await shot(page, "owner-copy-1867x827.png");
  await layout(page, 1867, 827);

  expect(blocked, blocked.join("\n")).toEqual([]);
});
