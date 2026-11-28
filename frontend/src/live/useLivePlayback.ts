// Live playback wiring: SSE messages, reconciliation, buffered interpolation and the counter fold
// (DDR-13; Requirements 17.1-17.6, 17.12, 17.13, 27.2). Presentation only: counters come from the
// snapshot plus the fold, never from a local operational formula.
//
// The controller is framework-free so it can be driven by a fake EventSource, a fake wall clock and a
// fake fetcher. All messages and reconciles run one at a time through a promise chain.
import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";
import { api, streamUrl } from "../api/client";
import type { RunEvent, SnapshotCounters } from "../api/types";
import { fold } from "../state/countersFold";
import { appendEvents } from "../state/eventLog";
import { displayedTicks } from "../state/interpolation";
import {
  emptyLocalState,
  reconcile,
  type LocalState,
  type ReconcileFetcher,
  type ReconcileOutcome,
} from "../state/reconcile";
import { clockReducer } from "../state/clock";
import { appendSample, pruneSamples, type CommittedSample } from "../state/samples";

/** Render delay D: one sample interval, in wall-seconds (DDR-13, DDR-9). */
export const RENDER_DELAY_SECONDS = 0.25;

/** The slice of EventSource this module needs. The native EventSource satisfies it. */
export interface EventSourceLike {
  addEventListener(type: string, listener: (ev: MessageEvent) => void): void;
  close(): void;
}

export interface LivePlaybackDeps {
  createEventSource: (url: string) => EventSourceLike;
  /** Wall time in seconds. */
  wallClock: () => number;
  fetcher: ReconcileFetcher;
  /** Frame scheduler (requestAnimationFrame by default). Returns a handle for `cancelFrame`. */
  scheduleFrame: (cb: () => void) => number;
  cancelFrame: (handle: number) => void;
}

const MS_PER_SECOND = 1000;

export function defaultDeps(): LivePlaybackDeps {
  return {
    createEventSource: (url) => new EventSource(url),
    wallClock: () => performance.now() / MS_PER_SECOND,
    fetcher: { snapshot: (id) => api.snapshot(id), events: (id, after, limit) => api.events(id, after, limit) },
    scheduleFrame: (cb) => requestAnimationFrame(() => cb()),
    cancelFrame: (h) => cancelAnimationFrame(h),
  };
}

export type ConnectionStatus = "connecting" | "live" | "reconnecting" | "closed";

export interface LiveView {
  readonly runId: string | null;
  /** True once a snapshot has been loaded for a started Run. */
  readonly ready: boolean;
  /** True when the first load found a planned (not started) Run. */
  readonly planned: boolean;
  readonly runState: string;
  readonly speed: number;
  readonly displayedTicks: number;
  readonly counters: SnapshotCounters;
  readonly queueSize: number;
  readonly events: readonly RunEvent[];
  /** Mode from the last snapshot (running | slowdown | stopped). */
  readonly snapshotLineMode: string;
  /** True when a revealed event is newer than the base snapshot, so events describe the line. */
  readonly hasLiveEvents: boolean;
  readonly sceneEpoch: number;
  readonly connection: ConnectionStatus;
  readonly lastOutcome: ReconcileOutcome | null;
}

const NO_COUNTERS = emptyLocalState().counters;

export const EMPTY_VIEW: LiveView = {
  runId: null,
  ready: false,
  planned: false,
  runState: "planned",
  speed: 1,
  displayedTicks: 0,
  counters: NO_COUNTERS,
  queueSize: 0,
  events: [],
  snapshotLineMode: "running",
  hasLiveEvents: false,
  sceneEpoch: 0,
  connection: "connecting",
  lastOutcome: null,
};

function isTerminal(state: string): boolean {
  return state === "completed" || state === "cancelled";
}

function parseData(ev: MessageEvent): unknown {
  try {
    return JSON.parse(String(ev.data));
  } catch {
    return undefined;
  }
}

/** `id: <epoch>:<cursor>` -> epoch, or null. */
function epochOfId(id: string | undefined): number | null {
  const m = /^(\d+):(\d+)$/.exec((id ?? "").trim());
  return m ? Number(m[1]) : null;
}

export class LivePlaybackController {
  private local: LocalState = emptyLocalState();
  private readonly listeners = new Set<() => void>();
  private chain: Promise<void> = Promise.resolve();
  private source: EventSourceLike | null = null;
  private frame: number | null = null;
  private started = false;
  private reducedMotion = false;
  private connection: ConnectionStatus = "connecting";
  private lastOutcome: ReconcileOutcome | null = null;
  private planned = false;
  /** Set by immediate finish; the display never shows less than this until a rollback. */
  private floor: number | null = null;
  private floorEpoch = 0;
  private view: LiveView;

  constructor(
    readonly runId: string,
    private readonly deps: LivePlaybackDeps,
  ) {
    this.view = this.buildView();
  }

  // ---- external-store API (arrow properties so they can be passed directly) ----

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  readonly getView = (): LiveView => this.view;

  /** Resolves when every queued message and reconcile has been processed. */
  readonly idle = (): Promise<void> => this.chain;

