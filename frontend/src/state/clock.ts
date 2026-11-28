// Clock state reducer driven by committed samples and snapshots. No timer (DDR-13).
// Displayed time comes from interpolation, not from this module.
import type { PlaybackSnapshot } from "../api/types";
import type { CommittedSample } from "./samples";

export interface ClockState {
  readonly epoch: number | null;
  readonly sampleId: number;
  readonly state: string;
  readonly speed: number;
  readonly latestCommittedClock: number;
}

export type ClockAction =
  | { readonly type: "sample"; readonly sample: CommittedSample }
  | { readonly type: "snapshot"; readonly snapshot: PlaybackSnapshot };

export function initialClockState(): ClockState {
  return { epoch: null, sampleId: 0, state: "planned", speed: 1, latestCommittedClock: 0 };
}

export function clockReducer(s: ClockState, action: ClockAction): ClockState {
  if (action.type === "snapshot") {
    // Authoritative: may move the clock backwards (roll back).
    const n = action.snapshot;
    return {
      epoch: n.epoch,
      sampleId: n.sample_id,
      state: n.state,
      speed: n.speed,
      latestCommittedClock: n.clock_ticks,
    };
  }
  const p = action.sample;
  if (s.epoch !== null && p.epoch < s.epoch) return s;
  if (s.epoch === null || p.epoch > s.epoch) {
    return {
      epoch: p.epoch,
      sampleId: p.sample_id,
      state: p.state,
      speed: p.speed,
      latestCommittedClock: p.clock_ticks,
    };
  }
  if (p.sample_id <= s.sampleId) return s;
  return {
    epoch: s.epoch,
    sampleId: p.sample_id,
    state: p.state,
    speed: p.speed,
    latestCommittedClock: Math.max(s.latestCommittedClock, p.clock_ticks),
  };
}
