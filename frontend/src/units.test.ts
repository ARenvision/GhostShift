import { describe, expect, it } from "vitest";
import golden from "../../backend/tests/fixtures/units_golden.json";
import {
  IDEAL_LINE_TICKS,
  SHIFT_SECONDS,
  SHIFT_TICKS,
  TICKS_PER_HOUR,
  TICKS_PER_MINUTE,
  TICKS_PER_SECOND,
  employeeTicksToHours,
  formatDuration,
  formatEmployeeHours,
  ticksToMinutes,
  ticksToSeconds,
} from "./units";

function frac(text: string): number {
  const [num, den] = text.split("/");
  return den === undefined ? Number(num) : Number(num) / Number(den);
}

describe("units.ts mirrors the backend golden vectors", () => {
  it("has the backend constants", () => {
    const c = golden.constants;
    expect(TICKS_PER_SECOND).toBe(c.TICKS_PER_SECOND);
    expect(TICKS_PER_MINUTE).toBe(c.TICKS_PER_MINUTE);
    expect(TICKS_PER_HOUR).toBe(c.TICKS_PER_HOUR);
    expect(SHIFT_TICKS).toBe(c.SHIFT_TICKS);
    expect(SHIFT_SECONDS).toBe(c.SHIFT_SECONDS);
    expect(IDEAL_LINE_TICKS).toBe(c.IDEAL_LINE_TICKS);
  });

  it.each(golden.vectors)("converts $ticks ticks", (v) => {
    expect(ticksToSeconds(v.ticks)).toBeCloseTo(frac(v.seconds), 9);
    expect(ticksToMinutes(v.ticks)).toBeCloseTo(frac(v.minutes), 9);
    expect(employeeTicksToHours(v.ticks)).toBeCloseTo(frac(v.employee_hours), 9);
  });

  it("formats durations and labor labels", () => {
    expect(formatDuration(SHIFT_TICKS)).toBe("8:00:00");
    expect(formatDuration(IDEAL_LINE_TICKS)).toBe("6:40:00");
    expect(formatEmployeeHours(frac("40/3"))).toBe("13.33 modeled assigned employee-hours");
  });
});