  // ---- lifecycle ----

  start(reducedMotion: boolean): void {
    if (this.started) return;
    this.started = true;
    this.reducedMotion = reducedMotion;
    this.connection = "connecting";
    const source = this.deps.createEventSource(streamUrl(this.runId));
    this.source = source;
    let opened = false;
    source.addEventListener("open", () => {
      if (this.source !== source) return;
      this.connection = "live";
      if (opened) this.enqueue(() => this.doReconcile());
      else this.emit();
      opened = true;
    });
    source.addEventListener("error", () => {
      if (this.source !== source) return;
      if (isTerminal(this.local.clock.state)) {
        this.closeSource();
        return;
      }
      this.connection = "reconnecting";
      this.enqueue(() => this.doReconcile());
    });
    for (const kind of ["snapshot", "reset"] as const) {
      source.addEventListener(kind, () => this.enqueue(() => this.doReconcile()));
    }
    source.addEventListener("event", (ev) => this.enqueue(() => this.onEvent(ev)));
    source.addEventListener("sample", (ev) => this.enqueue(() => this.onSample(ev)));
    this.syncLoop();
  }

  stop(): void {
    this.started = false;
    this.cancelLoop();
    this.closeSource();
  }

  setReducedMotion(reduced: boolean): void {
    if (this.reducedMotion === reduced) return;
    this.reducedMotion = reduced;
    this.syncLoop();
    this.recompute(true);
  }

  reconcileNow(): Promise<void> {
    this.enqueue(() => this.doReconcile());
    return this.chain;
  }

  /**
   * Immediate finish (17.13): run the supplied /finish call, reconcile, show T_finish.
   * The call is injected so the view can use the shared mutation.
   */
  finish(callFinish: () => Promise<unknown>): Promise<void> {
    this.enqueue(async () => {
      await callFinish();
      await this.doReconcile();
      const tFinish = this.local.clock.latestCommittedClock;
      this.floor = tFinish;
      this.floorEpoch = this.local.sceneEpoch;
      this.recompute(true);
      this.closeIfTerminal();
    });
    return this.chain;
  }

  // ---- message handling ----

  private enqueue(job: () => Promise<void> | void): void {
    this.chain = this.chain.then(job).catch(() => {
      this.connection = "reconnecting";
      this.emit();
    });
  }

  private async doReconcile(): Promise<void> {
    try {
      const r = await reconcile(this.local, { runId: this.runId, fetcher: this.deps.fetcher });
      this.local = r.state;
      this.lastOutcome = r.outcome;
      this.planned = r.outcome.reason === "planned";
      if (this.connection !== "closed") this.connection = "live";
      this.seedSamples();
    } catch {
      this.connection = "reconnecting";
    }
    if (this.floor !== null && this.floorEpoch !== this.local.sceneEpoch) this.floor = null;
    this.recompute(true);
    this.closeIfTerminal();
  }

  /**
   * After a rollback or load there are no samples; seed one from the snapshot so interpolation has a base.
   * Also seeds when the snapshot is newer than the newest stored sample (a sample message was missed),
   * so a reconnect that finds the Run completed or paused still reaches that position.
   */
  private seedSamples(): void {
    const L = this.local;
    if (L.clock.epoch === null) return;
    const last = L.samples.samples[L.samples.samples.length - 1];
    if (last !== undefined && (last.epoch !== L.clock.epoch || last.sample_id >= L.clock.sampleId)) return;
    const seed: CommittedSample = {
      epoch: L.clock.epoch,
      sample_id: L.clock.sampleId,
      clock_ticks: L.clock.latestCommittedClock,
      event_cursor: L.eventLog.lastSeq,
      state: L.clock.state,
      speed: L.clock.speed,
      arrivedAt: this.deps.wallClock(),
    };
    this.local = { ...L, samples: appendSample(L.samples, seed) };
  }

  private async onEvent(ev: MessageEvent): Promise<void> {
    const data = parseData(ev) as RunEvent | undefined;
    const epoch = epochOfId(ev.lastEventId) ?? this.local.eventLog.epoch;
    if (data === undefined || typeof data.seq !== "number" || epoch === null) {
      await this.doReconcile();
      return;
    }
    const r = appendEvents(this.local.eventLog, epoch, [data]);
    if (r.epochMismatch || r.gap !== null) {
      await this.doReconcile();
      return;
    }
    if (r.log !== this.local.eventLog) {
      this.local = { ...this.local, eventLog: r.log };
      this.recompute(true);
    }
  }

