import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Accumulator } from "./Accumulator";
import { PlaybackControls } from "./PlaybackControls";
import { StatusBar, overtimeStatus } from "./StatusBar";
import type { SnapshotCounters } from "../api/types";
import { SHIFT_TICKS, TICKS_PER_MINUTE } from "../units";

afterEach(cleanup);

const counters: SnapshotCounters = {
  awaiting_inspection: 4000,
  accepted: 900,
  queued: 4,
  in_service: 1,
  processed: 1000,
  defects_detected: 105,
  corrections_completed: 20,
  interruptions_started: 2,
  by_category: { "1": 10, "3": 7, "8": 1 },
};

describe("Accumulator", () => {
  it("shows all eight categories and the totals", () => {
    render(<Accumulator counters={counters} queueSize={4} />);
    for (let c = 1; c <= 8; c++) expect(screen.getByTestId(`category-${c}`)).toBeTruthy();
    expect(screen.getByTestId("category-count-1").textContent).toBe("10");
    expect(screen.getByTestId("category-count-2").textContent).toBe("0");
    expect(screen.getByTestId("category-count-8").textContent).toBe("1");
    expect(screen.getByText("Total affected packages")).toBeTruthy();
    expect(screen.getByTestId("acc-affected").textContent).toBe("105");
    expect(screen.getByTestId("acc-discovered").textContent).toBe("105");
    expect(screen.getByTestId("acc-completed").textContent).toBe("20");
    expect(screen.getByTestId("acc-queue").textContent).toBe("4");
    expect(screen.getByTestId("acc-interruptions").textContent).toBe("2");
  });
});

describe("Accumulator wording", () => {
  it("says affected packages and never failed or defect", () => {
    const { container } = render(<Accumulator counters={counters} queueSize={4} />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/affected packages/i);
    expect(text).not.toMatch(/failed/i);
    expect(text).not.toMatch(/defect/i);
  });
});

describe("StatusBar", () => {
  it("shows counts, line state, time, progress and overtime status as text", () => {
    render(
      <StatusBar
        processed={1000}
        accepted={900}
        lineLabel="Line running"
        lineRunning
        displayedTicks={SHIFT_TICKS + TICKS_PER_MINUTE}
        runState="running"
      />,
    );
    expect(screen.getByTestId("status-processed").textContent).toBe("1000 of 5000");
    expect(screen.getByTestId("status-accepted").textContent).toBe("900");
    expect(screen.getByTestId("status-line").textContent).toBe("Line running");
    expect(screen.getByTestId("status-time").textContent).toContain("8:01:00");
    expect(screen.getByText(/Progress: 20%/)).toBeTruthy();
    expect(screen.getByTestId("status-overtime").textContent).toContain("Overtime: +0:01:00");
  });

  it("treats the shift end tick as inclusive, not overtime", () => {
    expect(overtimeStatus(SHIFT_TICKS, true).overtime).toBe(false);
    expect(overtimeStatus(SHIFT_TICKS + 1, true).overtime).toBe(true);
    expect(overtimeStatus(0, true).text).toContain("Within shift time");
  });
});

describe("PlaybackControls", () => {
  function setup(runState: string, speed = 1) {
    const h = { onPause: vi.fn(), onResume: vi.fn(), onSpeed: vi.fn(), onFinish: vi.fn() };
    render(<PlaybackControls runState={runState} speed={speed} {...h} />);
    return h;
  }

  it("calls pause, speed and finish while running", () => {
    const h = setup("running", 2);
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Playback speed" }), { target: { value: "8" } });
    fireEvent.click(screen.getByRole("button", { name: "Finish immediately" }));
    expect(h.onPause).toHaveBeenCalledTimes(1);
    expect(h.onSpeed).toHaveBeenCalledWith(8);
    expect(h.onFinish).toHaveBeenCalledTimes(1);
    expect((screen.getByRole("combobox", { name: "Playback speed" }) as HTMLSelectElement).value).toBe("2");
    expect(screen.getByRole("button", { name: "Demo (500x)" }).getAttribute("aria-pressed")).toBe("false");
    expect((screen.getByRole("button", { name: "Resume" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByTestId("finish-paused-note")).toBeNull();
  });

  it("calls resume while paused and offers nine speeds and the Demo preset", () => {
    const h = setup("paused");
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(h.onResume).toHaveBeenCalledTimes(1);
    expect((screen.getByRole("button", { name: "Pause" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByRole("option").map((o) => o.getAttribute("value"))).toEqual(["1", "2", "4", "8", "16", "60", "120", "250", "500"]);
    fireEvent.click(screen.getByRole("button", { name: "Demo (500x)" }));
    expect(h.onSpeed).toHaveBeenCalledWith(500);
    const finish = screen.getByRole("button", { name: "Finish immediately" }) as HTMLButtonElement;
    expect(finish.disabled).toBe(true);
    expect(finish.getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByTestId("finish-paused-note").textContent).toBe("Resume to finish immediately.");
    fireEvent.click(finish);
    expect(h.onFinish).not.toHaveBeenCalled();
  });

  it("marks the Demo preset as selected at 500", () => {
    setup("running", 500);
    expect(screen.getByRole("button", { name: "Demo (500x)" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("disables everything once the run is completed", () => {
    setup("completed");
    expect((screen.getByRole("combobox", { name: "Playback speed" }) as HTMLSelectElement).disabled).toBe(true);
    for (const b of screen.getAllByRole("button")) expect((b as HTMLButtonElement).disabled).toBe(true);
  });
});
