import { describe, expect, it } from "vitest";
import { BASE_RATE, displayedTicks, type InterpolationSample } from "./interpolation";
import { SHIFT_TICKS, TICKS_PER_SECOND } from "../units";

const opts = { renderDelay: 1 };
// DDR-17: speed s = s simulated seconds per wall-second. At 60x one wall-second is 600 ticks.
const X = 60;

function s(
  arrivedAt: number,
  clock_ticks: number,
  extra: Partial<InterpolationSample> = {},
): InterpolationSample {
  return { epoch: 1, clock_ticks, state: "running", speed: X, arrivedAt, ...extra };
}

describe("displayedTicks", () => {
  it("BASE_RATE is real time, the same rate as the Backend RunClock", () => {
    expect(BASE_RATE).toBe(TICKS_PER_SECOND);
  });

  it("interpolates between prev and next, capped at next", () => {
    const xs = [s(0, 0), s(1, 600), s(2, 1200)];
    expect(displayedTicks(xs, 1.5, opts)).toBe(300);
    expect(displayedTicks(xs, 1.9, { renderDelay: 1 })).toBe(540);
    const fast = [s(0, 0, { speed: 2 * X }), s(1, 600)];
    expect(displayedTicks(fast, 1.4, opts)).toBeCloseTo(480, 6);
    expect(displayedTicks(fast, 1.9, opts)).toBe(600);
  });

  it("with no next sample, never exceeds the latest clock", () => {
    expect(displayedTicks([s(0, 0), s(1, 600)], 2.5, opts)).toBe(600);
  });

  it("holds at the first sample before q reaches it", () => {
    expect(displayedTicks([s(5, 100), s(6, 700)], 5.5, opts)).toBe(100);
  });

  it("returns previous ticks or zero with no samples", () => {
    expect(displayedTicks([], 3, opts)).toBe(0);
    expect(displayedTicks([], 3, { ...opts, previous: { epoch: 1, ticks: 40 } })).toBe(40);
  });

  describe("pause and resume", () => {
    const base = [s(0, 0), s(1, 600), s(2, 1200, { state: "paused", speed: 0 })];

    it("advances to the pause position within 250 ms, then holds", () => {
      expect(displayedTicks(base, 2, opts)).toBe(600);
      expect(displayedTicks(base, 2.125, opts)).toBe(900);
      expect(displayedTicks(base, 2.25, opts)).toBe(1200);
      expect(displayedTicks(base, 10, opts)).toBe(1200);
    });

    it("jumps immediately under reduced motion", () => {
      expect(displayedTicks(base, 2, { ...opts, reducedMotion: true })).toBe(1200);
    });

    it("holds after resume until a later sample provides next", () => {
      const resumed = [...base, s(5, 1200)];
      expect(displayedTicks(resumed, 5.5, opts)).toBe(1200);
      expect(displayedTicks(resumed, 7, opts)).toBe(1200);
      const later = [...resumed, s(6, 1800)];
      expect(displayedTicks(later, 6.5, opts)).toBe(1500);
    });
  });

  it("jumps to T_finish on a completed sample", () => {
    const xs = [s(0, 0), s(1, SHIFT_TICKS, { state: "completed", speed: 0 })];
    expect(displayedTicks(xs, 1.1, opts)).toBe(SHIFT_TICKS);
  });

  describe("monotonicity and epochs", () => {
    it("does not go below previous within an epoch", () => {
      const xs = [s(0, 0), s(1, 600)];
      expect(displayedTicks(xs, 1.5, { ...opts, previous: { epoch: 1, ticks: 450 } })).toBe(450);
    });

    it("ignores previous from another epoch and uses only the newest epoch", () => {
      const xs = [s(0, 0), s(1, 600), s(3, 0, { epoch: 2 })];
      expect(displayedTicks(xs, 3.5, { ...opts, previous: { epoch: 1, ticks: 900 } })).toBe(0);
    });
  });

  it("smoke: bounded by latest and non-decreasing over wall time", () => {
    const xs = [s(0, 0), s(1, 500, { speed: 3 * X }), s(2.7, 900, { speed: 0.5 * X }), s(4, 2000)];
    let prev = 0;
    for (let w = 0; w <= 8; w += 0.05) {
      const d = displayedTicks(xs, w, { ...opts, previous: { epoch: 1, ticks: prev } });
      expect(d).toBeLessThanOrEqual(2000);
      expect(d).toBeGreaterThanOrEqual(prev);
      prev = d;
    }
  });
});
