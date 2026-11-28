import { test, expect } from "@playwright/test";
import { pathToFileURL } from "node:url";
import path from "node:path";

test("chromium renders a static page", async ({ page }) => {
  const file = path.resolve(process.cwd(), "e2e", "static.html");
  await page.goto(pathToFileURL(file).href);
  await expect(page.locator("h1")).toHaveText("Ghostshift smoke");
});
