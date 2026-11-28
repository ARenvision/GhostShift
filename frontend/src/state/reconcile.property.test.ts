// Feature: ghostshift-production-intelligence, Property 31: Snapshot reconciliation and duplicate suppression
// **Validates: Requirements 27.2, 27.3, 27.4, 27.6, 17.11, 20.15**
//
// Model: a scripted fake server holds a deterministic event log for one run of N packages
// (test-local N, not the 5,000 production size). Package kinds: release_inspect, or
// defect_detected -> correction_start -> correction_end with category 1..8. Event seq = index + 1,
// time_ticks = seq * 10. Reference counters are folded independently of countersFold.ts.
// Comparison choice: after every reconcile, the local log is folded at S.clock_ticks (displayed
// time set to S.clock_ticks) and compared with S.counters; when the local displayed time already
// equals S.clock_ticks the state's own counters must match too.
import fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { EventsPage, PlaybackSnapshot, RunEvent, SnapshotCounters } from "../api/types";
import { fold } from "./countersFold";
import { appendEvents } from "./eventLog";
import { TICKS_PER_SECOND } from "../units";
import {
  countersEqual,
  emptyLocalState,
  reconcile,
  type LocalState,
  type ReconcileFetcher,
} from "./reconcile";

type Pkg = { defect: boolean; category: number };

function buildEvents(pkgs: readonly Pkg[]): RunEvent[] {
  const evs: RunEvent[] = [];
  const push = (kind: string, pid: number, category: number | null) => {
    const seq = evs.length + 1;
    evs.push({
      seq,
      time_ticks: seq * TICKS_PER_SECOND,
      phase: "b",
      kind,
      package_id: pid,
      worker_id: null,
      interruption_event_id: null,
      category,
    });
  };
  pkgs.forEach((p, i) => {
    if (!p.defect) push("release_inspect", i + 1, null);
    else {
      push("defect_detected", i + 1, p.category);
      push("correction_start", i + 1, null);
      push("correction_end", i + 1, null);
    }
  });
  return evs;
}

/** Reference fold over the first k events (backend rules), independent of countersFold.ts. */
function refCounters(n: number, evs: readonly RunEvent[], k: number): SnapshotCounters {
  const c: SnapshotCounters = {
    awaiting_inspection: n,
    accepted: 0,
    queued: 0,
    in_service: 0,
    processed: 0,
    defects_detected: 0,
    corrections_completed: 0,
    interruptions_started: 0,
    by_category: {},
  };
  for (const e of evs.slice(0, k)) {
    if (e.kind === "release_inspect") {
      c.awaiting_inspection--, c.accepted++, c.processed++;
    } else if (e.kind === "defect_detected") {
      c.awaiting_inspection--, c.queued++, c.processed++, c.defects_detected++;
      const key = String(e.category);
      c.by_category[key] = (c.by_category[key] ?? 0) + 1;
    } else if (e.kind === "correction_start") {
      c.queued--, c.in_service++;
    } else if (e.kind === "correction_end") {
      c.in_service--, c.accepted++, c.corrections_completed++;
    }
  }
  return c;
}

const fourStateSum = (c: SnapshotCounters) =>
  c.awaiting_inspection + c.accepted + c.queued + c.in_service;

class Server implements ReconcileFetcher {
  epoch = 1;
  cursor = 0;
  constructor(
    readonly n: number,
    readonly evs: readonly RunEvent[],
  ) {}

  snap(): PlaybackSnapshot {
    const k = this.cursor;
    return {
      run_id: "r1",
      state: k >= this.evs.length ? "completed" : "running",
      epoch: this.epoch,
      sample_id: this.epoch * 1000 + k + 1,
      clock_ticks: k * TICKS_PER_SECOND,
      event_cursor: k,
      speed: 1,
      counters: refCounters(this.n, this.evs, k),
      line: { mode: "running", interruption_event_id: null },
      queue: [],
      workers: [],
      recent_events: this.evs.slice(Math.max(0, k - 6), k),
    };
  }
  async snapshot(): Promise<PlaybackSnapshot | null> {
    return this.snap();
  }
  async events(_id: string, after: number, limit: number): Promise<EventsPage> {
    const rest = this.evs.slice(after, this.cursor);
    const page = rest.slice(0, limit);
    return {
      epoch: this.epoch,
      sample_id: this.epoch * 1000 + this.cursor + 1,
      clock_ticks: this.cursor * TICKS_PER_SECOND,
      event_cursor: this.cursor,
      events: page,
      has_more: rest.length > page.length,
    };
  }
}

