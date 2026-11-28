import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";
import { useLivePlayback, type EventSourceLike, type LivePlaybackDeps } from "./useLivePlayback";
import type { EventsPage, PlaybackSnapshot, RunEvent, SnapshotCounters } from "../api/types";
import { SHIFT_TICKS, TICKS_PER_MINUTE, TICKS_PER_SECOND } from "../units";

const M = TICKS_PER_MINUTE;

class FakeEventSource implements EventSourceLike {
  closed = false;
  private readonly listeners = new Map<string, ((ev: MessageEvent) => void)[]>();
  addEventListener(type: string, listener: (ev: MessageEvent) => void): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }
  close(): void {
    this.closed = true;
  }
  emit(type: string, data: unknown, lastEventId = ""): void {
    const ev = { data: JSON.stringify(data), lastEventId } as unknown as MessageEvent;
    for (const l of this.listeners.get(type) ?? []) l(ev);
  }
}

function counters(accepted: number, extra: Partial<SnapshotCounters> = {}): SnapshotCounters {
  return {
    awaiting_inspection: 5000 - accepted,
    accepted,
    queued: 0,
    in_service: 0,
    processed: accepted,
    defects_detected: 0,
    corrections_completed: 0,
    interruptions_started: 0,
    by_category: {},
    ...extra,
  };
}

function snap(over: Partial<PlaybackSnapshot> = {}): PlaybackSnapshot {
  return {
    run_id: "r1",
    state: "running",
    epoch: 1,
    sample_id: 1,
    clock_ticks: M,
    event_cursor: 0,
    speed: 1,
    counters: counters(0),
    line: { mode: "running", interruption_event_id: null },
    queue: [],
    workers: [],
    recent_events: [],
    ...over,
  };
}

function ev(seq: number, time_ticks: number, kind = "release_inspect", category: number | null = null): RunEvent {
  return {
    seq,
    time_ticks,
    phase: "x",
    kind,
    package_id: seq,
    worker_id: null,
    interruption_event_id: null,
    category,
  };
}

interface Harness {
  src: FakeEventSource;
  deps: LivePlaybackDeps;
  setNow: (s: number) => void;
  runFrame: () => void;
  current: { snapshot: PlaybackSnapshot };
  pool: RunEvent[];
  snapshotCalls: () => number;
  eventsCalls: ReturnType<typeof vi.fn>;
}

function harness(initial: PlaybackSnapshot): Harness {
  const src = new FakeEventSource();
  let now = 0;
  let frame: (() => void) | null = null;
  const current = { snapshot: initial };
  const pool: RunEvent[] = [];
  const snapshot = vi.fn(async () => current.snapshot);
  const eventsCalls = vi.fn(
    async (_id: string, after: number): Promise<EventsPage> => ({
      epoch: current.snapshot.epoch,
      sample_id: current.snapshot.sample_id,
      clock_ticks: current.snapshot.clock_ticks,
      event_cursor: current.snapshot.event_cursor,
      events: pool.filter((e) => e.seq > after),
      has_more: false,
    }),
  );
  const deps: LivePlaybackDeps = {
    createEventSource: () => src,
    wallClock: () => now,
    fetcher: { snapshot, events: eventsCalls },
    scheduleFrame: (cb) => {
      frame = cb;
      return 1;
    },
    cancelFrame: () => {
      frame = null;
    },
  };
  return {
    src,
    deps,
    setNow: (s) => {
      now = s;
    },
    runFrame: () => frame?.(),
    current,
    pool,
    snapshotCalls: () => snapshot.mock.calls.length,
    eventsCalls,
  };
}

afterEach(cleanup);

async function setup(h: Harness) {
  const hook = renderHook(() => useLivePlayback("r1", { reducedMotion: false, deps: h.deps }));
  await act(async () => {
    h.src.emit("snapshot", h.current.snapshot, `${h.current.snapshot.epoch}:${h.current.snapshot.event_cursor}`);
    await hook.result.current.idle();
  });
  return hook;
}

async function send(
  h: Harness,
  hook: Awaited<ReturnType<typeof setup>>,
  type: string,
  data: unknown,
  id: string,
) {
  await act(async () => {
    h.src.emit(type, data, id);
    await hook.result.current.idle();
  });
}

