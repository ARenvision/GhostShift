// First-run (empty history) end-to-end check. Separate from playwright.config.ts: its own server,
// seeded with 0 runs (e2e_server.py --seed-count 0), on port 8767 with an isolated temporary database.
// Run: npx playwright test -c playwright.firstrun.config.ts
import { rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";

const PORT = 8767;
const TMP_DIR = path.join(os.tmpdir(), "ghostshift-e2e-firstrun");
const TMP_DB = path.join(TMP_DIR, "firstrun.sqlite3");
const BASE = "http://127.0.0.1:" + PORT;

if (process.env.TEST_WORKER_INDEX === undefined) {
  process.on("exit", () => {
    try {
      rmSync(TMP_DIR, { recursive: true, force: true });
    } catch {
      /* best effort: the file may still be locked by the stopping server */
    }
  });
}

export default defineConfig({
  testDir: "e2e-firstrun",
  reporter: "line",
  workers: 1,
  fullyParallel: false,
  timeout: 180_000,
  use: { browserName: "chromium", baseURL: BASE, viewport: { width: 1366, height: 768 } },
  webServer: {
    command:
      "..\\.venv\\Scripts\\python.exe ..\\scripts\\e2e_server.py --seed-count 0 --port " + PORT + ' --db "' + TMP_DB + '"',
    url: BASE + "/api/health",
    reuseExistingServer: false,
    timeout: 300_000,
  },
});