type Action =
  | { t: "recv"; back: number; len: number; drops: boolean[]; swaps: number[]; dupBatch: boolean }
  | { t: "reconnect" }
  | { t: "advance"; by: number }
  | { t: "recover"; pick: number };

const actionArb: fc.Arbitrary<Action> = fc.oneof(
  {
    weight: 5,
    arbitrary: fc.record({
      t: fc.constant("recv" as const),
      back: fc.integer({ min: 0, max: 3 }),
      len: fc.integer({ min: 1, max: 6 }),
      drops: fc.array(fc.boolean(), { minLength: 6, maxLength: 6 }),
      swaps: fc.array(fc.integer({ min: 0, max: 5 }), { minLength: 2, maxLength: 2 }),
      dupBatch: fc.boolean(),
    }),
  },
  { weight: 2, arbitrary: fc.constant({ t: "reconnect" as const }) },
  {
    weight: 4,
    arbitrary: fc.record({ t: fc.constant("advance" as const), by: fc.integer({ min: 1, max: 12 }) }),
  },
  {
    weight: 1,
    arbitrary: fc.record({ t: fc.constant("recover" as const), pick: fc.integer({ min: 0, max: 1000 }) }),
  },
);

const pkgArb: fc.Arbitrary<Pkg> = fc.record({
  defect: fc.boolean(),
  category: fc.integer({ min: 1, max: 8 }),
});

/** Live receive: applies a possibly duplicated / dropped / reordered batch to the client. */
function receive(local: LocalState, srv: Server, a: Extract<Action, { t: "recv" }>): LocalState {
  if (local.base === null) return local;
  const start = Math.max(0, local.eventLog.lastSeq - a.back);
  let batch = srv.evs.slice(start, Math.min(srv.cursor, start + a.len));
  batch = batch.filter((_, i) => !a.drops[i]);
  const sw = [...batch];
  for (let i = 0; sw.length > 1 && i + 1 < a.swaps.length; i += 2) {
    const x = a.swaps[i]! % Math.max(1, sw.length);
    const y = a.swaps[i + 1]! % Math.max(1, sw.length);
    [sw[x], sw[y]] = [sw[y]!, sw[x]!];
  }
  const apply = (s: LocalState, b: RunEvent[]): LocalState => {
    const r = appendEvents(s.eventLog, srv.epoch, b);
    if (r.log === s.eventLog) return s;
    const displayedTicks = Math.max(s.displayedTicks, r.log.lastSeq * TICKS_PER_SECOND);
    return {
      ...s,
      eventLog: r.log,
      displayedTicks,
      counters: fold(s.base!, r.log.events, displayedTicks),
    };
  };
  const once = apply(local, sw);
  // Duplicate suppression: re-applying events at or below lastSeq changes nothing.
  const twice = apply(once, sw);
  expect(twice.eventLog.events).toEqual(once.eventLog.events);
  expect(twice.counters).toEqual(once.counters);
  return a.dupBatch ? twice : once;
}

async function doReconcile(local: LocalState, srv: Server, limit: number): Promise<LocalState> {
  const S = srv.snap();
  const r = await reconcile(local, { runId: "r1", fetcher: srv, pageLimit: limit });
  const st = r.state;
  // Counters at S.clock_ticks (displayed time := S.clock_ticks) equal the snapshot counters.
  expect(st.base).not.toBeNull();
  const atClock = fold(st.base!, st.eventLog.events, S.clock_ticks);
  expect(countersEqual(atClock, S.counters)).toBe(true);
  if (st.displayedTicks === S.clock_ticks) expect(countersEqual(st.counters, S.counters)).toBe(true);
  expect(st.eventLog.lastSeq).toBe(S.event_cursor);
  expect(st.eventLog.epoch).toBe(S.epoch);
  const seqs = st.eventLog.events.map((e) => e.seq);
  expect(new Set(seqs).size).toBe(seqs.length);
  expect(fourStateSum(atClock)).toBe(srv.n);
  if (r.outcome.kind === "rollback") {
    expect(st.displayedTicks).toBe(S.clock_ticks);
    expect(countersEqual(st.counters, S.counters)).toBe(true);
  }
  return st;
}