describe("useLivePlayback", () => {
  it("snapshot, then events, then samples update the counters", async () => {
    // DDR-17, DDR-9: at 120x one 0.25 s sample interval (also the render delay) is 30 simulated seconds.
    const SPEED = 120;
    const STEP = 0.25 * SPEED * TICKS_PER_SECOND;
    const h = harness(snap({ speed: SPEED }));
    const hook = await setup(h);
    expect(hook.result.current.view.ready).toBe(true);
    expect(hook.result.current.view.displayedTicks).toBe(M);

    await send(h, hook, "event", ev(1, 100), "1:1");
    await send(h, hook, "event", ev(2, 200, "defect_detected", 3), "1:2");
    const c = hook.result.current.view.counters;
    expect(c.accepted).toBe(1);
    expect(c.defects_detected).toBe(1);
    expect(c.processed).toBe(2);
    expect(c.by_category["3"]).toBe(1);

    // Both events lie after the displayed time (M) and at or before the next committed clock (M + STEP).
    await send(h, hook, "event", ev(3, M + STEP / 3), "1:3");
    await send(h, hook, "event", ev(4, M + (5 * STEP) / 6), "1:4");
    expect(hook.result.current.view.counters.accepted).toBe(1); // not yet visible, not yet counted
    h.setNow(0.25);
    await send(
      h,
      hook,
      "sample",
      { epoch: 1, sample_id: 2, clock_ticks: M + STEP, event_cursor: 4, state: "running", speed: SPEED },
      "1:4",
    );
    // Display is one render delay behind: half an interval later the display is M + STEP / 2.
    h.setNow(0.375); // q = 0.375 - 0.25 = 0.125 s: half an interval after the snapshot
    act(() => h.runFrame());
    expect(hook.result.current.view.displayedTicks).toBe(M + STEP / 2);
    expect(hook.result.current.view.counters.accepted).toBe(2);
    h.setNow(0.5); // q = 0.25 s: the committed sample is reached
    act(() => h.runFrame());
    expect(hook.result.current.view.displayedTicks).toBe(M + STEP);
    expect(hook.result.current.view.counters.accepted).toBe(3);
    expect(h.snapshotCalls()).toBe(1);
  });

  it("ignores a duplicate event without reconciling", async () => {
    const h = harness(snap());
    const hook = await setup(h);
    await send(h, hook, "event", ev(1, 100), "1:1");
    await send(h, hook, "event", ev(1, 100), "1:1");
    expect(hook.result.current.view.counters.accepted).toBe(1);
    expect(h.snapshotCalls()).toBe(1);
  });

  it("reconciles on a sequence gap and fetches the missing events", async () => {
    const h = harness(snap());
    const hook = await setup(h);
    await send(h, hook, "event", ev(1, 100), "1:1");
    h.pool.push(ev(1, 100), ev(2, 200), ev(3, 300));
    h.current.snapshot = snap({ sample_id: 2, event_cursor: 3, counters: counters(3) });
    await send(h, hook, "event", ev(3, 300), "1:3");
    expect(h.snapshotCalls()).toBe(2);
    expect(h.eventsCalls).toHaveBeenCalledWith("r1", 1, 500);
    expect(hook.result.current.view.events.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(hook.result.current.view.counters.accepted).toBe(3);
  });

  it("reconciles on a stream error", async () => {
    const h = harness(snap());
    const hook = await setup(h);
    await act(async () => {
      h.src.emit("error", null);
      await hook.result.current.idle();
    });
    expect(h.snapshotCalls()).toBe(2);
    expect(hook.result.current.view.connection).toBe("live");
  });

  it("rolls back on a reset to an earlier authoritative snapshot", async () => {
    const h = harness(snap());
    const hook = await setup(h);
    await send(h, hook, "event", ev(1, 100), "1:1");
    const before = hook.result.current.view;
    expect(before.counters.accepted).toBe(1);

    h.current.snapshot = snap({ epoch: 2, sample_id: 1, clock_ticks: M / 2, event_cursor: 0, counters: counters(0) });
    await send(h, hook, "reset", h.current.snapshot, "2:0");
    const after = hook.result.current.view;
    expect(after.sceneEpoch).toBeGreaterThan(before.sceneEpoch);
    expect(after.displayedTicks).toBe(M / 2);
    expect(after.counters.accepted).toBe(0);
    expect(after.events).toHaveLength(0);
  });

  it("finish reconciles and jumps the display to T_finish", async () => {
    const h = harness(snap());
    const hook = await setup(h);
    await send(h, hook, "event", ev(1, 100), "1:1");
    await send(h, hook, "event", ev(2, 200), "1:2");

    const tFinish = SHIFT_TICKS + M;
    h.current.snapshot = snap({
      state: "completed",
      sample_id: 9,
      clock_ticks: tFinish,
      event_cursor: 2,
      counters: counters(2),
    });
    let called = false;
    await act(async () => {
      await hook.result.current.finish(async () => {
        called = true;
      });
    });
    const v = hook.result.current.view;
    expect(called).toBe(true);
    expect(v.displayedTicks).toBe(tFinish);
    expect(v.runState).toBe("completed");
    expect(v.counters.accepted).toBe(2);
    expect(h.src.closed).toBe(true);
  });
});
