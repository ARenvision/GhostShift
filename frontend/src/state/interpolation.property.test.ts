// Feature: ghostshift-production-intelligence, Property 30: Buffered interpolation bounds
// **Validates: Requirements 27.1, 27.5, 17.12, 17.10**
import fc from "fast-check";
import { describe, it } from "vitest";
import {
  BASE_RATE,
  PAUSE_ADVANCE_SECONDS,
  displayedTicks,
  type InterpolationSample,
} from "./interpolation";
import { SHIFT_TICKS } from "../units";

/** Tolerance for the "equals" assertions only (ticks); bound and monotonic checks are exact. */
const EPS = 1e-6;
const RENDER_DELAY = 1;
const SPEEDS = [1, 2, 4, 8, 16, 60, 120, 250, 500];

const stepArb = fc.record({
  interval: fc.double({ min: 0.5, max: 1.8, noNaN: true }),
  speedIdx: fc.integer({ min: 0, max: SPEEDS.length - 1 }),
  frac: fc.double({ min: 0, max: 1, noNaN: true }),
  act: fc.integer({ min: 0, max: 9 }),
});

const scenarioArb = fc.record({
  steps: fc.array(stepArb, { minLength: 2, maxLength: 24 }),
  epochChangeAt: fc.option(fc.integer({ min: 1, max: 20 }), { nil: null }),
  epochClockFrac: fc.double({ min: 0, max: 0.5, noNaN: true }),
  complete: fc.boolean(),
  reducedMotion: fc.boolean(),
  wallIncrements: fc.array(fc.double({ min: 0.01, max: 0.7, noNaN: true }), {
    minLength: 5,
    maxLength: 40,
  }),
});

type Scenario = typeof scenarioArb extends fc.Arbitrary<infer T> ? T : never;

function buildSamples(sc: Scenario): InterpolationSample[] {
  const out: InterpolationSample[] = [];
  let epoch = 1;
  let at = 0;
  let clock = 0;
  let speed = 1;
  let state = "running";
  out.push({ epoch, clock_ticks: clock, state, speed, arrivedAt: at });
  sc.steps.forEach((st, idx) => {
    at += st.interval;
    if (sc.epochChangeAt === idx + 1) {
      epoch = 2;
      clock = Math.floor(sc.epochClockFrac * clock);
      state = "running";
      speed = SPEEDS[st.speedIdx];
      out.push({ epoch, clock_ticks: clock, state, speed, arrivedAt: at });
      return;
    }
    // Advance is bounded by what the previous sample's speed allows over this interval.
    const allowed = speed * BASE_RATE * st.interval;
    clock = Math.min(SHIFT_TICKS - 1, clock + Math.floor(st.frac * allowed));
    if (state === "running") {
      if (st.act <= 2) {
        state = "paused";
        speed = 0;
      } else {
        speed = SPEEDS[st.speedIdx];
      }
    } else if (st.act <= 4) {
      // Resume (paused clock does not advance while paused).
      state = "running";
      speed = SPEEDS[st.speedIdx];
    }
    out.push({ epoch, clock_ticks: clock, state, speed, arrivedAt: at });
  });
  if (sc.complete) {
    at += 1;
    out.push({ epoch, clock_ticks: SHIFT_TICKS, state: "completed", speed: 0, arrivedAt: at });
  }
  return out;
}

// Paused samples must not advance the clock: fix up so a paused-to-paused or resume step keeps the pause position.
function normalize(samples: InterpolationSample[]): InterpolationSample[] {
  const out: InterpolationSample[] = [];
  for (const s of samples) {
    const p = out[out.length - 1];
    if (p && p.epoch === s.epoch && p.state === "paused" && s.state !== "completed") {
      out.push({ ...s, clock_ticks: p.clock_ticks });
    } else {
      out.push(s);
    }
  }
  return out;
}

describe("Property 30: buffered interpolation bounds", () => {
  it("holds for random samples, jitter, speed changes, pauses, completion and epochs", () => {
    fc.assert(
      fc.property(scenarioArb, (sc) => {
        const samples = normalize(buildSamples(sc));
        const lastArrival = samples[samples.length - 1].arrivedAt;
        let previous: { epoch: number | string; ticks: number } | undefined;
        let w = 0;
        for (let k = 0; w <= lastArrival + 3; k++) {
          const arrived = samples.filter((s) => s.arrivedAt <= w);
          const d = displayedTicks(arrived, w, {
            renderDelay: RENDER_DELAY,
            previous,
            reducedMotion: sc.reducedMotion,
          });
          if (arrived.length > 0) {
            const latest = arrived[arrived.length - 1];
            const cur = arrived.filter((s) => s.epoch === latest.epoch);
            // Exact bound: never above the latest committed clock (no event beyond it can be counted).
            if (d > latest.clock_ticks) throw new Error(`d=${d} > latest=${latest.clock_ticks} at w=${w}`);
            // Exact monotonicity within an epoch.
            if (previous && previous.epoch === latest.epoch && d < previous.ticks) {
              throw new Error(`d decreased ${previous.ticks} -> ${d} at w=${w}`);
            }
            if (d < 0) throw new Error(`d negative at w=${w}`);
            // Before the first sample of the epoch (running), d equals that sample's clock.
            if (latest.state === "running" && w - RENDER_DELAY < cur[0].arrivedAt && !previous) {
              if (Math.abs(d - cur[0].clock_ticks) > EPS) throw new Error(`first-sample hold failed at w=${w}`);
            }
            if (latest.state === "paused") {
              let first = cur.length - 1;
              while (
                first > 0 &&
                cur[first - 1].state === "paused" &&
                cur[first - 1].clock_ticks === latest.clock_ticks
              ) {
                first--;
              }
              const elapsed = w - cur[first].arrivedAt;
              if (sc.reducedMotion || elapsed >= PAUSE_ADVANCE_SECONDS) {
                if (Math.abs(d - latest.clock_ticks) > EPS) {
                  throw new Error(`pause position not reached: d=${d} pos=${latest.clock_ticks} elapsed=${elapsed}`);
                }
              }
            }
            if (latest.state === "completed" && Math.abs(d - SHIFT_TICKS) > EPS) {
              throw new Error(`completed d=${d} != T_finish`);
            }
            previous = { epoch: latest.epoch, ticks: d };
          }
          w += sc.wallIncrements[k % sc.wallIncrements.length];
        }
        return true;
      }),
      { numRuns: 300, seed: 30, endOnFailure: false },
    );
  });
});