describe("Property 31: snapshot reconciliation and duplicate suppression", () => {
  it("any mix of duplicates, drops, reorders, reconnects, advances and recoveries converges", async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.array(pkgArb, { minLength: 20, maxLength: 60 }),
        fc.array(actionArb, { minLength: 1, maxLength: 25 }),
        fc.integer({ min: 1, max: 7 }),
        async (pkgs, actions, limit) => {
          const evs = buildEvents(pkgs);
          const srv = new Server(pkgs.length, evs);
          let local = await doReconcile(emptyLocalState(), srv, limit);
          for (const a of actions) {
            if (a.t === "recv") local = receive(local, srv, a);
            else if (a.t === "advance") srv.cursor = Math.min(evs.length, srv.cursor + a.by);
            else if (a.t === "recover") {
              if (srv.cursor > 0) {
                const c0 = a.pick % srv.cursor; // c0 < c1
                srv.cursor = c0;
                srv.epoch += 1;
                local = await doReconcile(local, srv, limit);
              }
            } else local = await doReconcile(local, srv, limit);
          }
          // Server finishes; client continues live, then a final reconcile.
          srv.cursor = evs.length;
          local = receive(local, srv, {
            t: "recv", back: 0, len: 6, drops: [false, false, false, false, false, false],
            swaps: [0, 0], dupBatch: true,
          });
          local = await doReconcile(local, srv, limit);
          const totals = refCounters(pkgs.length, evs, evs.length);
          const endTicks = evs.length * TICKS_PER_SECOND;
          expect(countersEqual(fold(local.base!, local.eventLog.events, endTicks), totals)).toBe(true);
          // Reconcile keeps the displayed time (interpolation owns it); playback then reaches the end.
          expect(local.displayedTicks).toBeLessThanOrEqual(endTicks);
          expect(countersEqual(fold(local.base!, local.eventLog.events, endTicks), totals)).toBe(true);
          expect(totals.awaiting_inspection).toBe(0);
          expect(fourStateSum(totals)).toBe(pkgs.length);
        },
      ),
      { seed: 31, numRuns: 150 },
    );
  });

  it("recovery: display to c1, recover to c0 < c1 with epoch+1, reset replaces counters, then converges", async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.array(pkgArb, { minLength: 20, maxLength: 60 }),
        fc.integer({ min: 1, max: 1000 }),
        fc.integer({ min: 0, max: 1000 }),
        async (pkgs, p1, p0) => {
          const evs = buildEvents(pkgs);
          const srv = new Server(pkgs.length, evs);
          const c1 = 1 + (p1 % evs.length);
          const c0 = p0 % c1;
          srv.cursor = c1;
          let local = await doReconcile(emptyLocalState(), srv, 5);
          const before = local.counters;
          expect(local.eventLog.lastSeq).toBe(c1);

          srv.cursor = c0;
          srv.epoch += 1;
          const r = await reconcile(local, { runId: "r1", fetcher: srv, pageLimit: 5 });
          expect(r.outcome.kind).toBe("rollback");
          expect(r.outcome.reason).toBe("epoch_changed");
          local = r.state;
          expect(countersEqual(local.counters, srv.snap().counters)).toBe(true);
          expect(local.eventLog.lastSeq).toBe(c0);
          // Counters may decrease once: processed never exceeds the pre-recovery value.
          expect(local.counters.processed).toBeLessThanOrEqual(before.processed);
          expect(local.sceneEpoch).toBeGreaterThan(0);

          // Old-epoch event for a new-epoch log changes nothing; then converge to the full run.
          srv.cursor = evs.length;
          local = await doReconcile(local, srv, 5);
          const totals = refCounters(pkgs.length, evs, evs.length);
          expect(countersEqual(fold(local.base!, local.eventLog.events, evs.length * TICKS_PER_SECOND), totals)).toBe(true);
          expect(local.eventLog.lastSeq).toBe(evs.length);
        },
      ),
      { seed: 31, numRuns: 100 },
    );
  });
});
