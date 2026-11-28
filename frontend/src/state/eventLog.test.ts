import { describe, expect, it } from "vitest";
import type { PlaybackSnapshot, RunEvent } from "../api/types";
import { appendEvents, emptyEventLog, resetFromSnapshot } from "./eventLog";

const ev = (seq: number): RunEvent => ({
  seq,
  time_ticks: seq,
  phase: "b",
  kind: "release_inspect",
  package_id: seq,
  worker_id: null,
  interruption_event_id: null,
  category: null,
});

const snap = (epoch: number, cursor: number, recent: RunEvent[]): PlaybackSnapshot =>
  ({ epoch, event_cursor: cursor, recent_events: recent }) as unknown as PlaybackSnapshot;

describe("eventLog", () => {
  it("resets from a snapshot and appends in order", () => {
    const log = resetFromSnapshot(snap(1, 2, [ev(2), ev(1)]));
    expect(log.lastSeq).toBe(2);
    expect(log.events.map((e) => e.seq)).toEqual([1, 2]);
    const r = appendEvents(log, 1, [ev(3), ev(4)]);
    expect(r.log.lastSeq).toBe(4);
    expect(r.gap).toBeNull();
  });

  it("ignores duplicates and changes nothing", () => {
    const log = resetFromSnapshot(snap(1, 3, [ev(1), ev(2), ev(3)]));
    const r = appendEvents(log, 1, [ev(2), ev(3)]);
    expect(r.duplicates).toBe(2);
    expect(r.log).toBe(log);
  });

  it("sorts out-of-order arrivals in a batch", () => {
    const log = resetFromSnapshot(snap(1, 0, []));
    const r = appendEvents(log, 1, [ev(3), ev(1), ev(2)]);
    expect(r.log.events.map((e) => e.seq)).toEqual([1, 2, 3]);
  });

  it("reports a gap and stores only the contiguous prefix", () => {
    const log = resetFromSnapshot(snap(1, 1, [ev(1)]));
    const r = appendEvents(log, 1, [ev(2), ev(4), ev(5)]);
    expect(r.gap).toEqual({ expectedSeq: 3, receivedSeq: 4 });
    expect(r.log.lastSeq).toBe(2);
  });

  it("ignores a batch of another epoch until an explicit reset", () => {
    const log = resetFromSnapshot(snap(1, 5, [ev(5)]));
    const r = appendEvents(log, 2, [ev(6)]);
    expect(r.epochMismatch).toBe(true);
    expect(r.log).toBe(log);
    const reset = resetFromSnapshot(snap(2, 2, [ev(1), ev(2)]));
    expect(reset.epoch).toBe(2);
    expect(reset.lastSeq).toBe(2);
    expect(appendEvents(reset, 2, [ev(3)]).log.lastSeq).toBe(3);
  });

  it("requires a reset before first use", () => {
    expect(appendEvents(emptyEventLog(), 1, [ev(1)]).epochMismatch).toBe(true);
  });
});
