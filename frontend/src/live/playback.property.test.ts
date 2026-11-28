// Feature: ghostshift-production-intelligence, Property 27: Playback invariance and counter fold
// **Validates: Requirements 17.3, 17.6, 17.7, 17.8, 17.10, 17.11, 17.12, 17.13, 20.15, 27.6**
//
// Model: a scripted fake server owns a deterministic event log for N packages (test-local N of
// 30..120, not the 5,000 production size). Clean packages emit release_inspect; defect packages emit
// defect_detected -> correction_start -> correction_end with category 1..8; some packages are
// preceded by an interruption_start/interruption_end pair. Event times are strictly increasing.
// The server commits samples (one sample advances `speed` simulated minutes), supports pause,
// resume, speed change, epoch reset and /finish (clock = T_finish, final cursor). It emits SSE
// messages to a fake EventSource and answers snapshot and events fetches. Reference counters come
// from an independent fold below, not from countersFold.ts.
// Actions: advance (with drop-event, drop-sample or duplicate delivery), speed change, pause,
// resume, disconnect, reconnect (events replayed after Last-Event-ID, or a reset with epoch bump),
// wall-clock step with jitter, resize, and an optional immediate finish at the end.
import fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { EventsPage, PlaybackSnapshot, RunEvent, SnapshotCounters } from "../api/types";
import { MAX_MOVING, deriveScene } from "../animation/deriveScene";
import { countersEqual, type ReconcileFetcher } from "../state/reconcile";
import { TICKS_PER_MINUTE, TICKS_PER_SECOND } from "../units";
import { LivePlaybackController, type EventSourceLike, type LivePlaybackDeps } from "./useLivePlayback";

// ---------------------------------------------------------------- model

interface Pkg {
  defect: boolean;
  category: number;
  interrupt: boolean;
}

function buildEvents(pkgs: readonly Pkg[], gap: number): RunEvent[] {
  const evs: RunEvent[] = [];
  let nextInterruption = 1;
  const push = (kind: string, pid: number | null, category: number | null, interruption: number | null) => {
    const seq = evs.length + 1;
    evs.push({
      seq,
      time_ticks: seq * gap,
      phase: "b",
      kind,
      package_id: pid,
      worker_id: kind.startsWith("correction") ? 1 : null,
      interruption_event_id: interruption,
      category,
    });
  };
  pkgs.forEach((p, i) => {
    if (p.interrupt) {
      const id = nextInterruption++;
      push("interruption_start", null, null, id);
      push("interruption_end", null, null, id);
    }
    if (!p.defect) push("release_inspect", i + 1, null, null);
    else {
      push("defect_detected", i + 1, p.category, null);
      push("correction_start", i + 1, null, null);
      push("correction_end", i + 1, null, null);
    }
  });
  return evs;
}

/** Reference counters: all events with time <= t (backend rules), independent of countersFold.ts. */
function refAt(n: number, evs: readonly RunEvent[], t: number): SnapshotCounters {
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
  for (const e of evs) {
    if (e.time_ticks > t) break;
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
    } else if (e.kind === "interruption_start") {
      c.interruptions_started++;
    }
  }
  return c;
}

const fourStateSum = (c: SnapshotCounters) => c.awaiting_inspection + c.accepted + c.queued + c.in_service;

interface Msg {
  type: "event" | "sample" | "reset";
  data: unknown;
  id: string;
}

type ServerState = "running" | "paused" | "completed";

class Server implements ReconcileFetcher {
  epoch = 1;
  clock = 0;
  cursor = 0;
  sampleId = 1;
  state: ServerState = "running";
  speed = 1;
  readonly tFinish: number;

  constructor(
    readonly n: number,
    readonly evs: readonly RunEvent[],
  ) {
    this.tFinish = evs[evs.length - 1].time_ticks + TICKS_PER_MINUTE;
  }

