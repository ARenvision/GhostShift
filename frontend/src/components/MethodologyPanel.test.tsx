import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MethodologyPanel } from "./MethodologyPanel";
import type { ConfigResponse, Forecast } from "../api/types";
import { IDEAL_LINE_TICKS, SHIFT_TICKS } from "../units";

afterEach(cleanup);

function config(workers: number): ConfigResponse {
  return {
    engine_version: "1.0.0",
    scenario: {
      name: "normal",
      package_count: 5000,
      line_interval_ticks: 48,
      line_operators: 2,
      correction_workers: workers,
      shift_ticks: SHIFT_TICKS,
      ideal_line_ticks: IDEAL_LINE_TICKS,
      ticks_per_second: 10,
      slowdown_speed: [1, 2],
    },
    history_window: { min: 3, max: 10 },
    error_categories: {},
    distributions_text: ["Affected package count is uniform on 100 to 200.", "Interruptions follow checkpoints."],
    labor_label: "modeled assigned employee-hours",
  };
}

const forecast: Forecast = {
  id: "f1",
  method: "neural",
  status: "available",
  unavailable_reason: null,
  fallback_identity: null,
  warnings: [],
  training_example_count: 5,
  categories: [],
  values: [
    {
      outcome: "C",
      raw_value: 500,
      adjusted_value: 470,
      unit: "min",
      adjustments: [{ outcome: "C", rule: "above maximum_finish = line finish + E", before: 500, after: 470 }],
    },
  ],
};

describe("MethodologyPanel", () => {
  it("shows backend distribution text, labor label and bound adjustments", () => {
    render(<MethodologyPanel forecast={forecast} config={config(2)} />);
    expect(screen.getByText("Affected package count is uniform on 100 to 200.")).toBeTruthy();
    expect(screen.getByText("Interruptions follow checkpoints.")).toBeTruthy();
    expect(document.body.textContent).toContain("modeled assigned employee-hours");
    expect(screen.getByLabelText("Bounds applied").textContent).toContain("raw 500, adjusted 470");
    expect(document.body.textContent).toContain("max(line finish, E / r)");
  });

  it("says the maximum bound is conservative when r > 1", () => {
    render(<MethodologyPanel forecast={forecast} config={config(2)} />);
    expect(document.body.textContent).toContain("conservative");
  });

  it("omits the conservative statement when r = 1", () => {
    render(<MethodologyPanel forecast={null} config={config(1)} />);
    expect(document.body.textContent).not.toContain("conservative");
    expect(document.body.textContent).toContain("No bound adjustment");
  });
});
