import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { EventsPage, PlaybackSnapshot, RunEvent, SnapshotCounters } from "../api/types";
import { emptyLocalState, reconcile, type LocalState, type ReconcileFetcher } from "./reconcile";
import { TICKS_PER_SECOND } from "../units";

const counters = (o: Partial<SnapshotCounters> = {}): SnapshotCounters => ({
  awaiting_inspection: 5,
  accepted: 0,
  queued: 0,
  in_service: 0,
  processed: 0,
  defects_detected: 0,
  corrections_completed: 0,
  interruptions_started: 0,
  by_category: {},
  ...o,
});

const ev = (seq: number, kind = "release_inspect", category: number | null = null): RunEvent => ({
  seq,
  time_ticks: seq * TICKS_PER_SECOND,
  phase: "b",
  kind,
  package_id: seq,
  worker_id: null,
  interruption_event_id: null,
  category,
});

/** Snapshot after `n` release_inspect events (cursor n, clock n*10). */
const snapAfter = (n: number, epoch = 1, extra: Partial<PlaybackSnapshot> = {}): PlaybackSnapshot => ({
  run_id: "r1",
  state: "running",
  epoch,
  sample_id: n + 1,
  clock_ticks: n * TICKS_PER_SECOND,
  event_cursor: n,
  speed: 1,
  counters: counters({ awaiting_inspection: 5 - n, accepted: n, processed: n }),
  line: { mode: "running", interruption_event_id: null },
  queue: [],
  workers: [],
  recent_events: Array.from({ length: n }, (_, i) => ev(i + 1)),
  ...extra,
});

interface Fake extends ReconcileFetcher {
  calls: { after: number; limit: number }[];
  snapshots: number;
}

function fake(
  snap: PlaybackSnapshot | null,
  all: RunEvent[] = [],
  opts: { onEvents?: () => EventsPage | never } = {},
): Fake {
  const f: Fake = {
    calls: [],
    snapshots: 0,
    snapshot: async () => {
      f.snapshots += 1;
      return snap;
    },
    events: async (_id, after, limit) => {
      f.calls.push({ after, limit });
      if (opts.onEvents) return opts.onEvents();
      const rest = all.filter((e) => e.seq > after);
      const page = rest.slice(0, limit);
      return {
        epoch: snap!.epoch,
        sample_id: snap!.sample_id,
        clock_ticks: snap!.clock_ticks,
        event_cursor: snap!.event_cursor,
        events: page,
        has_more: rest.length > page.length,
      };
    },
  };
  return f;
}

const deps = (fetcher: ReconcileFetcher, pageLimit?: number) => ({ runId: "r1", fetcher, pageLimit });

async function loaded(n: number, epoch = 1): Promise<LocalState> {
  const r = await reconcile(emptyLocalState(), deps(fake(snapAfter(n, epoch))));
  return r.state;
}

describe("reconcile rollback triggers", () => {
  it("initial load rolls back to the snapshot", async () => {
    const r = await reconcile(emptyLocalState(), deps(fake(snapAfter(2))));
    expect(r.outcome).toEqual({ kind: "rollback", reason: "initial" });
    expect(r.state.eventLog.lastSeq).toBe(2);
    expect(r.state.eventLog.epoch).toBe(1);
    expect(r.state.displayedTicks).toBe(20);
    expect(r.state.counters.accepted).toBe(2);
    expect(r.state.sceneEvents.map((e) => e.seq)).toEqual([1, 2]);
    expect(r.state.sceneEpoch).toBe(1);
  });

  it("rolls back on epoch change", async () => {
    const local = await loaded(3, 1);
    const r = await reconcile(local, deps(fake(snapAfter(5, 2))));
    expect(r.outcome).toEqual({ kind: "rollback", reason: "epoch_changed" });
    expect(r.state.eventLog.epoch).toBe(2);
    expect(r.state.sceneEpoch).toBe(local.sceneEpoch + 1);
  });

  it("rolls back when the snapshot cursor is behind local lastSeq; counters may decrease", async () => {
    const local = await loaded(4);
    const r = await reconcile(local, deps(fake(snapAfter(2))));
    expect(r.outcome).toEqual({ kind: "rollback", reason: "cursor_behind" });
    expect(r.state.eventLog.lastSeq).toBe(2);
    expect(r.state.counters.accepted).toBeLessThan(local.counters.accepted);
    expect(r.state.displayedTicks).toBe(20);
  });

  it("rolls back when the snapshot clock is behind the latest committed clock", async () => {
    const local = await loaded(3);
    const s = snapAfter(3, 1, { clock_ticks: 25 });
    const r = await reconcile(local, deps(fake(s)));
    expect(r.outcome).toEqual({ kind: "rollback", reason: "clock_behind" });
    expect(r.state.displayedTicks).toBe(25);
    expect(r.state.clock.latestCommittedClock).toBe(25);
    expect(r.state.samples.samples).toEqual([]);
  });

  it("a null snapshot (planned run) yields an empty local state", async () => {
    const local = await loaded(3);
    const r = await reconcile(local, deps(fake(null)));
    expect(r.outcome).toEqual({ kind: "rollback", reason: "planned" });
    expect(r.state.eventLog.events).toEqual([]);
    expect(r.state.base).toBeNull();
    expect(r.state.displayedTicks).toBe(0);
    expect(r.state.sceneEpoch).toBe(local.sceneEpoch + 1);
  });
});

