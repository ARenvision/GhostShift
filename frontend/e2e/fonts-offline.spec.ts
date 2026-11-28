// Offline font check (Task 20.2). Bundled fonts (Barlow, IBM Plex Mono) must load from the local app
// with no external requests. Fonts are loaded explicitly because Chromium only loads a face when
// rendered text uses it, and not every view renders mono text.
import { test, expect, type Page } from "@playwright/test";

const LOCAL_HOSTS = new Set(["127.0.0.1", "localhost"]);

const VIEWS: { name: string; hash: string; heading: string; monoRendered: boolean }[] = [
  { name: "warehouse", hash: "#/warehouse", heading: "Warehouse", monoRendered: false },
  { name: "guide", hash: "#/guide", heading: "How to use GhostShift", monoRendered: false },
  // Results and History show tables built from the generated e2e runs (theme.css: td and .mono use mono).
  { name: "results", hash: "#/results", heading: "Results", monoRendered: true },
  { name: "history", hash: "#/history", heading: "History", monoRendered: true },
];

type FaceInfo = { family: string; status: string; weight: string };

const strip = (family: string) => family.replace(/["']/g, "").trim();

async function loadFaces(page: Page) {
  return page.evaluate(async () => {
    const info = (f: FontFace) => ({ family: f.family, status: f.status, weight: f.weight });
    const b = await document.fonts.load("16px Barlow");
    const m = await document.fonts.load('16px "IBM Plex Mono"');
    const loaded: Record<string, number> = {};
    document.fonts.forEach((f) => {
      if (f.status === "loaded") {
        const fam = f.family.replace(/["']/g, "").trim();
        loaded[fam] = (loaded[fam] ?? 0) + 1;
      }
    });
    return {
      barlow: b.map(info),
      mono: m.map(info),
      loaded,
      checkBarlow: document.fonts.check("16px Barlow"),
      checkMono: document.fonts.check('16px "IBM Plex Mono"'),
      bodyFamily: getComputedStyle(document.body).fontFamily,
    };
  });
}

test.describe("offline fonts", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name !== "laptop-1366x768", "Single-project font check.");
  });

  for (const view of VIEWS) {
    test(`${view.name} loads bundled fonts locally with no external requests`, async ({ page }) => {
      const aborted: string[] = [];
      await page.route("**/*", async (route) => {
        const url = route.request().url();
        if (/^(data|blob|about):/i.test(url)) return route.continue();
        let host = "";
        try {
          host = new URL(url).hostname;
        } catch {
          /* unparsable URL is treated as external */
        }
        if (LOCAL_HOSTS.has(host)) return route.continue();
        aborted.push(url);
        return route.abort();
      });

      const fontUrls: string[] = [];
      page.on("request", (req) => {
        if (req.resourceType() === "font") fontUrls.push(req.url());
      });

      await page.goto(`/${view.hash}`);
      await expect(page.getByRole("heading", { level: 2, name: view.heading })).toBeVisible();

      const faces = await loadFaces(page);

      // Each load() returns faces of exactly the requested family, all loaded.
      expect(faces.barlow.length, "Barlow faces returned").toBeGreaterThanOrEqual(1);
      expect(faces.mono.length, "IBM Plex Mono faces returned").toBeGreaterThanOrEqual(1);
      expect(faces.barlow.some((f: FaceInfo) => strip(f.family) === "Barlow")).toBe(true);
      expect(faces.mono.some((f: FaceInfo) => strip(f.family) === "IBM Plex Mono")).toBe(true);
      for (const f of faces.barlow as FaceInfo[]) expect(f.status, `Barlow ${f.weight}`).toBe("loaded");
      for (const f of faces.mono as FaceInfo[]) expect(f.status, `IBM Plex Mono ${f.weight}`).toBe("loaded");
      expect(faces.loaded["Barlow"] ?? 0, "loaded Barlow faces in document.fonts").toBeGreaterThanOrEqual(1);
      expect(faces.loaded["IBM Plex Mono"] ?? 0, "loaded IBM Plex Mono faces in document.fonts").toBeGreaterThanOrEqual(1);

      // Supplementary only.
      expect(faces.checkBarlow, "document.fonts.check Barlow").toBe(true);
      expect(faces.checkMono, "document.fonts.check IBM Plex Mono").toBe(true);

      // Request locality.
      expect(fontUrls.length, `font requests: ${fontUrls.join(", ")}`).toBeGreaterThanOrEqual(1);
      for (const u of fontUrls) {
        expect(LOCAL_HOSTS.has(new URL(u).hostname), `font request is local: ${u}`).toBe(true);
      }
      expect(fontUrls.some((u) => /barlow/i.test(u)), "a Barlow woff2 was requested").toBe(true);
      expect(fontUrls.some((u) => /ibm-plex-mono/i.test(u)), "an IBM Plex Mono woff2 was requested").toBe(true);
      expect(aborted, `aborted external requests: ${aborted.join(", ")}`).toEqual([]);

      // Rendered usage: Barlow is the body face on every view.
      expect(strip(faces.bodyFamily.split(",")[0]), "body font family").toBe("Barlow");

      // Mono rendered usage only where the view already renders td or .mono elements.
      if (view.monoRendered) {
        const el = page.locator(".table-scroll td, .chart-table-scroll td, .mono").first();
        await el.waitFor({ state: "attached" });
        const used = await el.evaluate((node) => {
          const s = getComputedStyle(node);
          const shorthand = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
          return { family: s.fontFamily, shorthand, check: document.fonts.check(shorthand) };
        });
        expect(used.family, "mono element font-family").toContain("IBM Plex Mono");
        expect(used.check, `document.fonts.check(${used.shorthand})`).toBe(true);
      }
    });
  }
});
