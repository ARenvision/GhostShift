import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { StalenessBanner, startDisabledReason } from "./StalenessBanner";

afterEach(cleanup);

describe("StalenessBanner", () => {
  it("renders nothing when the forecast is current", () => {
    const { container } = render(<StalenessBanner stale={false} onRefresh={() => {}} refreshing={false} />);
    expect(container.textContent).toBe("");
  });

  it("explains staleness and calls onRefresh", () => {
    const onRefresh = vi.fn();
    render(<StalenessBanner stale onRefresh={onRefresh} refreshing={false} />);
    expect(screen.getByRole("alert").textContent).toContain("out of date");
    fireEvent.click(screen.getByRole("button", { name: "Refresh forecast" }));
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it("disables the button while refreshing", () => {
    render(<StalenessBanner stale onRefresh={() => {}} refreshing />);
    expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("startDisabledReason", () => {
  it("allows Start only when current and no active run", () => {
    expect(startDisabledReason(false, null)).toBeNull();
    expect(startDisabledReason(true, null)).toContain("out of date");
    expect(startDisabledReason(false, "run-1")).toContain("run-1");
    expect(startDisabledReason(true, true)).toContain("Active_Run");
  });
});
