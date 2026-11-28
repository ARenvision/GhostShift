import { rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";

// Dedicated e2e port (never the production 8765) and an isolated temporary database.
const E2E_PORT = 8766;
const TMP_DIR = path.join(os.tmpdir(), "ghostshift-e2e");
const TMP_DB = path.join(TMP_DIR, "e2e.sqlite3");

// Remove the temporary database directory when the main Playwright process exits.
// Workers also load this file, so only the main process (no worker index) registers it.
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
  testDir: "e2e",
  reporter: "line",
  workers: 1,
  fullyParallel: false,
  timeout: 60_000,
  use: {
    browserName: "chromium",
    baseURL: `http://127.0.0.1:${E2E_PORT}`,
  },
  // DDR-6 viewport targets.
  projects: [
    { name: "laptop-1366x768", use: { viewport: { width: 1366, height: 768 } } },
    { name: "desktop-1920x1080", use: { viewport: { width: 1920, height: 1080 } } },
    { name: "narrow-390x844", use: { viewport: { width: 390, height: 844 } } },
    { name: "tablet-768x1024", use: { viewport: { width: 768, height: 1024 } } },
  ],
  webServer: {
    command: `..\\.venv\\Scripts\\python.exe ..\\scripts\\e2e_server.py --port ${E2E_PORT} --db "${TMP_DB}"`,
    url: `http://127.0.0.1:${E2E_PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 300_000,
  },
});
