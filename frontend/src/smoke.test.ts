import { describe, expect, it } from "vitest";
import fc from "fast-check";

describe("frontend toolchain smoke", () => {
  it("runs vitest in jsdom", () => {
    expect(document.createElement("div").tagName).toBe("DIV");
  });
  it("runs fast-check", () => {
    fc.assert(fc.property(fc.integer(), (n) => n + 0 === n));
  });
});