  snap(): PlaybackSnapshot {
    const k = this.cursor;
    return {
      run_id: "r1",
      state: this.state,
      epoch: this.epoch,
      sample_id: this.sampleId,
      clock_ticks: this.clock,
      event_cursor: k,
      speed: this.speed,
      counters: refAt(this.n, this.evs, this.clock),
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
    return {
      epoch: this.epoch,
      sample_id: this.sampleId,
      clock_ticks: this.clock,
      event_cursor: this.cursor,
      events: rest.slice(0, limit),
      has_more: rest.length > limit,
    };
  }

  private sampleMsg(): Msg {
    this.sampleId++;
    return {
      type: "sample",
      data: {
        epoch: this.epoch,
        sample_id: this.sampleId,
        clock_ticks: this.clock,
        event_cursor: this.cursor,
        state: this.state,
        speed: this.speed,
      },
      id: `${this.epoch}:${this.cursor}`,
    };
  }
  private eventMsgs(upTo: number): Msg[] {
    const out: Msg[] = [];
    for (let i = this.cursor; i < upTo; i++) {
      out.push({ type: "event", data: this.evs[i], id: `${this.epoch}:${this.evs[i].seq}` });
    }
    this.cursor = Math.max(this.cursor, upTo);
    return out;
  }

  advance(): Msg[] {
    if (this.state !== "running") return [];
    this.clock = Math.min(this.clock + this.speed * TICKS_PER_MINUTE, this.tFinish);
    let upTo = this.cursor;
    while (upTo < this.evs.length && this.evs[upTo].time_ticks <= this.clock) upTo++;
    const msgs = this.eventMsgs(upTo);
    if (this.clock >= this.tFinish) this.state = "completed";
    return [...msgs, this.sampleMsg()];
  }
  setSpeed(s: number): Msg[] {
    if (this.state === "completed") return [];
    this.speed = s;
    return [this.sampleMsg()];
  }
  pause(): Msg[] {
    if (this.state !== "running") return [];
    this.state = "paused";
    return [this.sampleMsg()];
  }
  resume(): Msg[] {
    if (this.state !== "paused") return [];
    this.state = "running";
    return [this.sampleMsg()];
  }
  finish(): Msg[] {
    if (this.state === "completed") return [];
    this.clock = this.tFinish;
    this.state = "completed";
    const msgs = this.eventMsgs(this.evs.length);
    return [...msgs, this.sampleMsg()];
  }
  bumpEpoch(): Msg {
    this.epoch++;
    return { type: "reset", data: this.snap(), id: `${this.epoch}:${this.cursor}` };
  }
  lastSampleMsg(): Msg {
    return {
      type: "sample",
      data: {
        epoch: this.epoch,
        sample_id: this.sampleId,
        clock_ticks: this.clock,
        event_cursor: this.cursor,
        state: this.state,
        speed: this.speed,
      },
      id: `${this.epoch}:${this.cursor}`,
    };
  }
}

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

// ---------------------------------------------------------------- scenario

type Fault = "none" | "dropEvent" | "dropSample" | "dup";

type Action =
  | { type: "advance"; k: number; speed: number; fault: Fault }
  | { type: "speed"; speed: number }
  | { type: "pause" }
  | { type: "resume" }
  | { type: "disconnect" }
  | { type: "reconnect"; reset: boolean; replaySample: boolean }
  | { type: "wall"; dt: number }
  | { type: "resize"; w: number; h: number };

interface Scenario {
  pkgs: Pkg[];
  gap: number;
  actions: Action[];
  finish: boolean;
}

const speedArb = fc.constantFrom(1, 2, 4, 8, 16);
const faultArb = fc.constantFrom<Fault>("none", "none", "none", "dropEvent", "dropSample", "dup");
const actionArb: fc.Arbitrary<Action> = fc.oneof(
  {
    weight: 5,
    arbitrary: fc.record({
      type: fc.constant("advance" as const),
      k: fc.integer({ min: 1, max: 4 }),
      speed: speedArb,
      fault: faultArb,
    }),
  },
  { weight: 2, arbitrary: fc.record({ type: fc.constant("speed" as const), speed: speedArb }) },
  { weight: 1, arbitrary: fc.constant<Action>({ type: "pause" }) },
  { weight: 1, arbitrary: fc.constant<Action>({ type: "resume" }) },
  { weight: 1, arbitrary: fc.constant<Action>({ type: "disconnect" }) },
  {
    weight: 2,
    arbitrary: fc.record({
      type: fc.constant("reconnect" as const),
      reset: fc.boolean(),
      replaySample: fc.boolean(),
    }),
  },
  {
    weight: 5,
    arbitrary: fc
      .integer({ min: 0, max: 3000 })
      .map((ms): Action => ({ type: "wall", dt: ms / 1000 })),
  },
  {
    weight: 2,
    arbitrary: fc.record({
      type: fc.constant("resize" as const),
      w: fc.integer({ min: 200, max: 3000 }),
      h: fc.integer({ min: 120, max: 2000 }),
    }),
  },
);

const pkgArb: fc.Arbitrary<Pkg> = fc.record({
  defect: fc.boolean(),
  category: fc.integer({ min: 1, max: 8 }),
  interrupt: fc.boolean(),
});

const scenarioArb: fc.Arbitrary<Scenario> = fc.record({
  pkgs: fc.array(pkgArb, { minLength: 30, maxLength: 120 }),
  gap: fc.constantFrom(TICKS_PER_SECOND, TICKS_PER_MINUTE / 4),
  actions: fc.array(actionArb, { minLength: 0, maxLength: 24 }),
  finish: fc.boolean(),
});

// ---------------------------------------------------------------- harness

async function runScenario(sc: Scenario): Promise<void> {
  const n = sc.pkgs.length;
  const evs = buildEvents(sc.pkgs, sc.gap);
  const server = new Server(n, evs);
  const src = new FakeEventSource();
  let wall = 0;
  const frame: { cb: (() => void) | null } = { cb: null };
  const link = { connected: true };
  let lastSeen = 0;

  const deps: LivePlaybackDeps = {
    createEventSource: () => src,
    wallClock: () => wall,
    fetcher: server,
    scheduleFrame: (cb) => {
      frame.cb = cb;
      return 1;
    },
    cancelFrame: () => {
      frame.cb = null;
    },
  };
  const ctrl = new LivePlaybackController("r1", deps);

  const deliver = (m: Msg): void => {
    if (!link.connected || src.closed) return;
    if (m.type === "event") lastSeen = Math.max(lastSeen, (m.data as RunEvent).seq);
    src.emit(m.type, m.data, m.id);
  };
  const send = (msgs: Msg[], fault: Fault = "none"): void => {
    let droppedEvent = false;
    for (const m of msgs) {
      if (fault === "dropEvent" && m.type === "event" && !droppedEvent) {
        droppedEvent = true;
        continue;
      }
      if (fault === "dropSample" && m.type === "sample") continue;
      deliver(m);
      if (fault === "dup") deliver(m);
    }
  };
  const reconnect = (reset: boolean, replaySample: boolean): void => {
    link.connected = true;
    if (src.closed) return;
    src.emit("error", null);
    src.emit("open", null);
    if (reset) {
      deliver(server.bumpEpoch());
      return;
    }
    // Last-Event-ID semantics: events after the last id the client saw.
    send(server.evs.slice(lastSeen, server.cursor).map((e) => ({
      type: "event" as const,
      data: e,
      id: `${server.epoch}:${e.seq}`,
    })));
    if (replaySample) deliver(server.lastSampleMsg());
  };

  const check = async (): Promise<void> => {
    await ctrl.idle();
    frame.cb?.();
    const v = ctrl.getView();
    // displayed time never exceeds the committed clock
    expect(v.displayedTicks).toBeLessThanOrEqual(server.clock);
    // counters equal the fold at the displayed time
    const ref = refAt(n, evs, v.displayedTicks);
    if (!countersEqual(v.counters, ref)) expect(v.counters).toEqual(ref);
    expect(fourStateSum(v.counters)).toBe(n);
    // scene is capped, counters are not
    const scene = deriveScene(v.events, v.displayedTicks);
    expect(scene.packages.length).toBeLessThanOrEqual(MAX_MOVING);
  };

  ctrl.start(false);
  src.emit("open", null);
  src.emit("snapshot", server.snap(), "1:0");
  await check();

  for (const a of sc.actions) {
    switch (a.type) {
      case "advance": {
        send(server.setSpeed(a.speed));
        for (let i = 0; i < a.k; i++) send(server.advance(), a.fault);
        break;
      }
      case "speed":
        send(server.setSpeed(a.speed));
        break;
      case "pause":
        send(server.pause());
        break;
      case "resume":
        send(server.resume());
        break;
      case "disconnect":
        link.connected = false;
        break;
      case "reconnect":
        reconnect(a.reset, a.replaySample);
        break;
      case "wall":
        wall += a.dt;
        break;
      case "resize": {
        await ctrl.idle();
        const before = ctrl.getView();
        const s1 = deriveScene(before.events, before.displayedTicks);
        const px = s1.packages.map((p) => ({ x: p.x * a.w, y: p.y * a.h }));
        const s2 = deriveScene(before.events, before.displayedTicks);
        expect(s2).toEqual(s1);
        expect(px).toHaveLength(s1.packages.length);
        expect(ctrl.getView()).toBe(before);
        expect(ctrl.getView().counters).toBe(before.counters);
        break;
      }
    }
    await check();
  }

  const totals = refAt(n, evs, server.tFinish);
  if (sc.finish) {
    wall += 0.5;
    await ctrl.finish(async () => {
      send(server.finish());
    });
    const v = ctrl.getView();
    expect(v.displayedTicks).toBe(server.tFinish);
    expect(v.counters).toEqual(totals);
    await check();
    wall += 5;
    await check();
  } else {
    // Run the server to completion with clean delivery, then reconcile once.
    if (!link.connected) reconnect(false, false);
    send(server.resume());
    send(server.setSpeed(16));
    for (let guard = 0; server.state !== "completed" && guard < 200; guard++) send(server.advance());
    reconnect(false, false);
    wall += 1000;
    await check();
  }
  const v = ctrl.getView();
  expect(v.displayedTicks).toBe(server.tFinish);
  expect(v.counters).toEqual(totals);
  expect(totals.processed).toBe(n);
  expect(fourStateSum(v.counters)).toBe(n);
}

describe("Property 27: playback invariance and counter fold", () => {
  it(
    "final totals match the reference across speed changes, pauses, reconnects, resizes and finish",
    async () => {
      await fc.assert(
        fc.asyncProperty(scenarioArb, async (sc) => {
          await runScenario(sc);
        }),
        { seed: 27, numRuns: 80 },
      );
    },
    60_000,
  );

  it("deriveScene caps moving packages at MAX_MOVING while counters count all packages", () => {
    const n = 120;
    const pkgs: Pkg[] = Array.from({ length: n }, () => ({ defect: false, category: 1, interrupt: false }));
    const evs = buildEvents(pkgs, TICKS_PER_SECOND);
    const t = evs[evs.length - 1].time_ticks;
    const scene = deriveScene(evs, t);
    expect(scene.packages).toHaveLength(MAX_MOVING);
    const c = refAt(n, evs, t);
    expect(c.processed).toBe(n);
    expect(fourStateSum(c)).toBe(n);
  });
});
