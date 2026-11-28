// Light check of the DDR-6 layout rules (Requirements 18.1, 18.2). Real viewport checks run in Playwright.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

// Read the file directly: Vitest's CSS handling returns an empty string for `?raw` CSS imports.
const css = readFileSync("src/styles/theme.css", "utf8"); // Vitest runs with the frontend folder as cwd.

function mediaBlock(query: RegExp): string {
  const m = query.exec(css);
  if (!m) return "";
  let depth = 0;
  for (let i = css.indexOf("{", m.index); i < css.length; i++) {
    if (css[i] === "{") depth++;
    if (css[i] === "}" && --depth === 0) return css.slice(m.index, i + 1);
  }
  return "";
}

describe("theme.css layout rules", () => {
  it("collapses to a single column below 720 px", () => {
    const block = mediaBlock(/@media\s*\(max-width:\s*719\.98px\)/);
    expect(block).not.toBe("");
    expect(block).toMatch(/\.app-main[\s\S]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
  });

  it("scrolls tables inside their own container", () => {
    expect(css).toMatch(/\.table-scroll[\s\S]*?overflow-x:\s*auto/);
    expect(css).toMatch(/\.chart-table-scroll/);
  });
});
