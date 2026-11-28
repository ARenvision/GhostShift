import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Logo } from "./Logo";

afterEach(cleanup);

describe("Logo", () => {
  it("is decorative beside the wordmark and titled when standalone", () => {
    const { container, rerender } = render(<Logo />);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector("title")).toBeNull();
    rerender(<Logo decorative={false} />);
    expect(screen.getByRole("img", { name: /GhostShift logo/ })).toBeTruthy();
    expect(container.querySelector("image, [href^='http']")).toBeNull();
  });
});
