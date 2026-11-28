import { describe, expect, it } from "vitest";
import type { PlaybackSnapshot } from "../api/types";
import { clockReducer, initialClockState } from "./clock";
import type { CommittedSample } from "./samples";

const sample = (epoch: number, id: number, clock: number, state = "running"): CommittedSample => ({
  epoch,
  sample_id: id,
  clock_ticks: clock,
  event_cursor: id,
  state,
  speed: 2,
  arrivedAt: id,
});

const snap = (epoch: number, id: number, clock: number): PlaybackSnapshot =>
  ({ epoch, sample_id: id, clock_ticks: clock, state: "paused", speed: 4 }) as PlaybackSnapshot;

describe("clock reducer", () => {
  it("adopts samples and never moves the clock back within an epoch", () => {
    let s = clockReducer(initialClockState(), { type: "sample", sample: sample(1, 1, 500) });
    s = clockReducer(s, { type: "sample", sample: sample(1, 2, 400) });
    expect(s.latestCommittedClock).toBe(500);
    expect(s.sampleId).toBe(2);
    expect(s.speed).toBe(2);
  });

  it("ignores stale sample ids and older epochs", () => {
    let s = clockReducer(initialClockState(), { type: "sample", sample: sample(2, 5, 900) });
    const same = clockReducer(s, { type: "sample", sample: sample(2, 4, 950) });
    expect(same).toBe(s);
    s = clockReducer(s, { type: "sample", sample: sample(1, 9, 990) });
    expect(s.latestCommittedClock).toBe(900);
  });

  it("lets a snapshot roll the clock back and sets state", () => {
    let s = clockReducer(initialClockState(), { type: "sample", sample: sample(1, 3, 900) });
    s = clockReducer(s, { type: "snapshot", snapshot: snap(2, 1, 100) });
    expect(s).toMatchObject({ epoch: 2, latestCommittedClock: 100, state: "paused", speed: 4 });
  });

  it("holds the pause position", () => {
    let s = clockReducer(initialClockState(), { type: "sample", sample: sample(1, 1, 300, "paused") });
    s = clockReducer(s, { type: "sample", sample: sample(1, 2, 300, "paused") });
    expect(s.latestCommittedClock).toBe(300);
    expect(s.state).toBe("paused");
  });
});