  private async onSample(ev: MessageEvent): Promise<void> {
    const d = parseData(ev) as Partial<CommittedSample> | undefined;
    if (
      d === undefined ||
      typeof d.epoch !== "number" ||
      typeof d.sample_id !== "number" ||
      typeof d.clock_ticks !== "number" ||
      typeof d.event_cursor !== "number"
    ) {
      await this.doReconcile();
      return;
    }
    // Events of a sample are sent before it; a sample ahead of the log means something was missed.
    if (d.epoch !== this.local.eventLog.epoch || d.event_cursor > this.local.eventLog.lastSeq) {
      await this.doReconcile();
    }
    const sample: CommittedSample = {
      epoch: d.epoch,
      sample_id: d.sample_id,
      clock_ticks: d.clock_ticks,
      event_cursor: d.event_cursor,
      state: String(d.state ?? "running"),
      speed: typeof d.speed === "number" ? d.speed : 1,
      arrivedAt: this.deps.wallClock(),
    };
    const L = this.local;
    this.local = {
      ...L,
      samples: appendSample(L.samples, sample),
      clock: clockReducer(L.clock, { type: "sample", sample }),
    };
    this.recompute(true);
    this.closeIfTerminal();
  }

  // ---- display ----

  /** Recomputes displayed ticks and folded counters. Without `force`, only when the time moved. */
  private recompute(force: boolean): void {
    const L = this.local;
    const wall = this.deps.wallClock();
    let d = L.displayedTicks;
    if (L.clock.epoch !== null) {
      d = displayedTicks(L.samples.samples, wall, {
        renderDelay: RENDER_DELAY_SECONDS,
        previous: { epoch: L.clock.epoch, ticks: L.displayedTicks },
        reducedMotion: this.reducedMotion,
      });
      if (this.floor !== null) d = Math.max(d, this.floor);
      d = Math.min(d, L.clock.latestCommittedClock);
    }
    if (!force && d === L.displayedTicks) return;
    this.local = {
      ...L,
      displayedTicks: d,
      counters: L.base === null ? L.counters : fold(L.base, L.eventLog.events, d),
      samples: pruneSamples(L.samples, wall - RENDER_DELAY_SECONDS),
    };
    this.emit();
  }

  private readonly onFrame = (): void => {
    this.frame = null;
    if (!this.started || this.reducedMotion) return;
    this.recompute(false);
    this.frame = this.deps.scheduleFrame(this.onFrame);
  };

  /** Animation loop runs only when started and not in reduced-motion (step updates then). */
  private syncLoop(): void {
    this.cancelLoop();
    if (this.started && !this.reducedMotion) this.frame = this.deps.scheduleFrame(this.onFrame);
  }

  private cancelLoop(): void {
    if (this.frame !== null) this.deps.cancelFrame(this.frame);
    this.frame = null;
  }

  private closeIfTerminal(): void {
    if (isTerminal(this.local.clock.state)) this.closeSource();
  }

  private closeSource(): void {
    if (this.source === null) return;
    const s = this.source;
    this.source = null;
    s.close();
    this.connection = "closed";
    this.emit();
  }

  private buildView(): LiveView {
    const L = this.local;
    const base = L.base;
    const hasLiveEvents = base !== null && L.eventLog.lastSeq > base.event_cursor;
    return {
      runId: this.runId,
      ready: base !== null,
      planned: this.planned,
      runState: L.clock.state,
      speed: L.clock.speed,
      displayedTicks: L.displayedTicks,
      counters: L.counters,
      queueSize: L.counters.queued,
      events: L.eventLog.events,
      snapshotLineMode: L.line.mode,
      hasLiveEvents,
      sceneEpoch: L.sceneEpoch,
      connection: this.connection,
      lastOutcome: this.lastOutcome,
    };
  }

  private emit(): void {
    this.view = this.buildView();
    for (const l of [...this.listeners]) l();
  }
}

const noopSubscribe = (): (() => void) => () => {};
const emptyView = (): LiveView => EMPTY_VIEW;

export interface UseLivePlayback {
  view: LiveView;
  /** Immediate finish: calls `callFinish`, reconciles, jumps to T_finish. */
  finish: (callFinish: () => Promise<unknown>) => Promise<void>;
  reconcileNow: () => Promise<void>;
  /** Resolves when queued messages are processed (used by tests). */
  idle: () => Promise<void>;
}

/**
 * Owns the EventSource for one Run. `deps` is read once per runId; pass fakes in tests.
 * With `runId = null` nothing is opened and the view is empty.
 */
export function useLivePlayback(
  runId: string | null,
  options: { reducedMotion: boolean; deps?: LivePlaybackDeps },
): UseLivePlayback {
  const { reducedMotion, deps } = options;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const ctrl = useMemo(() => (runId === null ? null : new LivePlaybackController(runId, deps ?? defaultDeps())), [runId]);

  useEffect(() => {
    if (ctrl === null) return;
    ctrl.start(reducedMotion);
    return () => ctrl.stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ctrl]);

  useEffect(() => {
    ctrl?.setReducedMotion(reducedMotion);
  }, [ctrl, reducedMotion]);

  const view = useSyncExternalStore(ctrl?.subscribe ?? noopSubscribe, ctrl?.getView ?? emptyView);
  const finish = useCallback(
    (callFinish: () => Promise<unknown>) => ctrl?.finish(callFinish) ?? Promise.resolve(),
    [ctrl],
  );
  const reconcileNow = useCallback(() => ctrl?.reconcileNow() ?? Promise.resolve(), [ctrl]);
  const idle = useCallback(() => ctrl?.idle() ?? Promise.resolve(), [ctrl]);
  return { view, finish, reconcileNow, idle };
}
