import fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { RunEvent, SnapshotCounters } from "../api/types";
import { fold } from "./countersFold";
import { TICKS_PER_SECOND } from "../units";

const TOTAL = 5000;

const mk = (
  seq: number,
  time: number,
  kind: string,
  pkg: number | null,
  worker: number | null = null,
  category: number | null = null,
): RunEvent => ({
  seq,
  time_ticks: time,
  phase: "b",
  kind,
  package_id: pkg,
  worker_id: worker,
  interruption_event_id: kind.startsWith("interruption") ? 1 : null,
  category,
});

const zero = (): SnapshotCounters => ({
  awaiting_inspection: TOTAL,
  accepted: 0,
  queued: 0,
  in_service: 0,
  processed: 0,
  defects_detected: 0,
  corrections_completed: 0,
  interruptions_started: 0,
  by_category: { "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 0, "7": 0, "8": 0 },
});

const sum4 = (c: SnapshotCounters) => c.awaiting_inspection + c.accepted + c.queued + c.in_service;

const events: RunEvent[] = [
  mk(1, 10, "release_inspect", 1),
  mk(2, 20, "defect_detected", 2, null, 3),
  mk(3, 20, "correction_start", 2, 1),
  mk(4, 30, "interruption_start", 3),
  mk(5, 40, "defect_detected", 3, null, 5),
  mk(6, 50, "correction_end", 2, 1),
  mk(7, 60, "release_inspect", 4),
  mk(8, 70, "interruption_end", null),
];

describe("countersFold", () => {
  const s1 = {
    event_cursor: 2,
    counters: {
      ...zero(),
      awaiting_inspection: 4998,
      accepted: 1,
      queued: 1,
      processed: 2,
      defects_detected: 1,
      by_category: { ...zero().by_category, "3": 1 },
    },
  };

  it("equals a later hand-built snapshot", () => {
    const later: SnapshotCounters = {
      awaiting_inspection: 4996,
      accepted: 3,
      queued: 1,
      in_service: 0,
      processed: 4,
      defects_detected: 2,
      corrections_completed: 1,
      interruptions_started: 1,
      by_category: { ...zero().by_category, "3": 1, "5": 1 },
    };
    expect(fold(s1, events, 70)).toEqual(later);
    expect(sum4(later)).toBe(TOTAL);
  });

  it("counts only events after the cursor and at or before the displayed time (inclusive)", () => {
    expect(fold(s1, events, 29).in_service).toBe(1);
    expect(fold(s1, events, 29).interruptions_started).toBe(0);
    expect(fold(s1, events, 30).interruptions_started).toBe(1);
    expect(fold(s1, events, 2)).toEqual(s1.counters);
  });

  it("does not mutate the snapshot", () => {
    const before = JSON.stringify(s1);
    fold(s1, events, 70);
    expect(JSON.stringify(s1)).toBe(before);
  });

  it("keeps the four-state invariant and matches a mid-stream snapshot (property)", () => {
    const pkgArb = fc.array(fc.record({ defect: fc.boolean(), cat: fc.integer({ min: 1, max: 8 }) }), {
      minLength: 1,
      maxLength: 40,
    });
    fc.assert(
      fc.property(pkgArb, fc.nat(100), fc.nat(100), (pkgs, kPct, tPct) => {
        const raw: Array<[number, number, string, number]> = [];
        const categories: Record<number, number> = {};
        pkgs.forEach((p, i) => {
          const id = i + 1;
          const t = id * TICKS_PER_SECOND;
          categories[id] = p.cat;
          if (!p.defect) raw.push([t, 0, "release_inspect", id]);
          else {
            raw.push([t, 0, "defect_detected", id]);
            raw.push([t + 1, 1, "correction_start", id]);
            raw.push([t + 5, 2, "correction_end", id]);
          }
        });
        raw.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
        const evs = raw.map((r, i) =>
          mk(i + 1, r[0], r[2], r[3], null, r[2] === "defect_detected" ? categories[r[3]]! : null),
        );
        const k = Math.floor((kPct / 100) * evs.length);
        const maxT = evs[evs.length - 1]!.time_ticks;
        const base = k === 0 ? 0 : evs[k - 1]!.time_ticks;
        const t = base + Math.floor(((maxT - base) * tPct) / 100);
        const direct = fold({ event_cursor: 0, counters: zero() }, evs, t);
        const atK = fold({ event_cursor: 0, counters: zero() }, evs.slice(0, k), base);
        const viaSnapshot = fold({ event_cursor: k, counters: atK }, evs, t);
        expect(sum4(direct)).toBe(TOTAL);
        expect(viaSnapshot).toEqual(direct);
      }),
    );
  });
});
