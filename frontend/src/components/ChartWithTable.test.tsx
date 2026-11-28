import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { ChartWithTable } from "./ChartWithTable";

afterEach(cleanup);

const data = [
  { run: "R1", minutes: 410, packages: 120 },
  { run: "R2", minutes: 432, packages: 150 },
];
const series = [
  { key: "minutes" as const, label: "Finish", unit: "min" },
  { key: "packages" as const, label: "Affected packages", unit: "packages" },
];

describe("ChartWithTable", () => {
  it("toggles a table with the same values and units in headers", () => {
    render(<ChartWithTable title="Finish by run" data={data} series={series} xKey="run" chart="bar" />);
    const btn = screen.getByRole("button", { name: "Show table" });
    expect(btn.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("table")).toBeNull();

    fireEvent.click(btn);
    const toggled = screen.getByRole("button", { name: "Hide table" });
    expect(toggled.getAttribute("aria-expanded")).toBe("true");
    const table = screen.getByRole("table");
    expect(within(table).getByText("Finish (min)")).toBeTruthy();
    expect(within(table).getByText("Affected packages (packages)")).toBeTruthy();
    for (const row of data) {
      expect(within(table).getByText(row.run)).toBeTruthy();
      expect(within(table).getByText(String(row.minutes))).toBeTruthy();
      expect(within(table).getByText(String(row.packages))).toBeTruthy();
    }
    expect(table.closest(".chart-table-scroll")).not.toBeNull();

    fireEvent.click(toggled);
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("gives the chart a text equivalent naming each series and unit", () => {
    render(<ChartWithTable title="Trend" data={data} series={series} xKey="run" chart="line" />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toBe("Trend: Finish (min), Affected packages (packages)");
  });
});