describe("reconcile append path", () => {
  it("appends missing events in order and keeps the scene epoch", async () => {
    const local = await loaded(1);
    const f = fake(snapAfter(3), [ev(1), ev(2), ev(3)]);
    const r = await reconcile(local, deps(f));
    expect(r.outcome).toEqual({ kind: "append", reason: "events_appended" });
    expect(f.calls[0]!.after).toBe(1);
    expect(r.state.eventLog.events.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(r.state.sceneEpoch).toBe(local.sceneEpoch);
    expect(r.state.clock.latestCommittedClock).toBe(30);
  });

  it("is a noop when already up to date", async () => {
    const local = await loaded(2);
    const f = fake(snapAfter(2), [ev(1), ev(2)]);
    const r = await reconcile(local, deps(f));
    expect(r.outcome).toEqual({ kind: "noop", reason: "up_to_date" });
    expect(f.calls).toHaveLength(0);
    expect(r.state.eventLog).toBe(local.eventLog);
  });

  it("ignores duplicate events returned by the server", async () => {
    // Displayed time already at 30 ticks (event 3's time), so the fold reveals it (DDR-13 item 5).
    const local = { ...(await loaded(2)), displayedTicks: 30 };
    const f = fake(snapAfter(3), [ev(1), ev(2), ev(3)], {
      onEvents: () => ({
        epoch: 1,
        sample_id: 4,
        clock_ticks: 30,
        event_cursor: 3,
        events: [ev(2), ev(3)],
        has_more: false,
      }),
    });
    const r = await reconcile(local, deps(f));
    expect(r.outcome.kind).toBe("append");
    expect(r.state.eventLog.events.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(r.state.counters.accepted).toBe(3);
  });

  it("follows has_more across pages", async () => {
    const local = await loaded(0);
    const all = [1, 2, 3, 4, 5].map((n) => ev(n));
    const f = fake(snapAfter(5), all);
    const r = await reconcile(local, deps(f, 2));
    expect(f.calls.map((c) => c.after)).toEqual([0, 2, 4]);
    expect(r.outcome.kind).toBe("append");
    expect(r.state.eventLog.lastSeq).toBe(5);
  });

  it("rolls back to the snapshot in CURSOR_AHEAD details", async () => {
    const local = await loaded(1);
    const detail = snapAfter(2, 1);
    const f = fake(snapAfter(3), [], {
      onEvents: () => {
        throw new ApiError(409, "CURSOR_AHEAD", "ahead", { snapshot: detail });
      },
    });
    const r = await reconcile(local, deps(f));
    expect(r.outcome).toEqual({ kind: "rollback", reason: "cursor_ahead" });
    expect(r.state.eventLog.lastSeq).toBe(2);
    expect(r.state.displayedTicks).toBe(20);
  });

  it("rethrows other API errors", async () => {
    const local = await loaded(1);
    const f = fake(snapAfter(3), [], {
      onEvents: () => {
        throw new ApiError(500, "INTERNAL", "boom");
      },
    });
    await expect(reconcile(local, deps(f))).rejects.toThrow("boom");
  });

  it("treats a sequence gap as a rollback", async () => {
    const local = await loaded(1);
    const f = fake(snapAfter(3), [ev(1), ev(3)]);
    const r = await reconcile(local, deps(f));
    expect(r.outcome.kind).toBe("rollback");
    expect(r.outcome.reason).toBe("sequence_gap");
    expect(r.state.eventLog.lastSeq).toBe(3);
  });

  it("treats a fold mismatch as a rollback with a diagnostic", async () => {
    const local = await loaded(1);
    const bad = snapAfter(3, 1, {
      counters: counters({ awaiting_inspection: 2, accepted: 2, processed: 3 }),
    });
    const r = await reconcile(local, deps(fake(bad, [ev(1), ev(2), ev(3)])));
    expect(r.outcome.kind).toBe("rollback");
    expect(r.outcome.reason).toBe("fold_mismatch");
    expect(r.outcome.diagnostic).toContain("fold");
    expect(r.state.counters).toEqual(bad.counters);
    expect(r.state.sceneEpoch).toBe(local.sceneEpoch + 1);
  });

  it("folds defect_detected categories to match the snapshot", async () => {
    // Displayed time at 20 ticks so both appended events (10, 20) are revealed by the fold.
    const local = { ...(await loaded(0)), displayedTicks: 20 };
    const s = snapAfter(2, 1, {
      counters: counters({
        awaiting_inspection: 3,
        accepted: 1,
        queued: 1,
        processed: 2,
        defects_detected: 1,
        by_category: { "3": 1 },
      }),
      recent_events: [],
    });
    const r = await reconcile(local, deps(fake(s, [ev(1), ev(2, "defect_detected", 3)])));
    expect(r.outcome.kind).toBe("append");
    expect(r.state.counters.by_category["3"]).toBe(1);
  });
});
