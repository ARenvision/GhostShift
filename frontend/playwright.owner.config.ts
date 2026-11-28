// Check of a READ-ONLY COPY of the owner's database, served on port 8768 by scripts/e2e_server.py.
// The copy is made with SQLite's backup API from a source opened with mode=ro, and lives under the OS temp dir.
// It never touches the live database and never uses the production port.
// Run: node node_modules\@playwright\test\cli.js test -c playwright.owner.config.ts
import { rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";

const OWNER_COPY_PORT = 8768;
const TMP_DIR = path.join(os.tmpdir(), "ghostshift-owner-copy");
const TMP_DB = path.join(TMP_DIR, "owner-copy.sqlite3");

// Remove the temporary copy directory when the main Playwright process exits (workers have a worker index).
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
  testDir: "e2e-owner",
  reporter: "list",
  workers: 1,
  retries: 0,
  fullyParallel: false,
  timeout: 120_000,
  use: {
    browserName: "chromium",
    baseURL: `http://127.0.0.1:${OWNER_COPY_PORT}`,
    viewport: { width: 1366, height: 768 },
  },
  webServer: {
    command: `..\\.venv\\Scripts\\python.exe ..\\scripts\\e2e_server.py --port ${OWNER_COPY_PORT} --db "${TMP_DB}" --copy-from ..\\data\\ghostshift.sqlite3`,
    url: `http://127.0.0.1:${OWNER_COPY_PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
