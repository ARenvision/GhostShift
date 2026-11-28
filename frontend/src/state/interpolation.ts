// Buffered interpolation of displayed simulated time (DDR-13 item 2, Requirements 27.5, 17.10, 17.12, 27.1).
// Pure: the same samples, wall time, and options always give the same ticks.
import { TICKS_PER_SECOND } from "../units";

/** Ticks per wall-second at speed 1: real time, the same rate as the Backend RunClock (DDR-17). */
export const BASE_RATE = TICKS_PER_SECOND;

/** Maximum wall-seconds spent advancing to a pause position. */
export const PAUSE_ADVANCE_SECONDS = 0.25;

/** The fields of a committed sample that interpolation needs (structurally compatible with CommittedSample). */
export interface InterpolationSample {
  readonly epoch: number | string;
  readonly clock_ticks: number;
  readonly state: string;
  readonly speed: number;
  /** Wall-seconds at which the sample arrived. */
  readonly arrivedAt: number;
}

export interface InterpolationOptions {
  /** Render delay D in wall-seconds (one sample interval). */
  readonly renderDelay: number;
  /** Last displayed value; enforces monotonicity only when its epoch equals the latest sample's epoch. */
  readonly previous?: { readonly epoch: number | string; readonly ticks: number };
  /** Under reduced motion the pause position is reached immediately. */
  readonly reducedMotion?: boolean;
}

/** Running-state formula at wall time `w`; samples are in arrival order, all of one epoch. */
function runningTicks(
  samples: readonly InterpolationSample[],
  w: number,
  renderDelay: number,
): number {
  const latest = samples[samples.length - 1];
  const q = w - renderDelay;
  if (q < samples[0].arrivedAt) return Math.min(samples[0].clock_ticks, latest.clock_ticks);
  let i = 0;
  for (let k = 0; k < samples.length; k++) {
    if (samples[k].arrivedAt <= q) i = k;
    else break;
  }
  const prev = samples[i];
  const next = samples[i + 1];
  const reached = prev.clock_ticks + prev.speed * BASE_RATE * (q - prev.arrivedAt);
  const bound = next === undefined ? latest.clock_ticks : Math.min(next.clock_ticks, latest.clock_ticks);
  return Math.min(bound, reached);
}

export function displayedTicks(
  samples: readonly InterpolationSample[],
  wallNow: number,
  opts: InterpolationOptions,
): number {
  if (samples.length === 0) return opts.previous?.ticks ?? 0;
  const latestAll = samples[samples.length - 1];
  // Only the newest epoch counts; older epochs are discarded (no monotonic constraint across epochs).
  const epoch = latestAll.epoch;
  const cur = samples.filter((s) => s.epoch === epoch);
  const latest = cur[cur.length - 1];

  let d: number;
  if (latest.state === "completed" || latest.state === "cancelled") {
    // Immediate finish: jump to the committed final clock.
    d = latest.clock_ticks;
  } else if (latest.state === "paused") {
    const pausePos = latest.clock_ticks;
    let first = cur.length - 1;
    while (first > 0 && cur[first - 1].state === "paused" && cur[first - 1].clock_ticks === pausePos) first--;
    const arrived = cur[first].arrivedAt;
    if (opts.reducedMotion) {
      d = pausePos;
    } else {
      const start = Math.min(runningTicks(cur, arrived, opts.renderDelay), pausePos);
      const t = Math.min(1, Math.max(0, (wallNow - arrived) / PAUSE_ADVANCE_SECONDS));
      d = start + (pausePos - start) * t;
    }
  } else {
    d = runningTicks(cur, wallNow, opts.renderDelay);
  }

  d = Math.min(d, latest.clock_ticks);
  const prevShown = opts.previous;
  if (prevShown !== undefined && prevShown.epoch === epoch) {
    d = Math.max(d, Math.min(prevShown.ticks, latest.clock_ticks));
  }
  return d;
}
